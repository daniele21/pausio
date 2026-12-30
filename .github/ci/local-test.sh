#!/usr/bin/env bash
# Fast cache-aware Mac-native verification gate.
# Defaults:
#   - Reuses caches under ${PAUSIO_CI_CACHE:-$HOME/.cache/pausio-ci} (set PAUSIO_CI_ISOLATED=1 for ephemeral clean-room)
#   - Runs fast security/static checks + Mac-native tests (HyperFrames, libass, workflow v2 parity, MLX Whisper, Silero, OpenCV)
#   - Set PAUSIO_LOCAL_FULL=1 to also run full `tests/` and `tests/browser/` Playwright suites
#   - Guided Studio Playwright smoke by default. PAUSIO_RUN_PLAYWRIGHT=1 runs all browser tests, 0 skips.
set -euo pipefail
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || {
  echo "Pausio native CI requires Apple Silicon macOS" >&2; exit 2
}
cd "$(git rev-parse --show-toplevel)"

stage_start() { _STAGE_T0=$SECONDS; echo "==> $1"; }
stage_done()  { echo "    done in $((SECONDS - _STAGE_T0))s"; }
TOTAL_T0=$SECONDS

real_home="$HOME"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/pausio-ci.XXXXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT

isolated="${PAUSIO_CI_ISOLATED:-0}"
run_full="${PAUSIO_LOCAL_FULL:-0}"
run_playwright="${PAUSIO_RUN_PLAYWRIGHT:-$run_full}"

# Keep test runtime data isolated; model lookup stays read-only and offline.
export PAUSIO_UI_ARTIFACTS="$tmp/ui-artifacts"
export HF_HUB_CACHE="${HF_HUB_CACHE:-${HF_HOME:-$real_home/.cache/huggingface}/hub}"
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
mkdir "$tmp/home"
export HOME="$tmp/home" XDG_CACHE_HOME="$tmp/home/cache" XDG_CONFIG_HOME="$tmp/home/config"
export PYTHONNOUSERSITE=1 PIP_DISABLE_PIP_VERSION_CHECK=1

if [[ "$isolated" == "1" ]]; then
  venv_dir="$tmp/venv"
  hf_dir="$tmp/hyperframes"
  export PLAYWRIGHT_BROWSERS_PATH="$tmp/playwright"
  pip_cache_args=(--no-cache-dir)
  echo "Mode: isolated clean-room (no persistent caches)"
else
  cache_dir="${PAUSIO_CI_CACHE:-$real_home/.cache/pausio-ci}"
  mkdir -p "$cache_dir"
  venv_dir="$cache_dir/venv"
  hf_dir="$cache_dir/hyperframes"
  export PLAYWRIGHT_BROWSERS_PATH="$cache_dir/playwright"
  export PIP_CACHE_DIR="$cache_dir/pip"
  pip_cache_args=()
  echo "Mode: cache-aware ($cache_dir)"
fi

# Homebrew's unversioned python3 can be newer than MLX's supported matrix.
supported_python() {
  "$1" -c 'import platform,sys; assert (3,11) <= sys.version_info[:2] <= (3,13) and platform.machine()=="arm64"' >/dev/null 2>&1
}
python_bin="${PAUSIO_CI_PYTHON:-}"
if [[ -n "$python_bin" ]]; then
  supported_python "$python_bin" || { echo "PAUSIO_CI_PYTHON must be native Python 3.11–3.13" >&2; exit 2; }
else
  for candidate in python3.12 python3.13 python3.11 python3; do
    if command -v "$candidate" >/dev/null && supported_python "$candidate"; then
      python_bin="$(command -v "$candidate")"; break
    fi
  done
  if [[ -z "$python_bin" ]]; then
    command -v uv >/dev/null || { echo "Install uv or Python 3.12 on the runner" >&2; exit 2; }
    export UV_PYTHON_INSTALL_DIR="${cache_dir:-$tmp}/python" UV_CACHE_DIR="${cache_dir:-$tmp}/uv-cache"
    uv python install 3.12
    python_bin="$(uv python find --managed-python 3.12)"
    supported_python "$python_bin"
  fi
fi
py_ver="$("$python_bin" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
echo "Python $py_ver ($python_bin)"

