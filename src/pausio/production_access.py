"""MCP adapter for the v3 proposal tree under the project-scoped Director grant.

Called by ``SessionAccess.handle`` (Studio lock held) for the v3 tool names
declared in ``mcp_tool_catalog.PRODUCTION_TOOLS``. Contract:
docs/PRODUCTION_TREE_API.md §1 and §5.

For every call this module, in order:
1. requires an active **project** full-Director grant and the exact ``scope``
   (never a legacy variant-bound or restricted grant);
2. validates the arguments against the declared tool schema (the bridge does
   the same; Studio never trusts it) and that every ``asset_id`` is a take the
   grant covers;
3. records Director activity (``access.last_seen_at``) and applies per-minute
   rate limits by class (reads, writes, dry runs, analysis, renders, exports,
   frames, audio) plus the grant's rolling hourly observation caps;
4. swaps ``scope`` for ``session = access.session`` and calls the shared
   ``production_tree_service`` with ``access`` (the service assigns
   actor/origin and refuses human-only functions and writes on approved finals);
5. applies the MCP allowlisted projection (take labels, i.e. the author's
   original file names, become neutral ordinals as in the legacy take tools;
   the overview lists the session composition catalog without labels;
   ``pausio_get_job`` adds ``analysis_job``, the preparation/sampling/analysis
   job this grant started through the legacy tools that stay, see
   ``director_project_tools``).

``ProductionError`` and any other failure become a bounded ``{"tool_error":
{"error", "code", "details"?, "latest"?}}`` envelope (no paths, no stack
traces) that ``local_mcp`` turns into an MCP ``isError`` result. Human-only
functions (approve_finals, undo, create/cancel_request, create_project) have
no operation here at all.
"""
from __future__ import annotations

import base64
import json
import secrets
from pathlib import Path
from typing import Any

from . import production_tree_service as service
from .mcp_tool_catalog import PRODUCTION_SERVICE, PRODUCTION_TOOL_NAMES, check_production_arguments
from .media_library import LibraryError
from .production_contract import ERROR_CODES, ProductionError

OPERATIONS = PRODUCTION_TOOL_NAMES

# Tool -> service function for the plain pass-through tools.
SERVICE_CALLS = {
    "pausio_get_overview": "get_tree",
    "pausio_save_brief": "save_brief",
    "pausio_propose": "propose",
    "pausio_derive_proposal": "derive",
    "pausio_set_proposal_status": "set_status",
    "pausio_get_proposal": "get_node",
    "pausio_compare_proposals": "compare",
    "pausio_render_proposals": "render",
    "pausio_get_job": "get_queue",
    "pausio_get_evidence": "get_evidence",
    "pausio_get_readiness": "get_readiness",
    "pausio_export_final_videos": "export_finals",
}

# Per-minute limits per grant, by class. Every v3 call also counts against the
# grant's shared 60/min read limiter; frames/audio reuse the montage 12/4 per
# minute limiters (shared with the legacy observation tools) and the rolling
# hourly Director caps (120 frames, 40 audio).
PER_MINUTE = {"write": 12, "validate": 20, "analysis": 12, "render": 4, "export": 4}
READS_PER_MINUTE = 60
_CLASS = {
    "pausio_save_brief": "write", "pausio_propose": "write", "pausio_derive_proposal": "write",
    "pausio_set_proposal_status": "write",
    "pausio_compare_proposals": "analysis", "pausio_get_evidence": "analysis", "pausio_get_readiness": "analysis",
    "pausio_render_proposals": "render", "pausio_export_final_videos": "export",
}

MAX_MESSAGE_CHARS = 300
MAX_DETAILS = 32
MAX_LATEST_BYTES = 4096
MAX_CATALOG_ROWS = 200
MAX_BRAND_PROFILES = 64
MAX_BRAND_BYTES = 256 * 1024
_INTERNAL = "Errore interno. Controlla il terminale di Pausio."
_NO_MEDIA = "Media non disponibile: rigenera l'anteprima con pausio_render_proposals."

assert set(SERVICE_CALLS.values()).isdisjoint(service.HUMAN_ONLY)
assert set(SERVICE_CALLS) | {"pausio_get_proposal_frame", "pausio_get_proposal_audio",
                             "pausio_get_brand_kit"} == set(OPERATIONS) == set(PRODUCTION_SERVICE)


