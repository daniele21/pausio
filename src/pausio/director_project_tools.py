"""Project-grant branch of the legacy tools that stay in the v3 catalog.

docs/PRODUCTION_TREE_PLAN.md §5.2 and Appendix A keep source observation,
batch sampling, the composition catalog, creative resources and the VAD/face
analyses as existing tools, so the AI Director can analyse everything it needs
for art direction. Under the v3 **project** grant they take the grant's
``scope`` and never a ``variant``/``revision``: the grant covers every take of
the session and there is no variant tape to bind to. Proposals are addressed
by ``node_id`` and composed in memory with ``production_render.compose_tape``.

``SessionAccess.handle`` calls ``handle`` (Studio lock held) only after the
project scope was verified, Director activity recorded and the shared 60/min
read limit applied. Legacy grants never reach this module and keep their
handlers unchanged (``montage_access``, ``sound_profile``, ``session_access``).

Rules, per call:
* the arguments must match the tool's declared **project** branch
  (``mcp_tool_catalog.tool_argument_branch``, also checked by the bridge);
* every ``asset_id`` must be a take of the grant and of its session; node ids
  resolve in the grant's session only, and every take a composed path uses
  must be covered;
* budgets are the existing ones: frames 12/min and audio 4/min (the
  ``MontageAccess`` limiters shared with every observation tool) plus the
  rolling hourly Director caps (120 frames, 40 audio), one unit per returned
  frame; job starts 4/min; uploads 4/min; sound plans and checks count as v3
  analysis calls (12/min); sound sync 12/min;
* results are allowlisted: no paths, no take labels (original file names), no
  bytes beyond the existing bounded JPEG/WAV, and media is returned only while
  the grant is still active;
* analysis jobs (VAD benchmark, face framing, HyperFrames) use the Studio's
  single job slot; ``job_view`` exposes their results to ``pausio_get_job``
  (``analysis_job``) for this grant's scope only.

Errors are ``LibraryError`` with short Italian messages (the legacy tool
envelope: a plain MCP ``isError`` text).
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any, Callable

from . import mcp_tool_catalog as catalog
from .media import MediaError
from .media_library import LibraryError
from .production_contract import ProductionError
from .project_commands import ProjectFormatError
from .sound_quality_service import QualityRequest

OPERATIONS = frozenset({
    "pausio_get_take_frame", "pausio_get_take_audio",
    "pausio_list_shared_samples", "pausio_read_shared_sample",
    "pausio_import_montage_asset", "pausio_generate_hyperframes_asset",
    "pausio_get_sound_library", "pausio_sync_sound_library", "pausio_audition_brand_sound",
    "pausio_plan_sound_direction", "pausio_check_sound_quality",
    "pausio_analyze_montage_pauses", "pausio_analyze_montage_face",
})
# Tools whose scope-bearing call exists only as a project branch (the legacy
# call has no scope): any grant presenting its scope here is routed to this
# module, which refuses everything but the project grant.
PROJECT_ONLY = frozenset({"pausio_list_shared_samples"})

FRAMES_PER_MINUTE = 12
AUDIO_PER_MINUTE = 4
STARTS_PER_MINUTE = 4
UPLOADS_PER_MINUTE = 4
SOUND_WRITES_PER_MINUTE = 12
MAX_BENCHMARK_MS = 600_000
MAX_JOB_BYTES = 1024 * 1024
MAX_MESSAGE_CHARS = 300
JOB_KINDS = ("proxy", "audio-qc", "transcript", "evidence-pack", "vad-benchmark", "face-reframe", "hyperframes")
_UNCOVERED = "Take non coperto dall'accesso: chiedi all'autore di riavviare l'AI Director sul progetto."
_NOT_PROJECT = "Disponibile con l'accesso AI Director di progetto (project=true in pausio_list_sessions)."
_BRANCH = ("Con l'accesso AI Director di progetto ometti variant e revision: usa il ramo project "
           "(tool_argument_branches in pausio_get_capabilities).")
_REVOKED = "Accesso AI Director revocato durante la richiesta."
_GENERIC = "Analisi non riuscita; originali e proposte restano salvati."


# ------------------------------------------------------------------ entry

def is_project_scope(access: Any, args: Any) -> bool:
    """True when ``args`` present the active project grant's exact scope."""
    if not getattr(access, "project", False) or not access.summary().get("active"):
        return False
    scope = args.get("scope") if isinstance(args, dict) else None
    return (isinstance(scope, str) and isinstance(access.scope, str)
            and secrets.compare_digest(scope.encode(), access.scope.encode()))


