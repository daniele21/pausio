"""Optional LOCAL per-take face track (W2-C): boxes over source time, no images.

An opt-in take preparation (``face-track``, same queue as proxy/audio-qc/ASR)
decodes bounded, downscaled grayscale frames of one authorized take with
FFmpeg (default 2 fps, at most ``MAX_SAMPLES``) and runs OpenCV's bundled Haar
frontal-face cascade on each frame. Only normalized boxes, a heuristic
confidence and coverage counters are kept in a source-SHA-keyed derived JSON
cache. No frame, crop, thumbnail, embedding or identity is stored or sent;
no network, no model download. Without ``opencv-python-headless`` (optional
``face`` extra) the preparation fails with an actionable hint and every
consumer reports ``unknown``.

Coordinates are fractions (0..1) of the take's DISPLAY frame (rotation
applied), box = (center_x, center_y, width, height). Haar boxes cover roughly
brows to upper lip/chin; consumers derive face and mouth/chin regions from
them (``face_layout``). Confidence is the cascade neighbour count scaled to
0..1 — a heuristic, not a probability.
"""
from __future__ import annotations

import math
import statistics
import subprocess
from pathlib import Path
from typing import Callable, Iterable

FORMAT = "pausio-face-track"
VERSION = 1
METHOD = "opencv-haar-frontalface-default"
SAMPLE_INTERVAL_MS = 500          # 2 fps
MAX_SAMPLES = 3600                # 30 min at 2 fps; longer takes sample sparser
MAX_DURATION_MS = 30 * 60 * 1000
ANALYSIS_BOX = (360, 640)         # downscale (fit inside, aspect kept)
MAX_TRACK_BYTES = 512 * 1024
MAX_GAP_FILL_MS = 1000            # interpolate short detector dropouts only
SMOOTH_RADIUS = 2                 # +-2 detected neighbours (temporal median)
SMOOTH_MAX_SPAN_MS = 1500
SECONDARY_FACE_AREA = 0.25        # a second box this large counts as "multiple faces"
TIMEOUT_S = 900

INSTALL_HINT = ("Rilevamento volto non disponibile: installa l'opzione locale OpenCV "
                "(pip install 'pausio[face]'). Nessun download di modelli.")


class FaceTrackUnavailable(ValueError):
    """OpenCV/cascade missing or the source cannot be sampled safely."""


Detector = Callable[[object], list]   # gray ndarray -> [(x, y, w, h, neighbours), ...] in pixels


def sample_interval(duration_ms: int) -> int:
    return max(SAMPLE_INTERVAL_MS, math.ceil(duration_ms / MAX_SAMPLES / 10) * 10)


def analysis_size(display_w: int, display_h: int) -> tuple[int, int]:
    """Even analysis frame size that fits ANALYSIS_BOX with the display aspect."""
    if type(display_w) is not int or type(display_h) is not int or display_w <= 0 or display_h <= 0:
        raise FaceTrackUnavailable("Dimensioni del video non valide.")
    scale = min(ANALYSIS_BOX[0] / display_w, ANALYSIS_BOX[1] / display_h, 1.0)
    return max(2, round(display_w * scale / 2) * 2), max(2, round(display_h * scale / 2) * 2)


def opencv_detector() -> tuple[Detector, str]:
    """Local Haar cascade shipped inside the OpenCV wheel (no download)."""
    try:
        import cv2  # noqa: PLC0415 - optional extra
    except ImportError as exc:
        raise FaceTrackUnavailable(INSTALL_HINT) from exc
    path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if not path.is_file():
        raise FaceTrackUnavailable(INSTALL_HINT)
    classifier = cv2.CascadeClassifier(str(path))
    if classifier.empty():
        raise FaceTrackUnavailable(INSTALL_HINT)

    def detect(gray):
        boxes, neighbours = classifier.detectMultiScale2(gray, scaleFactor=1.1, minNeighbors=4, minSize=(24, 24))
        return [(float(b[0]), float(b[1]), float(b[2]), float(b[3]), int(n)) for b, n in zip(boxes, neighbours)]
    return detect, "opencv-" + str(cv2.__version__)[:32]