def handle(studio: Any, access: Any, operation: str, args: Any) -> dict:
    """Dispatch one v3 MCP operation; never raises for expected failures."""
    try:
        if operation not in OPERATIONS:
            raise ProductionError("invalid_argument", "Tool v3 sconosciuto.")
        _authorize(access, args)
        access.touch()
        try:
            check_production_arguments(operation, args)
        except ValueError as exc:
            raise ProductionError("invalid_argument", str(exc)[:MAX_MESSAGE_CHARS]) from None
        _check_takes(access, args)
        _limit(access, access.reads, READS_PER_MINUTE)
        kind = _CLASS.get(operation)
        if kind == "write" and args.get("dry_run") is True:
            kind = "validate"
        if kind is not None:
            _limit(access, access.v3_calls[kind], PER_MINUTE[kind])
        call = {key: value for key, value in args.items() if key != "scope"}
        call["session"] = access.session
        if operation == "pausio_get_proposal_frame":
            result = _frame(studio, access, call)
        elif operation == "pausio_get_proposal_audio":
            result = _audio(studio, access, call)
        elif operation == "pausio_get_brand_kit":
            result = _brand_kit(studio)
        else:
            result = getattr(service, SERVICE_CALLS[operation])(studio, call, access=access)
        if not isinstance(result, dict):
            raise ProductionError("internal", _INTERNAL)
        if operation == "pausio_get_overview":
            result = _project_overview(result, studio, access)
        if operation == "pausio_get_job":
            # The preparation/sampling/analysis job this grant started through
            # the legacy tools that stay (VAD benchmark, face, HyperFrames, …).
            from .director_project_tools import job_view
            analysis = job_view(studio, access)
            if analysis is not None:
                result = {**result, "analysis_job": analysis}
        if operation in ("pausio_get_proposal_frame", "pausio_get_proposal_audio") and (
                not access.summary().get("active") or not access.project):
            # Never hand out media bytes once the grant is gone (legacy rule).
            raise ProductionError("forbidden", "Accesso AI Director revocato durante la richiesta.")
        return result
    except ProductionError as exc:
        return tool_error(exc)
    except LibraryError as exc:
        # Library services raise actionable, path-free Italian messages.
        return tool_error(ProductionError("validation", str(exc)[:MAX_MESSAGE_CHARS]))
    except Exception:  # noqa: BLE001 - bounded error, never a stack trace or path
        return tool_error(ProductionError("internal", _INTERNAL))