def handle(studio: Any, access: Any, op: str, args: Any) -> Any:
    """Dispatch one project-branch call; raises ``LibraryError`` on refusal."""
    if op not in OPERATIONS or not is_project_scope(access, args) or not access.full_director:
        raise LibraryError(_NOT_PROJECT)
    if op == "pausio_read_shared_sample":
        studio._keys(args, ("scope", "sample_id", "kind"))
        if args["kind"] not in ("frames", "audio") or not isinstance(args["sample_id"], str):
            raise LibraryError("Campione non valido.")
    else:
        try:
            branch = catalog.tool_argument_branch(op, args)
        except ValueError as exc:
            raise LibraryError(str(exc)[:MAX_MESSAGE_CHARS]) from None
        if branch not in catalog.PROJECT_BRANCHES:
            raise LibraryError(_BRANCH)
    return _HANDLERS[op](studio, access, args)


# ---------------------------------------------------------------- helpers

def _limit(access: Any, queue: Any, count: int) -> None:
    try:
        access.limit(queue, count)
    except LibraryError:
        raise LibraryError("Limite di richieste raggiunto. Riprova tra un minuto.") from None


def _observe(access: Any, modality: str, count: int = 1) -> None:
    """Spend ``count`` units of the per-minute and rolling hourly budgets."""
    if not access.director or not access.director.get(modality):
        raise LibraryError("Osservazione non autorizzata da questo accesso.")
    per_minute = FRAMES_PER_MINUTE if modality == "frames" else AUDIO_PER_MINUTE
    queue = access.montage.frame_reads if modality == "frames" else access.montage.audio_reads
    if not 1 <= count <= per_minute:
        raise LibraryError("Troppi fotogrammi in una richiesta.")
    if not access.director_capacity(modality, count):
        raise LibraryError("Limite orario campioni AI Director raggiunto. Riprova più tardi.")
    _limit(access, queue, per_minute + 1 - count)  # needs `count` free slots of the per-minute quota
    for _ in range(count - 1):
        queue.append(queue[-1])
    access.director_record(modality, count)


def _still_active(access: Any) -> None:
    if not access.summary().get("active") or not access.project:
        raise LibraryError(_REVOKED)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _take(studio: Any, lib: Any, access: Any, asset: str) -> dict:
    if asset not in access.assets:
        raise LibraryError(_UNCOVERED)
    return studio._source(lib, access.session, asset)


def _original(studio: Any, lib: Any, access: Any, asset: str) -> Path:
    """Verified original of a covered take (hash checked once per file signature)."""
    row = lib._asset(access.session, asset)
    path = lib._original_path(row)
    if path.is_symlink() or not path.is_file():
        raise LibraryError("Take non disponibile.")
    return studio._verify_cached(lib, path, row["size_bytes"], asset)


def _media_error(exc: Exception) -> LibraryError:
    return LibraryError(str(exc)[:MAX_MESSAGE_CHARS] or "Media non disponibile.")