stage_start "Python environment & dependencies"
if [[ ! -x "$venv_dir/bin/python" ]]; then
  "$python_bin" -m venv "$venv_dir"
fi
source "$venv_dir/bin/activate"

# Fail early before installing dependencies if the host lacks libass.
ffmpeg_dir="$(PYTHONPATH="$PWD/src" python - <<'PY2'
from pathlib import Path
from pausio.media import select_ffmpeg_for_filter
binary = select_ffmpeg_for_filter("ass")
if not binary:
    raise SystemExit("FFmpeg with libass required; owner checks brew list --versions ffmpeg-full and filter ass")
print(Path(binary).parent)
PY2
)"
export PATH="$ffmpeg_dir:$PATH"
ffmpeg -version | sed -n '1p'
ffprobe -version | sed -n '1p'

deps_stamp="$venv_dir/.pausio-deps.sha256"
# Keep the guided journey in the normal Mac gate. An explicit 0 still skips browsers.
want_pw="${PAUSIO_RUN_PLAYWRIGHT:-1}"
current_hash="$({
  echo "py=$py_ver"
  echo "pw=$want_pw"
  shasum -a 256 pyproject.toml
} | shasum -a 256 | awk '{print $1}')"

if [[ ! -f "$deps_stamp" || "$(cat "$deps_stamp")" != "$current_hash" ]]; then
  pkgs=(-e '.[asr,face,silero]')
  if [[ "$want_pw" == "1" ]]; then
    pkgs+=('playwright>=1.55,<2')
  fi
  python -m pip install "${pip_cache_args[@]}" "${pkgs[@]}"
  if [[ "$want_pw" == "1" ]]; then
    python -m playwright install chromium
  fi
  echo "$current_hash" > "$deps_stamp"
else
  echo "    reusing cached venv dependencies (pyproject.toml unchanged)"
fi
stage_done

