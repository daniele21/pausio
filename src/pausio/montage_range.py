"""Multi-take range previews (issue #65): render only a few seconds.

One deterministic compiler: ``media.render(range_window=...)`` decodes only
the KEEP pieces that intersect the window and runs the same graph as the full
preview (captions, scenes, graphics, PIP, B-roll, motion, dips, mix and the
full-timeline mastering plan). This module owns the bounded cache:

* artifacts live in ``assemblies/<session>/<variant>/ranges/`` so the
  ``preview-*``/``review-*`` globs of readiness/compare and the measurement
  ledger never see them;
* ``range-<fingerprint>.mp4`` + ``.json`` where the fingerprint covers the
  exact tape document digest (source SHA-256s, revision, every command), the
  quantized window, the renderer profile and the FFmpeg identity;
* the sidecar is published before the video and an entry is valid only when
  both exist, belong to the CURRENT tape digest and re-validate; nothing from
  an older revision is ever listed, served or observed;
* newest ``RANGE_KEEP`` entries per variant; range audio is never measured,
  never written to the ledger and never counts as a measured preview.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

from .library_media import ffmpeg_identity
from .media import probe, render
from .media_library import LibraryError, _id, _private_directory
from .preview_window import plan_range, range_window
from .project_commands import default_audio_mix

RANGE_PROFILE = "range-preview-540x960-v2"   # same size/encoder as the full preview; v2 adds loudnorm
RANGE_SIZE = (540, 960)
RANGE_KEEP = 6
_NAME = re.compile(r"range-([0-9a-f]{64})\.(mp4|json)")
_FIELDS = {"schema_version", "fingerprint", "tape", "revision", "start_ms", "duration_ms",
           "profile", "ffmpeg", "audio_master", "loudness_measured", "pre_roll_ms", "post_roll_ms", "pieces",
           "loudnorm"}
_AUDIO = ("full_timeline_plan", "not_requested", "no_audio")
# Predicted FFmpeg loudnorm mode of the full-timeline plan (audio_master.loudnorm_mode):
# "dynamic_fallback" means the range's loudness only approximates the full render.
_LOUDNORM = ("linear", "dynamic_fallback", "not_applicable", "unknown")


def tape_digest(tape) -> str:
    # Same content address as SessionStudio._artifact and montage_access.fingerprint.
    return hashlib.sha256(json.dumps(tape.as_dict(), sort_keys=True).encode()).hexdigest()


def fingerprint(digest: str, window: tuple[int, int], ffmpeg: str) -> str:
    return hashlib.sha256(json.dumps({"tape": digest, "start_ms": window[0], "duration_ms": window[1],
                                      "profile": RANGE_PROFILE, "ffmpeg": ffmpeg},
                                     sort_keys=True).encode()).hexdigest()


def _folder(lib, session, variant, *, create: bool):
    base = lib.root / "assemblies" / _id(session) / _id(variant) / "ranges"
    if not create:
        return None if base.is_symlink() or not base.is_dir() else base
    return _private_directory(_private_directory(_private_directory(_private_directory(
        lib.root / "assemblies") / _id(session)) / _id(variant)) / "ranges")


def window_for(tape, start_ms, duration_ms) -> tuple[int, int]:
    if not tape.view.clips:
        raise LibraryError("Aggiungi clip prima dell'anteprima di intervallo.")
    try:
        return range_window(start_ms, duration_ms, sum(c["end_ms"] - c["start_ms"] for c in tape.view.clips))
    except ValueError as exc:
        raise LibraryError(str(exc)) from None


def _read(path: Path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
            return None
        entry = json.loads(path.read_text(encoding="utf-8"))
        ints = ("revision", "start_ms", "duration_ms", "pre_roll_ms", "post_roll_ms", "pieces")
        if (not isinstance(entry, dict) or set(entry) != _FIELDS or entry["schema_version"] != 1
                or entry["profile"] != RANGE_PROFILE or entry["audio_master"] not in _AUDIO
                or entry["loudness_measured"] is not False or entry["loudnorm"] not in _LOUDNORM
                or any(type(entry[k]) is not int or entry[k] < 0 for k in ints)
                or not all(isinstance(entry[k], str) for k in ("fingerprint", "tape", "ffmpeg"))
                or path.name != f"range-{entry['fingerprint']}.json"
                or fingerprint(entry["tape"], (entry["start_ms"], entry["duration_ms"]), entry["ffmpeg"]) != entry["fingerprint"]):
            return None
        return entry
    except (OSError, ValueError, TypeError):
        return None


def _entries(folder):
    """Valid (entry, video path) pairs, newest first."""
    if folder is None:
        return []
    rows = []
    for meta in folder.glob("range-*.json"):
        if not _NAME.fullmatch(meta.name):
            continue
        entry = _read(meta)
        video = meta.with_suffix(".mp4")
        try:
            if entry and not video.is_symlink() and video.is_file() and video.stat().st_size > 0:
                rows.append((video.stat().st_mtime_ns, entry, video))
        except OSError:
            continue
    return [(e, v) for _, e, v in sorted(rows, key=lambda r: r[0], reverse=True)]


def public(entry, *, reused=False) -> dict:
    return {"start_ms": entry["start_ms"], "duration_ms": entry["duration_ms"],
            "end_ms": entry["start_ms"] + entry["duration_ms"], "revision": entry["revision"],
            "audio_master": entry["audio_master"], "loudness_measured": False,
            "pre_roll_ms": entry["pre_roll_ms"], "post_roll_ms": entry["post_roll_ms"],
            "loudnorm": entry["loudnorm"], "loudness_approximate": entry["loudnorm"] in ("dynamic_fallback", "unknown"),
            "timebase": "edited_output", "reused": reused}


def listing(lib, session, variant, tape) -> list[dict]:
    digest = tape_digest(tape)
    return [public(e) for e, _ in _entries(_folder(lib, session, variant, create=False)) if e["tape"] == digest]


def find(lib, session, variant, tape, start_ms, end_ms):
    """Newest current-tape range containing [start_ms, end_ms), else None."""
    digest = tape_digest(tape)
    for entry, video in _entries(_folder(lib, session, variant, create=False)):
        if entry["tape"] == digest and entry["start_ms"] <= start_ms and end_ms <= entry["start_ms"] + entry["duration_ms"]:
            return entry, video
    return None


def media(lib, session, variant, tape, start_ms, duration_ms) -> Path:
    if not all(isinstance(v, str) and v.isdigit() and len(v) <= 9 for v in (start_ms, duration_ms)):
        raise LibraryError("Intervallo non valido.")
    window = (int(start_ms), int(duration_ms))
    digest = tape_digest(tape)
    for entry, video in _entries(_folder(lib, session, variant, create=False)):
        if entry["tape"] == digest and (entry["start_ms"], entry["duration_ms"]) == window:
            return video
    raise LibraryError("Anteprima di intervallo non disponibile o superata da una modifica.")


def request(lib, session, variant, tape, start_ms, duration_ms):
    """Quantized window plus a published range for the exact fingerprint, if any."""
    window = window_for(tape, start_ms, duration_ms)
    folder = _folder(lib, session, variant, create=False)
    if folder is not None:
        fp = fingerprint(tape_digest(tape), window, ffmpeg_identity())
        entry, video = _read(folder / f"range-{fp}.json"), folder / f"range-{fp}.mp4"
        try:
            if entry and not video.is_symlink() and video.is_file() and video.stat().st_size > 0:
                os.utime(video)  # most recently used survives pruning
                return window, public(entry, reused=True)
        except OSError:
            pass
    return window, None


def _audio_master(tape) -> str:
    if not (any(c["source"]["has_audio"] for c in tape.view.clips) or tape.view.audio_clips):
        return "no_audio"
    return "full_timeline_plan" if tape.view.multi_audio["enabled"] else "not_requested"


def _paths(studio, lib, session, tape, plan):
    """Verified paths of every file FFmpeg will read; other originals are
    passed but never opened. Processed audio analyzes the whole montage."""
    studio._check_sources(lib, session, tape)
    from . import composition_assets as assets
    processed = (tape.view.multi_audio["enabled"] or any(c.get("gain_db", 0) for c in tape.view.clips)
                 or bool(tape.view.audio_clips) or tape.view.audio_mix != default_audio_mix())
    needed = {c["source"]["sha256"] for c in tape.view.clips} if processed else {
        tape.view.clips[index]["source"]["sha256"] for index, *_ in plan["pieces"]}
    paths = {}
    for clip in tape.view.clips:
        sha = clip["source"]["sha256"]
        if sha in paths:
            continue
        row = lib._asset(session, sha)
        path = lib._original_path(row)
        if path.is_symlink() or not path.is_file():
            raise LibraryError("Originale mancante; reimporta il take.")
        paths[sha] = studio._verify_cached(lib, path, row["size_bytes"], sha) if sha in needed else path
    for row in (*tape.view.audio_clips, *tape.view.image_overlays, *tape.view.video_overlays):
        paths[row["asset_sha256"]] = assets.path(lib, session, assets.get(lib, session, row["asset_sha256"]))
    return paths


def _publish(folder: Path, name: str, raw: bytes, tmp: Path) -> None:
    staged = tmp / (uuid.uuid4().hex + ".json")
    with staged.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    staged.replace(folder / name)


def _prune(folder: Path) -> None:
    keep = {v.name for _, v in _entries(folder)[:RANGE_KEEP]}
    keep |= {name.removesuffix(".mp4") + ".json" for name in keep}
    for path in folder.iterdir():
        if _NAME.fullmatch(path.name) and path.name not in keep and not path.is_symlink():
            path.unlink(missing_ok=True)


def run(studio, lib, body) -> dict:
    """Render, verify and atomically publish one range for the saved tape."""
    session, variant = body["session"], body["variant"]
    # Same writer lease as full renders: the saved tape cannot change while
    # encoding; it is still re-read and compared before anything is published.
    with lib._write():
        tape = studio._tape(lib, session, variant)
        if tape.revision != body["revision"]:
            raise LibraryError("Il montaggio è cambiato; ripeti l'anteprima di intervallo.")
        window = window_for(tape, body["start_ms"], body["duration_ms"])
        if window != (body["start_ms"], body["duration_ms"]):
            raise LibraryError("Intervallo non valido.")
        has_audio = any(c["source"]["has_audio"] for c in tape.view.clips)
        plan = plan_range([c["end_ms"] - c["start_ms"] for c in tape.view.clips], window,
                          has_audio=has_audio or bool(tape.view.audio_clips))
        paths = _paths(studio, lib, session, tape, plan)
        digest, ffmpeg = tape_digest(tape), ffmpeg_identity()
        fp = fingerprint(digest, window, ffmpeg)
        folder = _folder(lib, session, variant, create=True)
        output, meta = folder / f"range-{fp}.mp4", folder / f"range-{fp}.json"
        if output.is_symlink() or meta.is_symlink():
            raise LibraryError("Destinazione non sicura.")
        lib._space(window[1] * 1600 + 8 * 1024**2)
        segments, inputs, options = studio._render_inputs(tape, paths)
        with tempfile.TemporaryDirectory(prefix=".range-", dir=folder) as tmp:
            staged = Path(tmp) / "range.mp4"
            plan_audio = {}
            render(inputs[0][0], staged, segments, size=RANGE_SIZE, range_window=window,
                   range_audio=plan_audio, **options)
            info = probe(staged)
            if (abs(info.duration_ms - window[1]) > 100 or (info.width, info.height) != RANGE_SIZE
                    or info.has_audio != (has_audio or bool(tape.view.audio_clips))):
                raise LibraryError("Intervallo non coerente con durata, risoluzione o audio del montaggio.")
            current = studio._tape(lib, session, variant)
            if studio.closed or tape_digest(current) != digest:
                raise LibraryError("Il montaggio è cambiato; intervallo scartato.")
            entry_audio = _audio_master(tape)
            entry = {"schema_version": 1, "fingerprint": fp, "tape": digest, "revision": tape.revision,
                     "start_ms": window[0], "duration_ms": window[1], "profile": RANGE_PROFILE,
                     "ffmpeg": ffmpeg, "audio_master": _audio_master(tape), "loudness_measured": False,
                     "pre_roll_ms": plan["pre_roll_ms"], "post_roll_ms": plan["post_roll_ms"],
                     "pieces": len(plan["pieces"]),
                     "loudnorm": plan_audio.get("loudnorm", "not_applicable") if entry_audio != "no_audio" else "not_applicable"}
            staged.chmod(0o600)
            _publish(folder, meta.name, json.dumps(entry, ensure_ascii=False).encode("utf-8"), Path(tmp))
            staged.replace(output)
        _prune(folder)
        return public(entry)