def _compose(studio: Any, lib: Any, access: Any, node_id: str, stages: tuple[str, ...]) -> tuple[list, Any, str]:
    """Path (root → node), composed in-memory tape and digest of a node of ``stages``."""
    from . import production_render, production_tree_store
    try:
        path = production_tree_store.load_path(lib.db, access.session, node_id)
    except (ProductionError, sqlite3.Error):
        raise LibraryError("Proposta non trovata.") from None
    if not path or path[-1].get("node_id") != node_id:
        raise LibraryError("Proposta non trovata.")
    if path[-1].get("stage") not in stages:
        raise LibraryError(f"Serve una proposta di tipo {' o '.join(stages)}.")
    try:
        tape, digest = production_render.compose_tape(studio, lib, access.session, path)
    except ProductionError as exc:
        raise LibraryError(f"Percorso non componibile: {exc.message}"[:MAX_MESSAGE_CHARS]) from None
    if any(clip["source"]["sha256"] not in access.assets for clip in tape.view.clips):
        raise LibraryError(_UNCOVERED)
    return path, tape, digest


# --------------------------------------------------------- source frames/audio

def _take_frame(studio: Any, access: Any, args: dict) -> dict:
    from .media_observation import ObservationError, frame_jpeg
    asset, at = args["asset_id"], args["at_ms"]
    with studio.library() as lib:
        meta = _take(studio, lib, access, asset)
        if at >= meta["duration_ms"]:
            raise LibraryError("at_ms fuori dal take (tempo sorgente).")
        path = _original(studio, lib, access, asset)
    _observe(access, "frames")
    try:
        raw = frame_jpeg(path, at, library_input=True)
    except ObservationError as exc:
        raise _media_error(exc) from None
    _still_active(access)
    return {"timebase": "source", "asset_id": asset,
            "frames": [{"at_ms": at, "mimeType": "image/jpeg", "data_base64": _b64(raw)}]}


def _take_audio(studio: Any, access: Any, args: dict) -> dict:
    from .audio_observation import audio_wav
    from .mcp_audio_observation import AudioContextError, _levels
    from .media_observation import ObservationError
    asset, start, length = args["asset_id"], args["start_ms"], args["duration_ms"]
    with studio.library() as lib:
        meta = _take(studio, lib, access, asset)
        if not meta["has_audio"]:
            raise LibraryError("Take senza traccia audio.")
        if start + length > meta["duration_ms"]:
            raise LibraryError("Estratto fuori dal take (tempo sorgente).")
        path = _original(studio, lib, access, asset)
    _observe(access, "audio")
    try:
        raw = audio_wav(path, start, length, library_input=True)
        levels = _levels(raw)
    except (ObservationError, AudioContextError) as exc:
        raise _media_error(exc) from None
    _still_active(access)
    return {"timebase": "source", "asset_id": asset, "start_ms": start, "requested_duration_ms": length,
            "levels": levels, "mimeType": "audio/wav", "data_base64": _b64(raw)}


# ------------------------------------------------------------ sample batches

def _pack(studio: Any, access: Any) -> Any:
    pack = studio.pack if studio.pack_summary(access.session) is not None else None
    if pack is None or pack.session != access.session:
        raise LibraryError("Nessun campione pronto: usa pausio_prepare_samples e attendi la fine in pausio_list_takes.")
    if any(sample["asset_id"] not in access.assets for sample in pack.manifest["samples"]):
        raise LibraryError(_UNCOVERED)
    return pack


def _sample_files(sample: dict, kind: str) -> list[dict]:
    wanted = "frame" if kind == "frames" else "audio"
    return [f for f in sample["files"] if f["kind"] == wanted]


def _list_samples(studio: Any, access: Any, args: dict) -> dict:
    pack = _pack(studio, access)
    return {"scope": access.scope, "timebase": "original-source-ms", "consent": "project_grant",
            "samples": [{**{k: s[k] for k in ("asset_id", "sample_id", "start_ms", "end_ms")},
                         "available": [k for k in ("frames", "audio") if _sample_files(s, k)]}
                        for s in pack.manifest["samples"]]}


