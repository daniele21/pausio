#!/usr/bin/env bash
# Executed only by an owner-reviewed, private central CI request.
set -euo pipefail
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || {
  echo "Pausio native CI requires Apple Silicon macOS" >&2; exit 2
}
cd "$(git rev-parse --show-toplevel)"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/pausio-ci.XXXXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT
# Keep install/build/test data isolated; model lookup is read-only and offline.
export PAUSIO_UI_ARTIFACTS="$tmp/ui-artifacts"
export PLAYWRIGHT_BROWSERS_PATH="$tmp/playwright"
export HF_HUB_CACHE="${HF_HUB_CACHE:-${HF_HOME:-$HOME/.cache/huggingface}/hub}"
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
mkdir "$tmp/home"
export HOME="$tmp/home" XDG_CACHE_HOME="$tmp/home/cache" XDG_CONFIG_HOME="$tmp/home/config"
export PYTHONNOUSERSITE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# Homebrew's unversioned python3 can be newer than MLX's supported matrix.
# Prefer installed 3.12/3.13/3.11; if missing, uv provisions only inside this job.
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
    export UV_PYTHON_INSTALL_DIR="$tmp/python" UV_CACHE_DIR="$tmp/uv-cache"
    uv python install 3.12
    python_bin="$(uv python find --managed-python 3.12)"
    supported_python "$python_bin"
  fi
fi
"$python_bin" --version
"$python_bin" -m venv "$tmp/venv"
source "$tmp/venv/bin/activate"
# Fail early before downloading test dependencies if the host lacks libass.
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
python -m pip install --no-cache-dir -e '.[asr,face,silero]' 'playwright>=1.55,<2'
python -m playwright install chromium
python scripts/check_security_workflows.py
python scripts/validate_skills.py
python scripts/validate_visual_fx_presets.py
python -m compileall -q src scripts
python -m unittest discover -s tests -v
python -m unittest discover -s tests/browser -v
pausio doctor
# Real local ASR, not a mock. Never fetch model weights or read user footage.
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
# Exercise the offline detector on two copies of local synthesized speech.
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
# The recording is synthetic. Intentionally simulate overly extended word
# clocks around a real acoustic gap to exercise disagreement diagnostics.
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

# Explicit owner-reviewed exact-head provisioning into this job's disposable directory.
# No persistent runner/user changes, no npm lifecycle scripts, and no UI/MCP downloads.
python scripts/provision_hyperframes_runtime.py --destination "$tmp/hyperframes"
source "$tmp/hyperframes/environment.sh"
# Native HyperFrames has no permissive fallback in the exact-head private Mac gate.
PAUSIO_REQUIRE_HYPERFRAMES=1 python -m unittest discover -s tests -p test_hyperframes_native.py -v