def _frames(source: Path, *, size: tuple[int, int], interval_ms: int, library_input: bool, ffmpeg_exe: str):
    w, h = size
    command = [ffmpeg_exe, "-hide_banner", "-nostdin", "-v", "error",
               *(["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm"] if library_input else []),
               "-i", str(source), "-an", "-sn", "-dn",
               "-vf", f"fps=fps=1000/{interval_ms},scale={w}:{h},format=gray",
               "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        frame = w * h
        while True:
            data = proc.stdout.read(frame)
            if len(data) < frame:
                break
            yield data
    finally:
        proc.stdout.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def detect_track(source: Path, *, duration_ms: int, display_w: int, display_h: int,
                 library_input: bool = True, detector: Detector | None = None,
                 detector_id: str | None = None) -> dict:
    """Decode bounded gray frames and detect faces; returns a track document."""
    if (not isinstance(source, Path) or not source.is_file() or source.is_symlink()
            or type(duration_ms) is not int or not 0 < duration_ms <= MAX_DURATION_MS):
        raise FaceTrackUnavailable("Rilevamento volto: take mancante o oltre 30 minuti.")
    if detector is None:
        detector, detector_id = opencv_detector()
    try:
        import numpy as np  # noqa: PLC0415 - comes with OpenCV
    except ImportError as exc:
        raise FaceTrackUnavailable(INSTALL_HINT) from exc
    from pausio.media import require_binary
    size = analysis_size(display_w, display_h)
    interval = sample_interval(duration_ms)
    limit = duration_ms // interval + 1
    raw = []
    import time
    deadline = time.monotonic() + TIMEOUT_S
    for index, data in enumerate(_frames(source, size=size, interval_ms=interval, library_input=library_input,
                                         ffmpeg_exe=require_binary("ffmpeg"))):
        if index >= limit or time.monotonic() > deadline:
            break
        gray = np.frombuffer(data, dtype=np.uint8).reshape(size[1], size[0])
        boxes = [(x / size[0], y / size[1], bw / size[0], bh / size[1], n) for x, y, bw, bh, n in detector(gray)]
        raw.append((index * interval, boxes))
    if not raw:
        raise FaceTrackUnavailable("Rilevamento volto: nessun fotogramma decodificato dal take.")
    return build_track(raw, interval_ms=interval, duration_ms=duration_ms,
                       frame=size, aspect=display_w / display_h, detector_id=detector_id or "custom")


def _pick(boxes: Iterable) -> tuple[tuple | None, bool]:
    """Largest plausible box (the speaker) and whether a second large face exists."""
    rows = sorted((b for b in boxes if b[2] > 0 and b[3] > 0), key=lambda b: b[2] * b[3], reverse=True)
    if not rows:
        return None, False
    x, y, w, h, n = rows[0]
    multi = len(rows) > 1 and rows[1][2] * rows[1][3] >= SECONDARY_FACE_AREA * w * h
    clamp = lambda v: max(0.0, min(1.0, v))  # noqa: E731
    return (clamp(x + w / 2), clamp(y + h / 2), clamp(w), clamp(h), max(0.0, min(1.0, n / 24))), multi


def build_track(raw: list, *, interval_ms: int, duration_ms: int, frame: tuple[int, int], aspect: float,
                detector_id: str) -> dict:
    """Raw per-sample detections -> smoothed, gap-filled, versioned document (pure)."""
    picked = []
    multi = 0
    for t, boxes in raw:
        box, many = _pick(boxes)
        multi += many
        picked.append((t, box))
    detected = [(i, t, b) for i, (t, b) in enumerate(picked) if b is not None]
    smooth = {}
    for k, (i, t, b) in enumerate(detected):
        window = [d for d in detected[max(0, k - SMOOTH_RADIUS):k + SMOOTH_RADIUS + 1]
                  if abs(d[1] - t) <= SMOOTH_MAX_SPAN_MS]
        smooth[i] = tuple(statistics.median(d[2][j] for d in window) for j in range(4)) + (b[4],)
    samples = []
    interpolated = 0
    keys = sorted(smooth)
    for i, (t, _) in enumerate(picked):
        if i in smooth:
            box, filled = smooth[i], 0
        else:
            before = max((k for k in keys if k < i), default=None)
            after = min((k for k in keys if k > i), default=None)
            box, filled = None, 0
            if before is not None and after is not None and picked[after][0] - picked[before][0] <= MAX_GAP_FILL_MS + interval_ms:
                f = (t - picked[before][0]) / (picked[after][0] - picked[before][0])
                box = tuple(smooth[before][j] + (smooth[after][j] - smooth[before][j]) * f for j in range(4)) + (0.0,)
                filled = 1
                interpolated += 1
        if box is None:
            samples.append([t])
        else:
            samples.append([t, *(round(v, 4) for v in box[:4]), round(box[4], 2), filled])
    found = len(detected)
    boxes = [s for s in samples if len(s) > 1]
    median_box = None
    if boxes:
        median_box = {k: round(statistics.median(s[j] for s in boxes), 4)
                      for j, k in enumerate(("center_x", "center_y", "width", "height"), start=1)}
    summary = {
        "status": "ready" if found else "no_face",
        "samples": len(samples), "detected": found, "interpolated": interpolated,
        "coverage_pct": round(100 * len(boxes) / len(samples), 1) if samples else 0.0,
        "multi_face_samples": multi,
        "multi_face_pct": round(100 * multi / found, 1) if found else 0.0,
        "median_box": median_box,
    }
    return {"format": FORMAT, "version": VERSION, "method": METHOD, "detector": detector_id,
            "coordinates": "normalized_display_frame", "box": "center_x,center_y,width,height",
            "duration_ms": duration_ms, "sample_interval_ms": interval_ms,
            "frame": {"width": frame[0], "height": frame[1], "aspect": round(aspect, 6)},
            "samples": samples, "summary": summary,
            "privacy": {"images_stored": False, "identity": False, "local_only": True}}


def validate_track(doc: object) -> dict:
    """Strict check of a cached document before any consumer uses it."""
    keys = {"format", "version", "method", "detector", "coordinates", "box", "duration_ms", "sample_interval_ms",
            "frame", "samples", "summary", "privacy"}
    if (not isinstance(doc, dict) or set(doc) != keys or doc["format"] != FORMAT or doc["version"] != VERSION
            or doc["method"] != METHOD or type(doc["duration_ms"]) is not int
            or type(doc["sample_interval_ms"]) is not int or doc["sample_interval_ms"] < SAMPLE_INTERVAL_MS
            or not isinstance(doc["samples"], list) or len(doc["samples"]) > MAX_SAMPLES + 1):
        raise ValueError("Traccia volto non valida.")
    frame = doc["frame"]
    if not isinstance(frame, dict) or not isinstance(frame.get("aspect"), (int, float)) or not 0.1 <= frame["aspect"] <= 10:
        raise ValueError("Traccia volto non valida.")
    last = -1
    for row in doc["samples"]:
        if (not isinstance(row, list) or len(row) not in (1, 7) or type(row[0]) is not int or row[0] <= last
                or any(not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= 1 for v in row[1:6])
                or (len(row) == 7 and row[6] not in (0, 1))):
            raise ValueError("Traccia volto non valida.")
        last = row[0]
    return doc


def public_summary(doc: dict | None, metadata: dict | None = None) -> dict | None:
    """Coverage-only view (no per-sample boxes) for take listings."""
    source = doc["summary"] if doc else (metadata or {}).get("summary")
    if not source:
        return None
    meta = doc or metadata
    return {"status": source["status"], "coverage_pct": source["coverage_pct"], "samples": source["samples"],
            "multi_face_pct": source["multi_face_pct"], "method": meta.get("method"),
            "version": meta.get("version"), "sample_interval_ms": meta.get("sample_interval_ms")}