def _read_sample(studio: Any, access: Any, args: dict) -> dict:
    from .mcp_audio_observation import AudioContextError, _levels
    pack = _pack(studio, access)
    sample = next((s for s in pack.manifest["samples"] if s["sample_id"] == args["sample_id"]), None)
    if sample is None:
        raise LibraryError("Campione sconosciuto.")
    kind = args["kind"]
    files = _sample_files(sample, kind)
    if not files:
        raise LibraryError("Campione non disponibile.")
    _observe(access, kind, len(files) if kind == "frames" else 1)
    result = {**{k: sample[k] for k in ("asset_id", "sample_id", "start_ms", "end_ms")},
              "timebase": "original-source-ms"}
    if kind == "frames":
        result["frames"] = [{"at_ms": f["requested_ms"], "mimeType": "image/jpeg",
                             "data_base64": _b64(pack.files[f["file"]][1])} for f in files]
    else:
        raw = pack.files[files[0]["file"]][1]
        result.update(data_base64=_b64(raw), decoded_duration_ms=files[0]["decoded_duration_ms"],
                      mimeType="audio/wav")
        try:
            result["levels"] = _levels(raw)
        except AudioContextError:
            result["levels"] = None
    _still_active(access)
    return result


# ------------------------------------------------- composition catalog, HyperFrames

def catalog_view(studio: Any, lib: Any, session: str, limit: int = 200) -> list[dict]:
    """Allowlisted session composition catalog (no labels: author file names)."""
    from . import composition_assets
    keep = ("sha256", "filename", "role", "size_bytes", "duration_ms", "width", "height", "provenance",
            "brand_sound_id")
    return [{k: row[k] for k in keep if k in row} for row in composition_assets.catalog(lib, session)[:limit]]


def _import_asset(studio: Any, access: Any, args: dict) -> dict:
    from . import composition_assets
    from .mcp_assets import AssetToolError, decode_media
    role = args["role"]
    if not access.asset_upload:
        raise LibraryError("Importazione non inclusa in questo accesso.")
    _limit(access, access.uploads, UPLOADS_PER_MINUTE)
    try:
        raw, name = decode_media(args, role if role in {"image", "video"} else "audio")
    except AssetToolError as exc:
        raise LibraryError(str(exc)[:MAX_MESSAGE_CHARS]) from None
    with studio.mutation(), studio.library() as lib:
        access.refresh_composition(lib)
        try:
            row = composition_assets.ingest(lib, access.session, name, io.BytesIO(raw), len(raw), role,
                                            provenance=args["origin"])
        except MediaError:
            raise LibraryError("Formato, durata o codec dell'asset non valido.") from None
        _still_active(access)
        access.composition = access.composition | {row["sha256"]}
    asset = {k: v for k, v in row.items() if k not in {"label", "session_id", "suffix"}}
    return {"asset": asset, "placed": False,
            "usage": "Reference asset.sha256 and asset.filename in proposal commands (image.overlay.add, "
                     "video.overlay.add in a look; audio.add in a sound). Nothing was placed."}


def _hyperframes(studio: Any, access: Any, args: dict) -> dict:
    if not access.asset_upload or not access.prepare:
        raise LibraryError("Importazione non inclusa in questo accesso.")
    _limit(access, access.uploads, UPLOADS_PER_MINUTE)
    _limit(access, access.starts, STARTS_PER_MINUTE)
    studio.start_job({"kind": "hyperframes", "session": access.session, "start_ms": args["start_ms"],
                      "recipe": args["recipe"]}, request_scope=access.scope)
    return {"accepted": True, "kind": "hyperframes", "shared_media": False,
            "poll": "pausio_get_job (analysis_job.hyperframes)"}


# --------------------------------------------------------------------- sound