stage_start "Sound monitor regressions and Studio web build"
export PYTHONPATH="$PWD/src:$PWD/tests"
python -m unittest discover -s tests -p 'test_sound_*.py' -v
(
  cd studio_web
  npm ci --ignore-scripts --no-audit --no-fund
  npm run typecheck
  npm run build
  grep -q 'library_monitor.js' ../src/pausio/studio_static/workflow/index.html
  grep -ql 'pausio-monitor' ../src/pausio/studio_static/workflow/assets/*.js
)
stage_done

stage_start "Security, skill, preset & syntax checks"
python scripts/check_security_workflows.py
python scripts/validate_skills.py
python scripts/validate_visual_fx_presets.py
python -m compileall -q src scripts
pausio doctor
stage_done

stage_start "HyperFrames native runtime & smoke"
hf_stamp="$hf_dir/.lock.sha256"
hf_hash="$(cat tools/hyperframes-runtime/package.json tools/hyperframes-runtime/package-lock.json | shasum -a 256 | awk '{print $1}')"
if [[ ! -f "$hf_dir/environment.sh" || ! -f "$hf_stamp" || "$(cat "$hf_stamp")" != "$hf_hash" ]]; then
  rm -rf "$hf_dir"
  python scripts/provision_hyperframes_runtime.py --destination "$hf_dir"
  echo "$hf_hash" > "$hf_stamp"
else
  echo "    reusing cached HyperFrames runtime"
fi
source "$hf_dir/environment.sh"
PAUSIO_REQUIRE_HYPERFRAMES=1 python -m unittest discover -s tests -p test_hyperframes_native.py -v
stage_done

if [[ "$run_full" == "1" ]]; then
  stage_start "Full unit test suite (tests/)"
  python -m unittest discover -s tests -v
  stage_done
else
  stage_start "Core workflow v2, MCP parity & libass suite"
  python -m unittest \
    tests.test_music_card tests.test_avorio_layers tests.test_signature_mobile tests.test_compact_vivo \
    tests.test_editorial_workflow \
    tests.test_editorial_workflow_parity \
    tests.test_production tests.test_production_service \
    tests.test_avorio_kit tests.test_audio_master tests.test_motion_ac tests.test_scene_templates tests.test_split_dashboard tests.test_editorial_cards \
    tests.test_local_mcp \
    tests.test_montage_range \
    tests.test_multisource_studio \
    -v
  stage_done
fi

if [[ "$run_playwright" == "1" ]]; then
  stage_start "Playwright browser audit (tests/browser/)"
  python -m unittest discover -s tests/browser -v
  stage_done
elif [[ "$want_pw" == "1" ]]; then
  stage_start "Guided Studio playback, copy, approval and export"
  python -m unittest discover -s tests/browser -p test_avorio_kit.py -v
  python -m unittest discover -s tests/browser -p test_brand_sound_playwright.py -v
  python -m unittest discover -s tests/browser -p test_production_playwright.py -v
  stage_done
fi

stage_start "Native Apple Silicon ASR, OpenCV, WebRTC & Silero checks"
say -o "$tmp/synthetic.aiff" "The local video editor creates captions and keeps the original audio."
ffmpeg -nostdin -hide_banner -loglevel error -f lavfi -i color=c=black:s=320x240:r=25 -i "$tmp/synthetic.aiff" -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$tmp/synthetic.mp4"
python - "$tmp/synthetic.mp4" <<'PY2'
import sys
from pathlib import Path
from pausio.local_asr import transcribe_video_local
result = transcribe_video_local(Path(sys.argv[1]), language="en", allow_model_download=False)
assert result["backend"] == "mlx-whisper" and result["text"].strip()
assert result["segments"] and result["word_timestamps_available"], "Real ASR word timing required"
from pausio.word_alignment import speech_protection
from pausio.domain import Interval
guard = speech_protection(result["source_duration_ms"], result)
assert guard.summary["asr_words"] > 0, "Native ASR requires complete real word alignment"
safe, count = guard.safe_gaps([Interval(0,result["source_duration_ms"])])
assert count == 1 and all(not (a < gap.end_ms and gap.start_ms < b)
                          for a,b in guard.intervals for gap in safe)
print("Native offline ASR, word timing and speech protection verified on synthetic media.")
from pausio.face_reframe import propose_face_anchor
face = propose_face_anchor(Path(sys.argv[1]), start_ms=0, end_ms=1000, zoom_pct=115, library_input=True)
assert face["status"] == "skip", "Synthetic black video has no face"
print("Native offline face detector correctly abstained on synthetic blank video.")
PY2
ffmpeg -nostdin -loglevel error -i "$tmp/synthetic.aiff" -filter_complex '[0:a]asplit=2[a][b];[a]apad=pad_dur=1.5[p];[p][b]concat=n=2:v=0:a=1[out]' -map '[out]' -c:a aac "$tmp/voice.m4a"
python - "$tmp/voice.m4a" <<'PYVAD'
from pathlib import Path
import sys
from pausio.speech_trials import voice_gaps
gaps = voice_gaps(Path(sys.argv[1]), 0, 30000)
assert any(g.duration_ms > 900 for g in gaps), "Expected internal voice gap"
print("Offline WebRTC detected a pause between two synthesized utterances.")
PYVAD
python - "$tmp/voice.m4a" <<'PYENGINES'
from pathlib import Path
import sys
from pausio.speech_trials import benchmark, voice_gaps, analyze_silero
from pausio.word_alignment import speech_protection
rows = benchmark(Path(sys.argv[1]),30000)
assert len(rows)==7 and all(r["longest_ms"]>900 for r in rows), rows
print("Seven WebRTC and Silero settings verified",rows)
path = Path(sys.argv[1])
gap = max(voice_gaps(path,0,30000,"silero",50),key=lambda g:g.duration_ms)
mid = (gap.start_ms+gap.end_ms)//2
a,b = max(0,gap.start_ms-300),gap.end_ms+300
guard = speech_protection(30000,{"segments":[{"start_ms":a,"end_ms":b,
    "text":"Before After","words":[{"start_ms":a,"end_ms":mid,"text":"Before"},
                                  {"start_ms":mid,"end_ms":b,"text":"After"}]}]})
gaps, report = analyze_silero(path,0,30000,50,guard,30000)
assert report["conflicts"] >= 1 and any(x["longest_low_score_ms"] > 450 for x in report["details"])
assert report["review_count"] >= 1, report
print("Native Silero word-boundary disagreement and listening targets verified.")
PYENGINES
stage_done

echo "All native Mac gates passed in $((SECONDS - TOTAL_T0))s."
