"""Bounded silent B-roll, tied to a private MP4/MOV asset and output timeline."""
from .image_overlays import IMAGE_FIELDS, validate_image_overlay

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov"})
MAX_VIDEO_BYTES = 32 * 1024**2
MAX_VIDEO_MS = 60_000
MAX_VIDEO_OVERLAYS = 4


def validate_video_overlay(raw, output_ms):
    if not isinstance(raw, dict) or set(raw) != IMAGE_FIELDS | {"source_start_ms", "full_frame"}:
        raise ValueError("Video B-roll: campi non validi.")
    name = raw["filename"]
    if not isinstance(name, str) or not any(name.lower().endswith(s) for s in VIDEO_EXTENSIONS):
        raise ValueError("Video B-roll: formato MP4/MOV richiesto.")
    validate_image_overlay({**{k:raw[k] for k in IMAGE_FIELDS}, "filename": name + ".png"}, output_ms)
    start = raw["source_start_ms"]
    if type(start) is not int or not 0 <= start <= MAX_VIDEO_MS - raw["duration_ms"] or type(raw["full_frame"]) is not bool:
        raise ValueError("Video B-roll: intervallo sorgente o layout non valido.")
    return dict(raw)


def validate_video_overlays(items, output_ms):
    if not isinstance(items, list) or len(items) > MAX_VIDEO_OVERLAYS:
        raise ValueError("Massimo quattro video B-roll.")
    ids = set()
    for raw in items:
        row = validate_video_overlay(raw, output_ms)
        if row["id"] in ids:
            raise ValueError("Video B-roll: ID duplicato.")
        ids.add(row["id"])