def _sound_view(studio: Any, lib: Any) -> dict:
    from . import sound_library, sound_profile
    return {"profile_id": sound_profile.BRAND,
            "drive_configured": bool(os.getenv(sound_library.DRIVE_ENV)),
            "sync": dict(studio.sound_sync.state),
            "catalog": sound_library.inventory(lib),
            "intensities": list(sound_profile.LEVELS),
            "fields": {k: {"label": v[0], "choices": sound_profile.options(k)}
                       for k, v in sound_profile.FIELDS.items()},
            "usage": "Cached asset_id/asset_filename go in audio.add clip.asset_sha256/clip.filename of a sound "
                     "proposal; its settings {music, intensity, slots?, smart_mix?} use these choices. Plan "
                     "placements with pausio_plan_sound_direction on a look proposal."}


def _sound_library(studio: Any, access: Any, args: dict) -> dict:
    with studio.library() as lib:
        return _sound_view(studio, lib)


def _sync_sound(studio: Any, access: Any, args: dict) -> dict:
    if studio.closed or studio.job["status"] == "running":
        raise LibraryError("Studio chiuso o elaborazione in corso.")
    _limit(access, access.montage.experiment_writes, SOUND_WRITES_PER_MINUTE)
    with studio.library() as lib:
        studio.sound_sync.start(studio, access.scope)
        return _sound_view(studio, lib)


def _audition(studio: Any, access: Any, args: dict) -> dict:
    from . import sound_library
    from .audio_observation import brand_excerpt
    from .mcp_audio_observation import AudioContextError, _levels
    from .media_observation import ObservationError
    item = sound_library.lookup(args["sound_id"])
    start = args["start_ms"]
    if not 0 <= start < item["duration_ms"]:
        raise LibraryError("Posizione di ascolto non valida.")
    with studio.library() as lib:
        data = sound_library.cached(lib, item)
    _observe(access, "audio")
    try:
        raw = brand_excerpt(data, start)
        levels = _levels(raw)
    except (ObservationError, AudioContextError):
        raise LibraryError("Anteprima sonora non disponibile.") from None
    _still_active(access)
    return {"sound_id": item["id"], "start_ms": start, "data_base64": _b64(raw), **levels}


def _profile_settings(value: Any, director: Any) -> tuple[dict, dict]:
    """Sound-profile settings from v3 sound proposal settings (+ optional director
    options), validated exactly like a sound proposal; returns (settings, given)."""
    from . import sound_profile
    from .proposal_payloads import PayloadError, _settings as proposal_settings
    settings = sound_profile.defaults()
    given: dict = {}
    if value is not None:
        try:
            given = proposal_settings(value)
        except PayloadError as exc:
            raise LibraryError(f"{exc.field}: {exc.message}"[:MAX_MESSAGE_CHARS]) from None
        settings["intensity"] = given["intensity"]
        for key, slot in given.get("slots", {}).items():
            settings["slots"][key] = dict(slot)
        settings["slots"]["music"] = {**settings["slots"]["music"],
                                      "sound": given["music"] if given["music"] is not None else "off"}
        if "smart_mix" in given:
            settings["smart_mix"] = dict(given["smart_mix"])
    if director is not None:
        settings["director"] = dict(director)
    sound_profile.validate(settings)
    return settings, given


def _plan_sound(studio: Any, access: Any, args: dict) -> dict:
    from . import sound_director, sound_library, sound_profile
    from .production_access import PER_MINUTE
    _limit(access, access.v3_calls["analysis"], PER_MINUTE["analysis"])
    settings, given = _profile_settings(args.get("settings"), args.get("director"))
    node_id = args["node_id"]
    with studio.library() as lib:
        _, tape, digest = _compose(studio, lib, access, node_id, ("look",))
        outro = (tape.view.style_profile or {}).get("outro", {}).get("template", "A")
        plan = sound_director.plan(tape, {"settings": settings, "outro": outro, "version": 0},
                                   sound_library.shared_catalog(lib))
    resolved = sound_profile.resolve(settings, outro)
    proposal = {"music": resolved.get("music"), "intensity": settings["intensity"],
                **{k: given[k] for k in ("slots", "smart_mix") if k in given}}
    return {"node_id": node_id, "digest": digest, "clock": "output", "advisory": True,
            "settings_for_proposal": proposal,
            **{k: plan[k] for k in ("hook_ms", "cues", "skipped", "missing", "commands", "smart_mix",
                                    "blocked", "manual_count")},
            "usage": "Put commands unchanged and settings_for_proposal in pausio_propose stage sound with "
                     "parent_id = node_id (dry_run first). missing lists brand sounds to sync first."}


