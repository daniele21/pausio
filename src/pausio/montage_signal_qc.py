"""Measured FFmpeg signal QC of the CURRENT full preview render (SP-05, D3).

Black frames (``blackdetect``), frozen frames (``freezedetect``) and long
audio silences (``silencedetect``) are measured in ONE decode pass of the
published full preview/review MP4 right after it is rendered, inside the same
render job. The result is a small sidecar keyed by the tape digest (the
render's content address) and bound to the concrete encoded file signature,
next to the render in ``signal/`` (separate from the audio report and from
the D4 measurement ledger). Readiness only READS it: nothing is decoded on a
readiness call and a sidecar of another digest, another file, or other
thresholds is never used, so a stale render can never feed this check.

``classify`` is pure: it turns measured intervals into readiness issues with
explicit intentional exceptions (``dip_black`` transitions, dark full-screen
scene templates, static full-screen scenes) and separates an engineering error
(at a cut or at the start/end of the output, where render/edit artifacts live)
from an editorial warning (inside a clip: dark or static source footage).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from .media import _run, require_binary
from .media_library import LibraryError, _private_directory
from .project_commands import multi_output_clips

SIGNAL_VERSION = 1
SIGNAL_KINDS = ("preview", "review")  # full-length renders only; never range/export

# Thresholds (FFmpeg filter options). Named and reported with every result.
BLACK_MIN_MS = 100            # blackdetect d: >= 3 frames at 30 fps
BLACK_PICTURE_RATIO = 0.98    # blackdetect pic_th: share of "black" pixels
BLACK_PIXEL_LUMA = 0.10       # blackdetect pix_th: luma threshold (0..1)
FREEZE_MIN_MS = 1000          # freezedetect d
FREEZE_NOISE_DB = -60         # freezedetect n: identical decoded frames only
SILENCE_MIN_MS = 2000         # silencedetect d
SILENCE_NOISE_DB = -50        # silencedetect n
# Rendered vs edited clock differs by frame rounding per clip (<= 1 frame each).
JOIN_TOLERANCE_MS = 150
EDGE_TOLERANCE_MS = 150
MAX_INTERVALS = 64
MAX_SIDECAR_BYTES = 16 * 1024
TIMEOUT_S = 300

THRESHOLDS = {"black_min_ms": BLACK_MIN_MS, "black_picture_ratio": BLACK_PICTURE_RATIO,
              "black_pixel_luma": BLACK_PIXEL_LUMA, "freeze_min_ms": FREEZE_MIN_MS,
              "freeze_noise_db": FREEZE_NOISE_DB, "silence_min_ms": SILENCE_MIN_MS,
              "silence_noise_db": SILENCE_NOISE_DB}
PROFILE = hashlib.sha256(json.dumps(THRESHOLDS, sort_keys=True).encode()).hexdigest()[:16]

# Scene templates whose full-screen background is near black (#091420) by
# design, and full-screen layouts that are static between their animations.
DARK_FULLSCREEN_SCENES = frozenset({"stat_reveal", "permission_dialog", "code_highlight"})
STATIC_FULLSCREEN_SCENES = DARK_FULLSCREEN_SCENES | {"metric_spotlight"}

_FIELDS = {"schema_version", "kind", "tape", "file", "profile", "thresholds", "duration_ms",
           "black", "freeze", "silence", "truncated"}
_NAME = re.compile(r"(preview|review)-([0-9a-f]{64})\.json")
_FLOAT = r"(-?[0-9]+(?:\.[0-9]+)?(?:e[-+]?[0-9]+)?)"


# ------------------------------------------------------------------ measure

def _ms(value: str) -> int:
    return max(0, round(float(value) * 1000))


def parse_log(log: str, duration_ms: int, has_audio: bool) -> dict:
    """Intervals in rendered-preview ms from one FFmpeg info log."""
    black = [(_ms(a), _ms(b)) for a, b in re.findall(rf"black_start:{_FLOAT} black_end:{_FLOAT}", log)]
    def paired(start_re, end_re):
        rows, open_at = [], None
        for line in log.splitlines():
            s, e = re.search(start_re, line), re.search(end_re, line)
            if s:
                open_at = _ms(s.group(1))
            elif e and open_at is not None:
                rows.append((open_at, _ms(e.group(1))))
                open_at = None
        if open_at is not None:  # still frozen/silent at end of stream
            rows.append((open_at, duration_ms))
        return rows
    freeze = paired(rf"freezedetect\.freeze_start: {_FLOAT}", rf"freezedetect\.freeze_end: {_FLOAT}")
    silence = paired(rf"silence_start: {_FLOAT}", rf"silence_end: {_FLOAT}") if has_audio else None
    frame = 34
    def clean(rows):
        out = []
        for a, b in rows:
            a, b = min(a, duration_ms), min(duration_ms, b)
            if duration_ms - b <= frame:  # detectors stop at the last frame's pts
                b = duration_ms
            if b > a:
                out.append([a, b])
        return out
    black, freeze = clean(black), clean(freeze)
    silence = None if silence is None else clean(silence)
    truncated = any(len(r) > MAX_INTERVALS for r in (black, freeze, silence or []))
    return {"black": black[:MAX_INTERVALS], "freeze": freeze[:MAX_INTERVALS],
            "silence": None if silence is None else silence[:MAX_INTERVALS], "truncated": truncated}


def measure(path: Path, duration_ms: int, has_audio: bool) -> dict:
    """One decode pass of a private, just-rendered MP4 (never a user path)."""
    if path.is_symlink() or not path.is_file():
        raise LibraryError("Render non disponibile per il controllo segnale.")
    video = (f"[0:v:0]blackdetect=d={BLACK_MIN_MS/1000:.3f}:pic_th={BLACK_PICTURE_RATIO}:"
             f"pix_th={BLACK_PIXEL_LUMA},freezedetect=n={FREEZE_NOISE_DB}dB:d={FREEZE_MIN_MS/1000:.3f}[v]")
    graph, maps = video, ["-map", "[v]"]
    if has_audio:
        graph += f";[0:a:0]silencedetect=n={SILENCE_NOISE_DB}dB:d={SILENCE_MIN_MS/1000:.3f}[a]"
        maps += ["-map", "[a]"]
    result = _run([require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-nostats", "-v", "info",
                   "-protocol_whitelist", "file", "-format_whitelist", "mov", "-i", str(path),
                   "-filter_complex", graph, *maps, "-f", "null", "-"], timeout_s=TIMEOUT_S)
    if result.returncode:
        raise LibraryError("Controllo segnale FFmpeg non riuscito.")
    return parse_log(result.stderr, duration_ms, has_audio)


# ------------------------------------------------------------------ sidecar

def _stamp(path: Path) -> str:
    st = path.stat()
    return hashlib.sha256(f"{st.st_dev}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}".encode()).hexdigest()


def sidecar_path(output: Path) -> Path:
    return output.parent / "signal" / f"{output.stem}.json"


def record(output: Path, kind: str, measured: dict, duration_ms: int, staged: Path | None = None) -> None:
    """Publish the sidecar of one concrete render; best effort and bounded."""
    path = sidecar_path(output)
    digest = output.stem.split("-", 1)[1]
    try:
        folder = _private_directory(path.parent)
        entry = {"schema_version": SIGNAL_VERSION, "kind": kind, "tape": digest,
                 "file": _stamp(staged or output), "profile": PROFILE, "thresholds": dict(THRESHOLDS),
                 "duration_ms": duration_ms, **measured}
        raw = json.dumps(entry, allow_nan=False).encode("utf-8")
        if len(raw) > MAX_SIDECAR_BYTES:
            return
        tmp = folder / f".{uuid.uuid4().hex}.tmp"
        with tmp.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
        # Only the current render of this kind keeps a signal record.
        for old in folder.glob(kind + "-*.json"):
            if old != path and _NAME.fullmatch(old.name) and not old.is_symlink():
                old.unlink(missing_ok=True)
    except (OSError, ValueError, LibraryError):
        pass  # readiness then reports black/frozen frames as not measured


def discard(output: Path) -> None:
    try:
        path = sidecar_path(output)
        if not path.is_symlink():
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _intervals(rows, duration):
    if not isinstance(rows, list) or len(rows) > MAX_INTERVALS:
        raise ValueError
    for row in rows:
        if (not isinstance(row, list) or len(row) != 2 or any(type(v) is not int for v in row)
                or not 0 <= row[0] < row[1] <= duration):
            raise ValueError
    return rows


def load(output: Path, kind: str):
    """The validated sidecar of exactly this render file, else None."""
    path = sidecar_path(output)
    try:
        if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                or path.stat().st_size > MAX_SIDECAR_BYTES or output.is_symlink() or not output.is_file()):
            return None
        entry = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(entry, dict) or set(entry) != _FIELDS or entry["schema_version"] != SIGNAL_VERSION
                or entry["kind"] != kind or entry["tape"] != output.stem.split("-", 1)[1]
                or entry["profile"] != PROFILE or entry["thresholds"] != THRESHOLDS
                or entry["file"] != _stamp(output) or type(entry["truncated"]) is not bool
                or type(entry["duration_ms"]) is not int or entry["duration_ms"] <= 0):
            return None
        duration = entry["duration_ms"]
        _intervals(entry["black"], duration)
        _intervals(entry["freeze"], duration)
        if entry["silence"] is not None:
            _intervals(entry["silence"], duration)
        return entry
    except (OSError, ValueError, TypeError):
        return None


# ----------------------------------------------------------------- classify

def _subtract(a, b, windows):
    parts = [(a, b)]
    for x, y in windows:
        nxt = []
        for p, q in parts:
            if y <= p or q <= x:
                nxt.append((p, q))
                continue
            if p < x:
                nxt.append((p, x))
            if y < q:
                nxt.append((y, q))
        parts = nxt
    return parts


def _covered(a, b, windows):
    return sum(max(0, min(b, y) - max(a, x)) for x, y in windows)


def exceptions(tape) -> dict:
    """Output-ms windows where black/frozen picture is intended by the edit."""
    clips = multi_output_clips(tape)
    ends = {c["clip_id"]: c["output_end_ms"] for c in clips}
    tol = JOIN_TOLERANCE_MS
    black, freeze, broll = [], [], []
    for tr in tape.view.video_transitions:
        if tr["kind"] == "dip_black" and tr["left_segment_id"] in ends:
            join, half = ends[tr["left_segment_id"]], tr["duration_ms"] // 2
            black.append((max(0, join - half - tol), join + half + tol))
    for scene in tape.view.scene_templates:
        a, b = scene["start_ms"], scene["start_ms"] + scene["duration_ms"]
        if scene["template"] in DARK_FULLSCREEN_SCENES:
            black.append((max(0, a - tol), b + tol))
        if scene["template"] in STATIC_FULLSCREEN_SCENES:
            freeze.append((max(0, a - tol), b + tol))
    for row in tape.view.video_overlays:
        if row.get("full_frame"):
            broll.append((row["start_ms"], row["start_ms"] + row["duration_ms"]))
    # Dips are black by design and contain no motion either.
    return {"black": sorted(black), "freeze": sorted(black + freeze), "broll": sorted(broll)}


def classify(tape, signal: dict, measured_on: str):
    """(issues as dict kwargs for montage_readiness._issue, measurement summary)."""
    clips = multi_output_clips(tape)
    duration = clips[-1]["output_end_ms"] if clips else 0
    joins = [c["output_start_ms"] for c in clips[1:]]
    windows = exceptions(tape)
    rows, summary = [], {}

    def clip_at(ms):
        return next((c for c in clips if c["output_start_ms"] <= ms < c["output_end_ms"]), clips[-1] if clips else None)

    def scan(kind, code, minimum, intervals, skip=()):
        intended = unintended = unintended_ms = 0
        for a, b in intervals:
            if skip and _covered(a, b, skip) >= (b - a) * 0.8:
                continue  # a frozen black stretch is reported once, as black
            parts = [(p, q) for p, q in _subtract(a, b, windows[kind]) if q - p >= minimum]
            if not parts:
                intended += 1
                continue
            for p, q in parts:
                unintended += 1
                unintended_ms += q - p
                # Judged on the whole measured stretch: black that spans a cut
                # stays a cut artifact even when a dip covers its centre.
                at_join = any(a - JOIN_TOLERANCE_MS <= j <= b + JOIN_TOLERANCE_MS for j in joins)
                edge = a <= EDGE_TOLERANCE_MS or b >= duration - EDGE_TOLERANCE_MS
                in_broll = _covered(p, q, windows["broll"]) >= (q - p) * 0.8
                if kind == "freeze":
                    # A repeated last frame ENDS at a cut or at the end (video
                    # shorter than its slot); a static shot that starts with
                    # its clip is source content, i.e. editorial.
                    tol = JOIN_TOLERANCE_MS
                    ends = any(abs(b - j) <= tol for j in joins) or b >= duration - EDGE_TOLERANCE_MS
                    starts = a <= EDGE_TOLERANCE_MS or any(abs(a - j) <= tol for j in joins)
                    engineering = ends and not starts and not in_broll
                else:
                    engineering = (at_join or edge) and not in_broll
                clip = clip_at(p)
                rows.append(dict(code=code, severity="error" if engineering else "warning", start=p, end=q,
                                 measured={"duration_ms": q - p, "threshold_ms": minimum, "at_join": at_join,
                                           "at_edge": edge, "in_full_frame_broll": in_broll,
                                           "class": "engineering" if engineering else "editorial",
                                           "measured_on": measured_on, "clock": "rendered_preview"},
                                 evidence="signal_measured", command="clip.trim" if clip else None,
                                 target={"clip_id": clip["clip_id"]} if clip else None))
        return {"status": "measured", "measured_on": measured_on, "unintended": unintended,
                "intentional": intended, "unintended_ms": unintended_ms, "truncated": signal["truncated"]}

    summary["black_frames"] = scan("black", "black_frames", BLACK_MIN_MS, signal["black"])
    summary["frozen_frames"] = scan("freeze", "frozen_frames", FREEZE_MIN_MS, signal["freeze"],
                                    skip=[tuple(r) for r in signal["black"]])
    silence = signal["silence"]
    if silence is None:
        summary["silence"] = {"status": "no_audio", "measured_on": measured_on}
    else:
        total = 0
        mute = [(c["output_start_ms"], c["output_end_ms"]) for c in clips if not c["source"]["has_audio"]]
        for a, b in silence:
            if mute and _covered(a, b, mute) >= (b - a) * 0.8:
                continue  # a video-only clip is silent by construction
            total += b - a
            rows.append(dict(code="audio_silence_long", severity="warning", start=a, end=b,
                             measured={"duration_ms": b - a, "threshold_ms": SILENCE_MIN_MS,
                                       "noise_db": SILENCE_NOISE_DB, "measured_on": measured_on,
                                       "clock": "rendered_preview"},
                             evidence="signal_measured"))
        summary["silence"] = {"status": "measured", "measured_on": measured_on, "intervals": len(silence),
                              "silent_ms": total}
    summary["thresholds"] = dict(THRESHOLDS)
    return rows, summary
