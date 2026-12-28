"""Transient Studio-only audition. Never publishes a preview or changes a tape."""
import tempfile
import threading
from pathlib import Path

from . import composition_assets, sound_comparison, timeline_remap
from .media import render, probe, require_binary, _run
from .media_library import LibraryError

_slot = threading.BoundedSemaphore(1)


def monitor(studio, body):
    if not isinstance(body, dict):
        raise LibraryError("Richiesta non valida.")
    audio = "clip_id" in body
    comparison = "intensity" in body
    extra = ["version", "intensity", "preview_key"] if comparison else ["clip_id"] if audio else []
    studio._keys(body, ["session", "variant", "revision", *extra])
    session, variant = body["session"], body["variant"]
    if not _slot.acquire(blocking=False):
        raise LibraryError("Ascolto in corso. Riprova tra poco.")
    try:
        with studio.library() as lib, tempfile.TemporaryDirectory(prefix="pausio-listen-") as tmp:
            with studio.lock:
                tape = studio._tape(lib, session, variant)
                if type(body["revision"]) is not int or tape.revision != body["revision"]:
                    raise LibraryError("Versione cambiata. Ricarica il montaggio.")
                if not tape.view.clips or studio.closed or studio.job["status"] == "running":
                    raise LibraryError("Attendi il completamento del montaggio.")
                source = tape
                if comparison:
                    tape = sound_comparison.prepare(lib, source, body)
            if audio:
                clip = next((c for c in tape.view.audio_clips if c["id"] == body["clip_id"]), None)
                if not clip:
                    raise LibraryError("Clip assente dalla revisione.")
                row = composition_assets.get(lib, session, clip["asset_sha256"])
                if row["role"] not in {"music", "sfx", "riser", "voiceover"}:
                    raise LibraryError("Asset non audio.")
                path = composition_assets.path(lib, session, row)
                result = Path(tmp) / "clip.wav"
                _run([require_binary("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist",
                      "file,pipe", "-i", str(path), "-t", "600", "-map", "0:a:0", "-ac", "2",
                      "-ar", "24000", "-c:a", "pcm_s16le", str(result)], timeout_s=45)
                mime = "audio/wav"
            else:
                duration = timeline_remap.total_output_ms(tape.view.clips)
                if duration > 600000:
                    raise LibraryError("Monitor disponibile fino a 10 minuti.")
                paths = studio._check_sources(lib, session, tape, verify=True)
                segments, inputs, options = studio._render_inputs(tape, paths)
                if not comparison:
                    options["audio_fx"] = []
                result = Path(tmp) / "base.mp4"
                render(inputs[0][0], result, segments, size=(360, 640), **options)
                if probe(result).duration_ms < duration - max(150, len(segments)*50):
                    raise LibraryError("Base video incompleta.")
                mime = "video/mp4"
            if result.stat().st_size > 64 * 1024**2:
                raise LibraryError("Monitor oltre 64 MiB.")
            with studio.lock:
                current = studio._tape(lib, session, variant)
                if current.as_dict() != source.as_dict():
                    raise LibraryError("Versione cambiata durante la preparazione.")
                if comparison:
                    sound_comparison.prepare(lib, current, body, verify_only=True)
            return result.read_bytes(), mime
    finally:
        _slot.release()