@dataclass(frozen=True)
class _QualitySnapshot:
    node_id: str
    tape: Any
    digest: str
    profile: dict
    available: dict
    preview: Path | None
    stamp: tuple | None


def _quality_snapshot(studio: Any, access: Any, args: dict) -> _QualitySnapshot:
    from . import production_render, sound_library, sound_profile
    if not is_project_scope(access, args):
        raise LibraryError(_REVOKED)
    node_id = args["node_id"]
    with studio.library() as lib:
        path, tape, digest = _compose(studio, lib, access, node_id, ("sound",))
        settings, _ = _profile_settings(path[-1]["payload"].get("settings"), None)
        profile = {"settings": settings, "outro": "A", "version": 0, "profile_id": sound_profile.BRAND}
        preview = stamp = None
        try:
            found = production_render.media_target(studio, {"session": access.session, "node_id": node_id,
                                                            "kind": "preview"}, access=access)
        except ProductionError:
            found = None
        if found is not None:
            preview = Path(found[0])
            info = preview.stat()
            stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        available = sound_library.shared_catalog(lib)
    return _QualitySnapshot(node_id, tape, digest, profile, available, preview, stamp)


@dataclass(frozen=True)
class ProjectQualityRequest(QualityRequest):
    """Sound QC of a sound proposal, run like ``QualityRequest``: the HTTP handler
    calls ``run`` after leaving the Studio lock, so decoding never holds it."""

    def run(self, studio: Any, access: Any = None) -> dict:
        from .sound_quality import report
        if access is None:
            raise LibraryError(_NOT_PROJECT)
        if not studio.quality_lock.acquire(blocking=False):
            raise LibraryError("Controllo audio già in corso.")
        try:
            with studio.lock:
                before = _quality_snapshot(studio, access, self.args)
                if before.preview is not None:
                    _observe(access, "audio")
            result = report(before.tape, before.profile, before.available, before.preview)
            with studio.lock:
                after = _quality_snapshot(studio, access, self.args)
                if (after.digest != before.digest or after.stamp != before.stamp
                        or after.available.keys() != before.available.keys()):
                    raise LibraryError("Proposta, anteprima o libreria cambiate. Ripeti il controllo.")
            return {**result, "node_id": before.node_id, "digest": before.digest, "clock": "output",
                    "intensity": before.profile["settings"]["intensity"], "brand": before.profile["profile_id"],
                    "preview_available": before.preview is not None}
        except OSError:
            raise LibraryError("Anteprima non disponibile. Rigenerala con pausio_render_proposals.") from None
        finally:
            studio.quality_lock.release()


def _check_sound(studio: Any, access: Any, args: dict) -> ProjectQualityRequest:
    from .production_access import PER_MINUTE
    _limit(access, access.v3_calls["analysis"], PER_MINUTE["analysis"])
    return ProjectQualityRequest(dict(args))


# ------------------------------------------------------------ analysis jobs