def tool_error(exc: ProductionError) -> dict:
    """Bounded, JSON-safe error envelope for the MCP bridge."""
    code = exc.code if exc.code in ERROR_CODES else "internal"
    out: dict[str, Any] = {"error": str(exc.message)[:MAX_MESSAGE_CHARS], "code": code}
    details = []
    for item in exc.details[:MAX_DETAILS]:
        if isinstance(item, dict):
            index = item.get("index")
            details.append({"index": index if type(index) is int else None,
                            "field": str(item.get("field", ""))[:120],
                            "message": str(item.get("message", ""))[:MAX_MESSAGE_CHARS]})
    if details:
        out["details"] = details
    if exc.latest is not None:
        try:
            latest = json.dumps(exc.latest, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            latest = None
        if latest is not None and len(latest.encode()) <= MAX_LATEST_BYTES:
            out["latest"] = json.loads(latest)
    return {"tool_error": out}


def _project_overview(tree: dict, studio: Any = None, access: Any = None) -> dict:
    """Allowlisted MCP projection of ``TreeProjection``: take labels are the
    author's original file names, which the MCP boundary never returns (same
    rule as pausio_list_takes / pausio_get_take_evidence). Takes keep their
    order and asset_id; the label becomes a neutral ordinal. A full projection
    also lists the session composition catalog (sha256, generated filename,
    role, size; never the label) that the grant covers, so look and sound
    proposals can reference existing assets (plan §5.2 "catalogo asset")."""
    takes = tree.get("takes")
    if not isinstance(takes, list):
        return tree
    neutral = [{**take, "label": f"Take {index}"} if isinstance(take, dict) and "label" in take else take
               for index, take in enumerate(takes, start=1)]
    out = {**tree, "takes": neutral}
    if studio is not None and access is not None and "composition_assets" not in tree:
        from .director_project_tools import catalog_view
        with studio.library() as lib:
            access.refresh_composition(lib)
            rows = catalog_view(studio, lib, access.session, MAX_CATALOG_ROWS + 1)
        out["composition_assets"] = [row for row in rows if row["sha256"] in access.composition][:MAX_CATALOG_ROWS]
        out["composition_truncated"] = len(rows) > MAX_CATALOG_ROWS
    return out


def _authorize(access: Any, args: Any) -> None:
    active = access.summary().get("active")
    if not active or not getattr(access, "project", False) or not access.full_director:
        raise ProductionError("forbidden", "Avvia l'AI Director sul progetto in Studio: questo tool richiede "
                                           "l'accesso di progetto (project=true in pausio_list_sessions).")
    scope = args.get("scope") if isinstance(args, dict) else None
    if not isinstance(scope, str) or not secrets.compare_digest(scope.encode(), access.scope.encode()):
        raise ProductionError("forbidden", "Scope non valido o scaduto: rileggi pausio_list_sessions.")


def _limit(access: Any, queue: Any, count: int) -> None:
    try:
        access.limit(queue, count)
    except LibraryError:
        raise ProductionError("rate_limited", "Limite di richieste raggiunto. Riprova tra un minuto.") from None


def _check_takes(access: Any, value: Any) -> None:
    """Every asset_id an agent sends (clips, coverage, edits and command
    payloads such as clip.add) must be a take the project grant covers."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "asset_id" and isinstance(item, str) and item not in access.assets:
                raise ProductionError("forbidden", "Take non coperto dall'accesso: rinnova l'AI Director in Studio.")
            _check_takes(access, item)
    elif isinstance(value, list):
        for item in value:
            _check_takes(access, item)


def _rendered_media(studio: Any, access: Any, call: dict) -> tuple[Path, int, int, str]:
    """Rendered preview/excerpt of a node: (path, offset_ms, end_ms, render)."""
    from .media import MediaError, probe
    excerpt = call.get("excerpt")
    target = {"session": access.session, "node_id": call["node_id"],
              "kind": "excerpt" if excerpt else "preview", **({"excerpt": excerpt} if excerpt else {})}
    found = service.media_target(studio, target, access=access)
    if not isinstance(found, tuple) or len(found) != 3 or found[2] is not None:
        raise ProductionError("not_found", _NO_MEDIA)
    path = Path(found[0])
    if excerpt:
        # Renders round windows to 100 ms; the published name carries the
        # effective window, so OUTPUT times map exactly onto the file.
        import re
        effective = re.fullmatch(r"excerpt-(\d+)-(\d+)\.mp4", path.name)
        if effective:
            excerpt = {"start_ms": int(effective.group(1)), "duration_ms": int(effective.group(2))}
    if path.is_symlink() or not path.is_file():
        raise ProductionError("not_found", _NO_MEDIA)
    try:
        duration = probe(path).duration_ms
    except (MediaError, OSError, ValueError):
        raise ProductionError("not_found", _NO_MEDIA) from None
    offset = excerpt["start_ms"] if excerpt else 0
    if excerpt and abs(duration - excerpt["duration_ms"]) > 250:
        # The excerpt's effective window is not in the frozen contract yet: fail
        # closed rather than map OUTPUT times onto a shifted or clamped render.
        raise ProductionError("conflict", "L'estratto renderizzato ha una durata diversa dalla finestra indicata: "
                                          "usa la stessa finestra di pausio_render_proposals o l'anteprima completa.")
    return path, offset, offset + duration, "excerpt" if excerpt else "preview"


def _observation_budget(access: Any, queue: Any, per_minute: int, modality: str, count: int = 1) -> None:
    if not access.director or not access.director.get(modality):
        raise ProductionError("forbidden", "Osservazione non autorizzata da questo accesso.")
    if count > per_minute:
        raise ProductionError("rate_limited", "Troppi fotogrammi in una richiesta.")
    _limit(access, queue, per_minute + 1 - count)  # needs `count` free slots of the per-minute quota
    for _ in range(count - 1):
        queue.append(queue[-1])
    if not access.director_capacity(modality, count):
        raise ProductionError("rate_limited", "Limite orario campioni AI Director raggiunto. Riprova più tardi.")
    access.director_record(modality, count)


def _frame(studio: Any, access: Any, call: dict) -> dict:
    from .media_observation import ObservationError, frame_jpeg
    sheet = call.get("contact_sheet") is True
    if sheet == ("at_ms" in call) or (sheet and "excerpt" in call):
        raise ProductionError("invalid_argument", "Invia at_ms (con excerpt opzionale) oppure contact_sheet=true.")
    path, offset, end, render = _rendered_media(studio, access, call)
    base = {"node_id": call["node_id"], "timebase": "edited_output", "render": render,
            **({"excerpt": call["excerpt"]} if "excerpt" in call else {})}
    if sheet:
        from . import montage_contact
        from . import production_render, production_tree_store
        with studio.library() as lib:
            nodes = production_tree_store.load_path(lib.db, access.session, call["node_id"])
            tape, digest = production_render.compose_tape(studio, lib, access.session, nodes)
        plan = montage_contact.plan(tape, ())
        if any(row["at_ms"] >= end for row in plan["instants"]):
            raise ProductionError("conflict", "L'anteprima non corrisponde al percorso: rigenerala.")
        _observation_budget(access, access.montage.frame_reads, 12, "frames", len(plan["instants"]))
        try:
            frames = montage_contact.extract(path, plan["instants"])
        except ObservationError as exc:
            raise ProductionError("not_found", str(exc)[:MAX_MESSAGE_CHARS]) from None
        return {**base, "digest": digest, "duration_ms": plan["duration_ms"], "omitted": plan["omitted"],
                "frames": frames, "text_included": False}
    at_ms = call["at_ms"]
    if not offset <= at_ms < end:
        raise ProductionError("validation", "at_ms fuori dal video renderizzato (tempo d'uscita del percorso).")
    _observation_budget(access, access.montage.frame_reads, 12, "frames")
    try:
        raw = frame_jpeg(path, at_ms - offset, library_input=True)
    except ObservationError as exc:
        raise ProductionError("not_found", str(exc)[:MAX_MESSAGE_CHARS]) from None
    return {**base, "frames": [{"at_ms": at_ms, "mimeType": "image/jpeg",
                                "data_base64": base64.b64encode(raw).decode("ascii")}]}


def _audio(studio: Any, access: Any, call: dict) -> dict:
    from .audio_observation import audio_wav
    from .media_observation import ObservationError
    from .mcp_audio_observation import AudioContextError, _levels
    path, offset, end, render = _rendered_media(studio, access, call)
    start, length = call["start_ms"], call["duration_ms"]
    if not (offset <= start and start + length <= end):
        raise ProductionError("validation", "Estratto fuori dal video renderizzato (tempo d'uscita del percorso).")
    _observation_budget(access, access.montage.audio_reads, 4, "audio")
    try:
        raw = audio_wav(path, start - offset, length, library_input=True)
        levels = _levels(raw)
    except (ObservationError, AudioContextError) as exc:
        raise ProductionError("not_found", str(exc)[:MAX_MESSAGE_CHARS]) from None
    return {"node_id": call["node_id"], "timebase": "edited_output", "render": render,
            **({"excerpt": call["excerpt"]} if "excerpt" in call else {}),
            "start_ms": start, "requested_duration_ms": length, "levels": levels,
            "mimeType": "audio/wav", "data_base64": base64.b64encode(raw).decode("ascii")}


def _brand_kit(studio: Any) -> dict:
    """Read-only projection of built-in and custom brand profiles."""
    from . import editorial_workflow_service
    data = editorial_workflow_service.list_brand_profiles(studio, {})
    keep = ("profile_id", "version", "label", "intent", "custom", "base_profile_id", "tokens", "graphic_defaults")
    profiles, size, truncated = [], 0, False
    for row in data.get("profiles", [])[:MAX_BRAND_PROFILES + 1]:
        item = {key: row[key] for key in keep if key in row}
        size += len(json.dumps(item, ensure_ascii=False).encode())
        if len(profiles) >= MAX_BRAND_PROFILES or size > MAX_BRAND_BYTES:
            truncated = True
            break
        profiles.append(item)
    options = {key: data[key] for key in ("fonts", "behaviors", "weights", "treatments", "anchors", "easings")
               if key in data}
    return {"profiles": profiles, "truncated": truncated, **options,
            "usage": "Use profile_id as style_profile in look proposals or a brand derivation. "
                     "Brands are created and edited only by the author in Studio."}