def _start_job(studio: Any, access: Any, kind: str, total: int,
               work: Callable[[Any, Any], dict], missing: str = _GENERIC) -> dict:
    """Run ``work(studio, lib)`` in the Studio's single job slot (the protocol of
    ``SessionStudio.start_job``): refused while another job runs, bound to this
    grant's scope, never holding the Studio lock while it works."""
    _limit(access, access.starts, STARTS_PER_MINUTE)
    with studio.mutation():
        studio.job_scope = access.scope
        studio.job = {"status": "running", "kind": kind, "done": 0, "total": total, "error": None,
                      "results": [], "failed": 0, "session": access.session}
        studio.worker = threading.Thread(target=_run_job, args=(studio, work, missing), daemon=True,
                                         name=f"pausio-director-{kind}")
        try:
            studio.worker.start()
        except RuntimeError:
            studio.job_scope = None
            studio.job = {"status": "idle", "kind": None, "total": 0, "done": 0, "error": None}
            raise LibraryError("Avvio analisi non riuscito.") from None
    return {"accepted": True, "kind": kind, "shared_media": False, "poll": "pausio_get_job (analysis_job)"}


def _run_job(studio: Any, work: Callable[[Any, Any], dict], missing: str) -> None:
    try:
        with studio.library() as lib:
            update = work(studio, lib)
        studio.job = {**studio.job, **update, "status": "done"}
    except ImportError:
        studio.job = {**studio.job, "status": "error", "error": missing, "missing_vad": missing != _GENERIC}
    except (LibraryError, ProjectFormatError) as exc:
        studio.job = {**studio.job, "status": "error", "error": str(exc)[:180]}
    except Exception:  # noqa: BLE001 - FFmpeg/OS failures: never leak paths or stack traces
        studio.job = {**studio.job, "status": "error", "error": _GENERIC}


def _benchmark(studio: Any, access: Any, args: dict) -> dict:
    from .word_alignment import speech_protection
    assets = list(args["assets"])
    with studio.library() as lib:
        sources = [_take(studio, lib, access, asset) for asset in assets]
    if not all(s["has_audio"] for s in sources) or sum(s["duration_ms"] for s in sources) > MAX_BENCHMARK_MS:
        raise LibraryError("Confronta take con audio fino a 10 minuti complessivi.")
    session = access.session

    def work(studio: Any, lib: Any) -> dict:
        from .speech_trials import evidence_report
        rows = []
        for asset in assets:
            source = studio._source(lib, session, asset)
            _, transcript = studio._cached_transcript(lib, session, asset)
            protection = speech_protection(source["duration_ms"], transcript)
            report = evidence_report(lib.original(session, asset), source["duration_ms"],
                                     transcript=transcript, protection=protection)
            rows.append(dict(asset_id=asset, alignment=protection.summary, results=report["benchmark"],
                             evidence=report["evidence"]))
            studio.job = {**studio.job, "done": len(rows)}
        return {"benchmark": {"session": session, "takes": rows}}
    return _start_job(studio, access, "vad-benchmark", len(assets), work,
                      missing="Installa Pausio con extra silero.")


def _face(studio: Any, access: Any, args: dict) -> dict:
    import uuid
    node_id, index = args["node_id"], args["clip_index"]
    a, b, zoom = args["start_ms"], args["end_ms"], args["zoom_pct"]
    with studio.library() as lib:
        _, tape, digest = _compose(studio, lib, access, node_id, ("cut", "look"))
        clips = tape.view.clips
        if index >= len(clips):
            raise LibraryError(f"clip_index fuori dal percorso (0–{len(clips) - 1}).")
        clip = clips[index]
        if not (clip["start_ms"] <= a < b <= clip["end_ms"] and 500 <= b - a <= 60_000):
            raise LibraryError("Intervallo reframing non valido: 500 ms–60 s dentro la clip, in ms sorgente.")
    session, sha, clip_id = access.session, clip["source"]["sha256"], clip["clip_id"]

    def work(studio: Any, lib: Any) -> dict:
        from .face_reframe import FaceAnalysisUnavailable, propose_face_anchor
        try:
            result = propose_face_anchor(lib.original(session, sha), start_ms=a, end_ms=b, zoom_pct=zoom,
                                         library_input=True)
        except FaceAnalysisUnavailable:
            raise LibraryError("Reframing non disponibile: installa OpenCV locale opzionale o verifica la "
                               "sorgente.") from None
        proposal = {"node_id": node_id, "digest": digest, "clip_index": index, "clip_id": clip_id,
                    "status": result["status"], "reason": result.get("reason")}
        if result["status"] == "ready":
            effect = {"id": uuid.uuid4().hex, "segment_id": clip_id, "start_ms": a, "end_ms": b,
                      "kind": "punch", "start_scale_pct": zoom, "end_scale_pct": zoom,
                      "anchor_x_pct": result["anchor_x_pct"], "anchor_y_pct": result["anchor_y_pct"]}
            try:
                tape.append("video.transform.add", {"effect": effect})
            except ProjectFormatError:
                proposal.update(status="skip", reason="conflicting_motion")
            else:
                proposal["command"] = {"type": "video.transform.add", "payload": {"effect": effect}}
        return {"done": 1, "face_proposal": proposal}
    return _start_job(studio, access, "face-reframe", 1, work)


def job_view(studio: Any, access: Any) -> dict | None:
    """The Studio job this project grant started, with its bounded results
    (``analysis_job`` of ``pausio_get_job``); ``None`` for any other job."""
    with studio.lock:
        scope = getattr(studio, "job_scope", None)
        job = dict(studio.job) if isinstance(getattr(studio, "job", None), dict) else {}
    if (not getattr(access, "project", False) or scope is None or access.scope is None or scope != access.scope
            or job.get("session") != access.session or job.get("kind") not in JOB_KINDS):
        return None
    kind = job["kind"]
    out = {k: job[k] for k in ("kind", "status", "done", "total", "failed", "reused") if k in job}
    if job.get("status") == "error":
        out["error"] = str(job.get("error") or "")[:MAX_MESSAGE_CHARS]
        if job.get("missing_vad"):
            out["missing_vad"] = True
    if kind in ("proxy", "audio-qc", "transcript"):
        out["results"] = [{k: r[k] for k in ("asset_id", "status", "error") if k in r}
                          for r in job.get("results", [])[:32] if isinstance(r, dict)]
    elif kind == "evidence-pack" and job.get("status") == "done":
        out["next"] = "pausio_list_shared_samples"
    elif kind == "vad-benchmark" and isinstance(job.get("benchmark"), dict):
        takes = [dict(t) for t in job["benchmark"]["takes"]]
        out["benchmark"] = {"takes": takes, "clock": "source"}
        if len(json.dumps(takes, ensure_ascii=False)) > MAX_JOB_BYTES:
            for take in takes:
                take.pop("evidence", None)
            out["benchmark"]["evidence_omitted"] = True
    elif kind == "face-reframe" and isinstance(job.get("face_proposal"), dict) and "node_id" in job["face_proposal"]:
        out["face_proposal"] = dict(job["face_proposal"])
    elif kind == "hyperframes":
        generated = job.get("hyperframes")
        if (isinstance(generated, dict) and "variant" not in generated
                and generated.get("asset", {}).get("sha256") in access.composition):
            out["hyperframes"] = {k: v for k, v in generated.items() if k != "session"}
    return out


_HANDLERS: dict[str, Callable[[Any, Any, dict], Any]] = {
    "pausio_get_take_frame": _take_frame,
    "pausio_get_take_audio": _take_audio,
    "pausio_list_shared_samples": _list_samples,
    "pausio_read_shared_sample": _read_sample,
    "pausio_import_montage_asset": _import_asset,
    "pausio_generate_hyperframes_asset": _hyperframes,
    "pausio_get_sound_library": _sound_library,
    "pausio_sync_sound_library": _sync_sound,
    "pausio_audition_brand_sound": _audition,
    "pausio_plan_sound_direction": _plan_sound,
    "pausio_check_sound_quality": _check_sound,
    "pausio_analyze_montage_pauses": _benchmark,
    "pausio_analyze_montage_face": _face,
}
assert set(_HANDLERS) == OPERATIONS
