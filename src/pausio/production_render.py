"""Composition of a path into a candidate v11 tape, render queue, compare, readiness and media.

Owned by track B (render). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.

Composition (``compose_tape``) starts from an empty in-memory v11 multi-source
tape and applies, through ``SessionStudio.edit_tape`` (the one reducer and
allowlist, ``MONTAGE_EDIT_TYPES``, never ``timeline.approve``/``history.*``):

1. the clips of the deepest clip-bearing node (cut, else story) with
   ``clip.replace`` and ``clip.speed.set`` — the same effective-clip rule as
   the v2 Video materialization (``_materialize_alt``); a cut's clips are an
   ordered subset of its story, so applying the story first would be replaced
   anyway. Clip IDs are deterministic (take, source range, occurrence) so look
   and sound commands may reference segments and two compositions of the same
   path are byte-identical;
2. the cut's ``audio_commands`` (``audio.*``);
3. the look's commands with its built-in style profile prepended and an
   optional ``style.outro.set`` folded into it (``_video_commands``, v2 rule);
4. the sound's commands (``audio.*``).

``composed_digest`` = SHA-256 of canonical JSON ``{v, takes, clips, commands}``
where ``takes`` are the (asset, duration, audio) fingerprints of the takes used,
``clips`` the applied clips and ``commands`` the applied commands. Identical
paths share one digest and therefore one render. Nothing here saves a tape.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import re
from pathlib import Path
import sqlite3
import threading
import time
import uuid
from collections import deque
from typing import Any
from urllib.parse import urlencode

from . import production_tree_store as tree_store
from . import render_queue as rq
from .brand_outro import tail_ms
from .media_library import LibraryError
from .montage_access import MONTAGE_EDIT_TYPES
from .preview_window import RANGE_MAX_MS, range_window
from .production_contract import LIMITS, RENDER_KINDS, STAGES, ProductionError
from .project_commands import MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape, multi_output_clips

COMPOSE_VERSION = 1
# Command families each stage may contribute (API §4); clip.* only via payload clips.
STAGE_COMMAND_PREFIXES = {
    "cut": ("audio.",),
    "look": ("caption.", "graphic.", "scene.", "video.", "image.", "style."),
    "sound": ("audio.",),
}
COMMAND_FIELDS = {"cut": "audio_commands", "look": "commands", "sound": "commands"}
DIRECTOR_PER_MINUTE = {"render": 12, "compare": 12, "readiness": 12, "export": 6}
MAX_CHANGED_RANGES = 64
MAX_MATCHED = 6
_ITEM_ID = re.compile(r"[0-9a-f]{32}")
_RATE: dict[tuple[str, str], deque] = {}
_RATE_LOCK = threading.Lock()


@dataclass(frozen=True)
class Composition:
    tape: Any
    digest: str
    clips: list
    commands: list
    duration_ms: int        # output duration including a brand outro card


# ------------------------------------------------------------------ helpers

def validation(message: str, field: str = "", index: int | None = None) -> ProductionError:
    message = str(message)[:300]
    return ProductionError("validation", message,
                           details=[{"index": index, "field": field[:120], "message": message}])


def check_keys(args: Any, required: tuple, optional: tuple = ()) -> dict:
    if not isinstance(args, dict) or not set(required) <= set(args) or not set(args) <= set(required) | set(optional):
        raise ProductionError("invalid_argument", "Parametri non validi.",
                              details=[{"index": None, "field": ",".join(sorted(set(required) | set(optional))),
                                        "message": "Campi ammessi: " + ", ".join(sorted(set(required) | set(optional)))}])
    return args


def require_session(lib: Any, args: dict, access: Any = None) -> str:
    session = args.get("session")
    if access is not None and getattr(access, "session", session) != session:
        raise ProductionError("forbidden", "Progetto fuori dall'accesso AI Director.")
    try:
        lib._require_session(session)
    except LibraryError:
        raise ProductionError("not_found", "Progetto non trovato.") from None
    return session


def node_id_arg(value: Any, field: str = "node_id") -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 64 or any(ord(c) < 33 for c in value):
        raise ProductionError("invalid_argument", f"{field} non valido.")
    return value


def director_limit(access: Any, session: str, op: str) -> None:
    """Per-project rolling one-minute budget for Director (MCP) calls."""
    if access is None:
        return
    now = time.monotonic()
    with _RATE_LOCK:
        queue = _RATE.setdefault((session, op), deque())
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= DIRECTOR_PER_MINUTE[op]:
            raise ProductionError("rate_limited", "Limite di richieste dell'AI Director raggiunto: riprova tra un minuto.")
        queue.append(now)


def media_url(session: str, kind: str, *, node_id: str | None = None, leaf_node_id: str | None = None,
              item_id: str | None = None) -> str:
    query = {"session": session}
    if leaf_node_id is not None:
        query["leaf_node_id"] = leaf_node_id
    else:
        query["node_id"] = node_id
    query["kind"] = kind
    if item_id is not None:
        query["item_id"] = item_id
    return "/api/v3/media?" + urlencode(query)


# -------------------------------------------------------------- composition

def _path_stages(path_nodes: Any) -> list[dict]:
    if not isinstance(path_nodes, list) or not 1 <= len(path_nodes) <= len(STAGES):
        raise validation("Percorso non valido: da 1 a 4 proposte, a partire da una storia.", "path")
    for index, node in enumerate(path_nodes):
        if not isinstance(node, dict) or node.get("stage") != STAGES[index] or not isinstance(node.get("payload"), dict):
            raise validation("Percorso non valido: storia, taglio, grafica e suono in ordine.", f"path[{index}]")
    return path_nodes


def _clip_rows(stage: str, payload: dict) -> list[dict]:
    clips = payload.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= LIMITS["clips_per_node"]:
        raise validation("Servono da 1 a 96 clip.", f"{stage}.clips")
    rows = []
    for index, clip in enumerate(clips):
        if (not isinstance(clip, dict) or not isinstance(clip.get("asset_id"), str)
                or any(type(clip.get(k)) is not int for k in ("start_ms", "end_ms"))
                or ("speed_pct" in clip and type(clip["speed_pct"]) is not int)
                or ("muted" in clip and type(clip["muted"]) is not bool)):
            raise validation("Clip non valida.", f"{stage}.clips[{index}]", index)
        rows.append(clip)
    return rows


def _clip_id(asset: str, start: int, end: int, occurrence: int) -> str:
    raw = f"pausio-v3-clip\0{asset}\0{start}\0{end}\0{occurrence}".encode()
    return hashlib.sha256(raw).hexdigest()[:32]


def _commands(stage: str, payload: dict) -> list[dict]:
    field = COMMAND_FIELDS[stage]
    value = payload.get(field, [])
    if value is None:
        value = []
    if not isinstance(value, list) or len(value) > LIMITS["commands_per_node"]:
        raise validation("Comandi non validi (massimo 48).", f"{stage}.{field}")
    out = []
    for index, cmd in enumerate(value):
        if (not isinstance(cmd, dict) or set(cmd) != {"type", "payload"} or not isinstance(cmd["type"], str)
                or not isinstance(cmd["payload"], dict)):
            raise validation("Comando non valido: usa {type, payload}.", f"{stage}.{field}[{index}]", index)
        kind = cmd["type"]
        if not kind.startswith(STAGE_COMMAND_PREFIXES[stage]):
            raise validation(f"Comando {kind!r} non ammesso in questo step.", f"{stage}.{field}[{index}]", index)
        out.append({"type": kind, "payload": cmd["payload"]})
    return out


def _look_commands(payload: dict) -> list[dict]:
    from .editorial_workflow_service import _video_commands
    commands = _commands("look", payload)
    profile = payload.get("style_profile")
    if profile is not None and not isinstance(profile, str):
        raise validation("style_profile non valido.", "look.style_profile")
    try:
        # Same rule as the v2 Video materialization: built-in profile first
        # unless a style.profile.apply is present; style.outro.set folds into it.
        return _video_commands({"commands": commands, "style_profile": profile})
    except LibraryError as exc:
        raise validation(str(exc), "look.commands") from None


def compose(studio: Any, lib: Any, session: str, path_nodes: list[dict]) -> Composition:
    """Full composition record (tape, digest, applied clips/commands, duration)."""
    nodes = _path_stages(path_nodes)
    by_stage = {node["stage"]: node["payload"] for node in nodes}
    clip_stage = "cut" if "cut" in by_stage else "story"
    rows = _clip_rows(clip_stage, by_stage[clip_stage])
    if clip_stage == "cut":
        _clip_rows("story", by_stage["story"])
    seen: dict[tuple, int] = {}
    applied_clips = []
    for row in rows:
        key = (row["asset_id"], row["start_ms"], row["end_ms"])
        seen[key] = seen.get(key, 0) + 1
        applied_clips.append({"clip_id": _clip_id(*key, seen[key] - 1), "asset_id": row["asset_id"],
                              "start_ms": row["start_ms"], "end_ms": row["end_ms"],
                              "speed_pct": row.get("speed_pct", 100), "muted": bool(row.get("muted", False))})
    staged: list[tuple[str, dict]] = []
    if "cut" in by_stage:
        staged += [("cut", c) for c in _commands("cut", by_stage["cut"])]
    if "look" in by_stage:
        staged += [("look", c) for c in _look_commands(by_stage["look"])]
    if "sound" in by_stage:
        staged += [("sound", c) for c in _commands("sound", by_stage["sound"])]

    tape = ProjectTape(MULTI_SOURCE_MEDIA)

    def apply(kind: str, payload: dict, field: str, index: int | None) -> None:
        nonlocal tape
        if kind == "timeline.approve" or kind.startswith("history.") or kind not in MONTAGE_EDIT_TYPES:
            raise validation(f"Comando non consentito nel percorso: {kind!r}.", field, index)
        try:
            tape = studio.edit_tape(lib, session, tape, kind, payload)
        except (LibraryError, ProjectFormatError, ValueError, TypeError, KeyError) as exc:
            message = str(exc) if isinstance(exc, (LibraryError, ProjectFormatError)) else "payload non valido"
            raise validation(f"{kind}: {message}", field, index) from None

    apply("clip.replace", {"clips": [{k: c[k] for k in ("asset_id", "start_ms", "end_ms", "clip_id")}
                                     for c in applied_clips]}, f"{clip_stage}.clips", None)
    for index, clip in enumerate(applied_clips):
        if clip["speed_pct"] != 100 or clip["muted"]:
            payload = {"clip_id": clip["clip_id"], "speed_pct": clip["speed_pct"]}
            if clip["muted"]:
                payload["muted"] = True
            apply("clip.speed.set", payload, f"{clip_stage}.clips[{index}]", index)
    counters: dict[str, int] = {}
    applied_commands = []
    for stage, cmd in staged:
        index = counters.get(stage, 0)
        counters[stage] = index + 1
        apply(cmd["type"], cmd["payload"], f"{stage}.{COMMAND_FIELDS[stage]}[{index}]", index)
        applied_commands.append({"type": cmd["type"], "payload": cmd["payload"]})

    takes = sorted({(c["source"]["sha256"], c["source"]["duration_ms"], c["source"]["has_audio"])
                    for c in tape.view.clips})
    canonical = json.dumps({"v": COMPOSE_VERSION, "takes": [list(t) for t in takes],
                            "clips": applied_clips, "commands": applied_commands},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    out = multi_output_clips(tape)
    duration = (out[-1]["output_end_ms"] if out else 0) + tail_ms(tape)
    return Composition(tape, digest, applied_clips, applied_commands, duration)


def compose_tape(studio: Any, lib: Any, session: str, path_nodes: list[dict]) -> tuple[Any, str]:
    """Compose ``path_nodes`` (root→node, ``load_node`` dicts) into an
    in-memory ProjectTape through the v11 reducer. Returns
    ``(tape, composed_digest)``. Never saves or mutates a stored tape."""
    result = compose(studio, lib, session, path_nodes)
    return result.tape, result.digest


def _load_path(lib: Any, session: str, node_id: str) -> list[dict]:
    path = tree_store.load_path(lib.db, session, node_id)
    if not path or path[-1].get("node_id") != node_id:
        raise ProductionError("not_found", "Proposta non trovata.")
    return path


def cache_digest(lib: Any, session: str, node_id: str, comp: Composition) -> None:
    """Remember the digest of an immutable node (best effort, never fails a read)."""
    try:
        rq.ensure_tables(lib.db)
        sql = ("INSERT INTO production_digests_v3(session,node_id,compose_version,digest,duration_ms,updated_at) "
               "VALUES(?,?,?,?,?,?) ON CONFLICT(session,node_id) DO UPDATE SET compose_version=excluded.compose_version,"
               " digest=excluded.digest, duration_ms=excluded.duration_ms, updated_at=excluded.updated_at")
        params = (session, node_id, COMPOSE_VERSION, comp.digest, comp.duration_ms, time.time())
        if lib.db.in_transaction:
            lib.db.execute(sql, params)
        else:
            with lib._write():
                lib.db.execute(sql, params)
    except (LibraryError, ProductionError, OSError, sqlite3.Error):
        pass


def cached_digests(lib: Any, session: str) -> dict[str, tuple[str, int]]:
    rq.ensure_tables(lib.db)
    return {row["node_id"]: (row["digest"], row["duration_ms"]) for row in lib.db.execute(
        "SELECT node_id,digest,duration_ms FROM production_digests_v3 WHERE session=? AND compose_version=?",
        (session, COMPOSE_VERSION))}


def compose_node(studio: Any, lib: Any, session: str, node_id: str) -> tuple[list[dict], Composition]:
    path = _load_path(lib, session, node_id)
    comp = compose(studio, lib, session, path)
    cache_digest(lib, session, node_id, comp)
    return path, comp


# ------------------------------------------------------------------- renders

def _source_total(tape: Any) -> int:
    return sum(c["end_ms"] - c["start_ms"] for c in tape.view.clips)


def excerpt_window(tape: Any, excerpt: Any) -> tuple[int, int]:
    """Validated, quantized excerpt window on the rendered clock (100 ms steps)."""
    if excerpt is None:
        excerpt = {"start_ms": 0, "duration_ms": min(LIMITS["excerpt_max_ms"], RANGE_MAX_MS)}
    if (not isinstance(excerpt, dict) or set(excerpt) != {"start_ms", "duration_ms"}
            or type(excerpt["start_ms"]) is not int or type(excerpt["duration_ms"]) is not int
            or excerpt["start_ms"] < 0
            or not LIMITS["excerpt_min_ms"] <= excerpt["duration_ms"] <= LIMITS["excerpt_max_ms"]):
        raise ProductionError("invalid_argument", "Estratto: start_ms ≥ 0 e duration_ms da 500 a 8000 ms.",
                              details=[{"index": None, "field": "excerpt", "message": "500–8000 ms"}])
    # The shared range planner (preview_window.plan_range) places pieces on
    # source spans and ignores clip speed: an excerpt of a sped-up path would
    # be rejected by verification or misaligned. Fail closed instead.
    if any(c.get("speed_pct", 100) != 100 for c in tape.view.clips):
        raise validation("Estratto non disponibile per percorsi con velocità modificata: usa l'anteprima completa.",
                         "excerpt")
    total = _source_total(tape)
    try:
        return range_window(excerpt["start_ms"], excerpt["duration_ms"], total)
    except ValueError as exc:
        raise validation(str(exc), "excerpt") from None


def preview_file(lib: Any, session: str, digest: str):
    folder = rq.digest_folder(lib, session, digest, create=False)
    return None if folder is None else folder / rq.preview_name(digest)


def excerpt_file(lib: Any, session: str, digest: str, window: tuple[int, int]):
    folder = rq.digest_folder(lib, session, digest, create=False)
    return None if folder is None else folder / rq.excerpt_name(window)


def measured_report(studio: Any, output: Any, tape: Any) -> dict | None:
    """Validated audio report published with exactly this preview/export file."""
    try:
        if not rq.published(output):
            return None
        path = studio._report_path(output)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
            return None
        return studio._valid_report(json.loads(path.read_text(encoding="utf-8")), tape)
    except (OSError, ValueError, TypeError, OverflowError):
        return None


def _preview_task(studio: Any, session: str, digest: str, tape: Any):
    def run(item: dict, still_current) -> dict:
        with studio.library() as lib:
            folder = rq.digest_folder(lib, session, digest, create=True)
            output = folder / rq.preview_name(digest)
            report = studio.render_artifact(lib, session, tape, output, "preview", still_current=still_current)
            counts = None
            try:
                assessed = _assess(studio, lib, session, tape, digest, text=True)
                counts = record_readiness(lib, session, digest, assessed)
            except (LibraryError, ProductionError, OSError, ValueError, KeyError, TypeError):
                counts = None
            keep = {i["digest"] for i in rq.queue_for(studio).items(session)} | {digest}
            rq.prune_folders(lib, session, keep)
        output_report = (report or {}).get("output") or {}
        return {"loudness_lufs": output_report.get("integrated_lufs"), "readiness": counts}
    return run


def _excerpt_task(studio: Any, session: str, digest: str, tape: Any, window: tuple[int, int]):
    def run(item: dict, still_current) -> dict:
        with studio.library() as lib:
            folder = rq.digest_folder(lib, session, digest, create=True)
            result = rq.render_excerpt(studio, lib, session, tape, folder / rq.excerpt_name(window),
                                       window, still_current)
            keep = {i["digest"] for i in rq.queue_for(studio).items(session)} | {digest}
            rq.prune_folders(lib, session, keep)
        return result
    return run


def _ready_row(lib: Any, session: str, kind: str, digest: str, window: tuple[int, int] | None) -> dict | None:
    rows = lib.db.execute(
        "SELECT item_id,node_id,status FROM production_renders_v3 WHERE session=? AND kind=? AND digest=? "
        "AND status='ready' AND (start_ms IS ? AND duration_ms IS ?) ORDER BY created_at DESC LIMIT 1",
        (session, kind, digest, None if window is None else window[0], None if window is None else window[1]))
    row = rows.fetchone()
    return dict(row) if row else None


def render(studio: Any, args: dict, access: Any = None) -> dict:
    """Enqueue excerpts or previews of up to 8 nodes (deduplicated by digest)."""
    check_keys(args, ("session", "node_ids", "kind"), ("excerpt",))
    kind = args["kind"]
    if kind not in RENDER_KINDS:
        raise ProductionError("invalid_argument", "kind deve essere excerpt o preview.")
    if kind == "preview" and "excerpt" in args:
        raise ProductionError("invalid_argument", "excerpt vale solo per kind=excerpt.")
    node_ids = args["node_ids"]
    if (not isinstance(node_ids, list) or not 1 <= len(node_ids) <= LIMITS["render_nodes_per_call"]
            or len(set(map(str, node_ids))) != len(node_ids)):
        raise ProductionError("invalid_argument", "node_ids: da 1 a 8 proposte distinte.")
    for node_id in node_ids:
        node_id_arg(node_id)
    queue = rq.queue_for(studio)
    started_by = "author" if access is None else "director"
    planned = []
    with studio.library() as lib:
        session = require_session(lib, args, access)
        director_limit(access, session, "render")
        rq.ensure_tables(lib.db)
        for index, node_id in enumerate(node_ids):
            try:
                _, comp = compose_node(studio, lib, session, node_id)
            except ProductionError as exc:
                if exc.code == "validation":
                    exc.details = [{**d, "index": index} for d in exc.details] or exc.details
                raise
            window = excerpt_window(comp.tape, args.get("excerpt")) if kind == "excerpt" else None
            target = (preview_file(lib, session, comp.digest) if kind == "preview"
                      else excerpt_file(lib, session, comp.digest, window))
            ready = _ready_row(lib, session, kind, comp.digest, window) if rq.published(target) else None
            planned.append((node_id, comp, window, target, ready))
    items, out = [], []
    for node_id, comp, window, target, ready in planned:
        key = (kind, session, comp.digest) + (tuple(window) if window else ())
        if ready is not None or rq.published(target):
            out.append(("ready", node_id, comp, window, ready))
            continue
        task = (_preview_task(studio, session, comp.digest, comp.tape) if kind == "preview"
                else _excerpt_task(studio, session, comp.digest, comp.tape, window))
        item = {"key": key, "session": session, "node_id": node_id, "kind": kind, "digest": comp.digest,
                "start_ms": window[0] if window else None, "duration_ms": window[1] if window else None,
                "variant": None, "started_by": started_by, "task": task}
        items.append(item)
        out.append(("queued", node_id, comp, window, item))
    submitted = iter(queue.submit(items)) if items else iter(())
    result = []
    for state, node_id, comp, window, ref in out:
        if state == "ready":
            if ref is None:
                # A published file without a record (pruned rows): record it once.
                ref = {"item_id": _record_ready(queue, session, node_id, kind, comp.digest, window, started_by)}
            result.append({"item_id": ref["item_id"], "node_id": node_id, "kind": kind, "status": "ready",
                           "position": 0, "digest": comp.digest})
            continue
        item = next(submitted)
        result.append({"item_id": item["item_id"], "node_id": node_id, "kind": kind, "status": item["status"],
                       "position": queue.position(item), "digest": item["digest"]})
    return {"items": result}


def _record_ready(queue: Any, session: str, node_id: str, kind: str, digest: str,
                  window: tuple[int, int] | None, started_by: str) -> str:
    item = {"item_id": uuid.uuid4().hex, "session": session, "node_id": node_id, "kind": kind,
            "digest": digest, "start_ms": window[0] if window else None,
            "duration_ms": window[1] if window else None, "variant": None, "status": "ready", "error": None,
            "started_by": started_by, "created_at": time.time()}
    queue.persist(item, attempts=1)
    return item["item_id"]


def get_queue(studio: Any, args: dict, access: Any = None) -> dict:
    check_keys(args, ("session",))
    with studio.library() as lib:
        session = require_session(lib, args, access)
    return queue_summary(studio, session)


def queue_summary(studio: Any, session: str) -> dict:
    """Queue shape for TreeProjection.queue (bounded, this session only).

    Export items are serialized in the same queue but omitted here because the
    frozen ``RenderItem.kind`` only allows excerpt/preview; their positions still
    count, and finals report export status in ``FinalVideo.export``.
    """
    queue = rq.queue_if_any(studio)
    if queue is None:
        return {"active": None, "queued": [], "recent": []}
    return queue.summary(session, kinds=RENDER_KINDS)


def cancel_render(studio: Any, args: dict, access: Any = None) -> dict:
    check_keys(args, ("session", "item_id"))
    item_id = args["item_id"]
    if not isinstance(item_id, str) or not _ITEM_ID.fullmatch(item_id):
        raise ProductionError("invalid_argument", "item_id non valido.")
    with studio.library() as lib:
        session = require_session(lib, args, access)
        queue = rq.queue_for(studio)
        cancelled = queue.cancel(session, item_id)
        if not cancelled:
            known = queue.lookup(session, item_id)
            if known is None:
                rq.ensure_tables(lib.db)
                row = lib.db.execute("SELECT status FROM production_renders_v3 WHERE session=? AND item_id=?",
                                     (session, item_id)).fetchone()
                if row is None:
                    raise ProductionError("not_found", "Render non trovato.")
            raise ProductionError("conflict", "Render già concluso: non si può annullare.")
    return queue_summary(studio, session)


def preview_states(studio: Any, lib: Any, session: str, node_ids: list[str]) -> dict:
    """Map node_id -> PreviewState for TreeProjection nodes (cheap, no render).

    Reads the digest cache and the render records (one query each) plus the
    in-memory queue; identical paths share the state of their common digest.
    Never composes or renders.
    """
    states = {node_id: {"status": "none"} for node_id in node_ids}
    try:
        digests = cached_digests(lib, session)
        rows = rq.stored_rows(lib.db, session, kinds=RENDER_KINDS)
    except (sqlite3.Error, LibraryError):
        return states
    queue = rq.queue_if_any(studio)
    memory = queue.items(session) if queue is not None else []
    seen = {item["item_id"] for item in memory}
    records = [item for item in memory if item["kind"] in RENDER_KINDS]
    records += [dict(row, status=rq.settled_status(row)) for row in rows if row["item_id"] not in seen]
    by_digest: dict[str, list[dict]] = {}
    by_node: dict[str, list[dict]] = {}
    for record in records:
        by_digest.setdefault(record["digest"], []).append(record)
        by_node.setdefault(record["node_id"], []).append(record)
    for node_id in node_ids:
        digest = digests.get(node_id, (None, 0))[0]
        candidates = by_digest.get(digest, []) if digest else by_node.get(node_id, [])
        if digest is None and candidates:
            digest = candidates[0]["digest"]
        if not candidates:
            continue
        active = next((r for r in candidates if r["status"] in ("queued", "running")), None)
        if active is not None:
            states[node_id] = {"status": active["status"], "kind": active["kind"], "digest": digest}
            continue
        chosen = None
        for kind in ("preview", "excerpt"):
            for record in candidates:
                if record["kind"] != kind or record["status"] != "ready":
                    continue
                window = (record.get("start_ms"), record.get("duration_ms"))
                target = (preview_file(lib, session, digest) if kind == "preview"
                          else excerpt_file(lib, session, digest, window))
                if rq.published(target):
                    chosen = record
                    break
            if chosen:
                break
        if chosen is not None:
            states[node_id] = {"status": "ready", "kind": chosen["kind"], "digest": digest,
                               "url": media_url(session, chosen["kind"], node_id=node_id,
                                                item_id=chosen["item_id"] if chosen["kind"] == "excerpt" else None)}
            continue
        last = candidates[0]
        if last["status"] in ("failed", "cancelled"):
            states[node_id] = {"status": last["status"], "kind": last["kind"], "digest": digest}
    return states


# ---------------------------------------------------------------- readiness

def _render_state(studio: Any, lib: Any, session: str, digest: str, tape: Any, *, export_output=None) -> dict:
    """``montage_readiness`` render record for a composed tape (never starts a job)."""
    from . import montage_signal_qc as signal_qc
    output = preview_file(lib, session, digest)
    if rq.published(output):
        report = measured_report(studio, output, tape)
        return {"kind": "preview", "status": "current", "revision": tape.revision, "report": report,
                "signal": signal_qc.load(output, "preview")}
    if export_output is not None and rq.published(export_output):
        return {"kind": "export", "status": "current", "revision": tape.revision,
                "report": measured_report(studio, export_output, tape), "signal": None}
    return {"kind": None, "status": "absent", "revision": None, "report": None, "signal": None}


def _assess(studio: Any, lib: Any, session: str, tape: Any, digest: str, *, text: bool,
            export_output=None, job=None) -> dict:
    from . import montage_readiness as readiness
    from . import speech_integrity
    render_state = _render_state(studio, lib, session, digest, tape, export_output=export_output)
    assessed = readiness.assess(tape, sources=readiness.source_status(lib, session, tape), render=render_state,
                                job=job, speech=speech_integrity.collect(lib, session, tape, text=text))
    return assessed


def record_readiness(lib: Any, session: str, digest: str, assessed: dict) -> dict | None:
    """Cache {errors, warnings} of a digest once a measured render exists."""
    if assessed["render"]["status"] != "current":
        return None
    counts = {"errors": int(assessed["summary"]["error"]), "warnings": int(assessed["summary"]["warning"])}
    try:
        rq.ensure_tables(lib.db)
        sql = ("INSERT INTO production_readiness_v3(session,digest,errors,warnings,measured_on,updated_at) "
               "VALUES(?,?,?,?,?,?) ON CONFLICT(session,digest) DO UPDATE SET errors=excluded.errors, "
               "warnings=excluded.warnings, measured_on=excluded.measured_on, updated_at=excluded.updated_at")
        params = (session, digest, counts["errors"], counts["warnings"], assessed["render"]["kind"], time.time())
        prune = ("DELETE FROM production_readiness_v3 WHERE session=? AND digest NOT IN (SELECT digest FROM "
                 "production_readiness_v3 WHERE session=? ORDER BY updated_at DESC LIMIT ?)")
        bound = (session, session, LIMITS["nodes_per_project"])
        if lib.db.in_transaction:
            lib.db.execute(sql, params)
            lib.db.execute(prune, bound)
        else:
            with lib._write():
                lib.db.execute(sql, params)
                lib.db.execute(prune, bound)
    except (LibraryError, OSError, sqlite3.Error):
        pass
    return counts


def readiness_counts(lib: Any, session: str, digests: set[str]) -> dict[str, dict]:
    if not digests:
        return {}
    rq.ensure_tables(lib.db)
    rows = lib.db.execute("SELECT digest,errors,warnings FROM production_readiness_v3 WHERE session=?", (session,))
    return {row["digest"]: {"errors": row["errors"], "warnings": row["warnings"]}
            for row in rows if row["digest"] in digests}


def get_readiness(studio: Any, args: dict, access: Any = None) -> dict:
    """montage_readiness of a composed path, with the measured render when available."""
    check_keys(args, ("session", "node_id"))
    node_id = node_id_arg(args["node_id"])
    text = True if access is None else bool(getattr(access, "text", True))
    with studio.library() as lib:
        session = require_session(lib, args, access)
        director_limit(access, session, "readiness")
        path, comp = compose_node(studio, lib, session, node_id)
        tape, export_output, final = comp.tape, None, None
        if path[-1]["stage"] == "sound":
            from . import production_finals
            final = production_finals.approved_assembly(studio, lib, session, node_id, comp.digest)
            if final is not None:
                tape, export_output = final
        queue = rq.queue_if_any(studio)
        job = None
        if queue is not None:
            active = next((i for i in queue.items(session) if i["digest"] == comp.digest
                           and i["status"] in ("queued", "running")), None)
            if active is not None:
                job = {"kind": active["kind"], "status": active["status"]}
        assessed = _assess(studio, lib, session, tape, comp.digest, text=text, export_output=export_output, job=job)
        record_readiness(lib, session, comp.digest, assessed)
    return {**assessed, "node_id": node_id, "stage": path[-1]["stage"], "composed_digest": comp.digest,
            "duration_ms": comp.duration_ms}


# ------------------------------------------------------------------ compare

def _merge(ranges: list[tuple[int, int]], total: int) -> list[dict]:
    rows = sorted((max(0, a), min(total, b)) for a, b in ranges if min(total, b) > max(0, a))
    merged: list[list[int]] = []
    for a, b in rows:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [{"output_start_ms": a, "output_end_ms": b} for a, b in merged[:MAX_CHANGED_RANGES]]


def _changed_ranges(ta: Any, tb: Any, total_b: int) -> list[dict]:
    from . import montage_batch
    changes = montage_batch.changed_ranges(ta, tb)
    if changes["settings"]:
        return _merge([(0, total_b)], total_b)
    ranges = []
    if changes["timeline"] is not None:
        after = changes["timeline"]["after"]
        ranges.append((after["start_ms"], max(after["end_ms"], after["start_ms"] + 1)))
    for layer in changes["layers"]:
        if layer.get("timebase") == "output":
            ranges.append((layer["start_ms"], layer["end_ms"]))
        else:
            ranges.append((0, total_b))   # source-anchored rows: projected by the renderer
    if changes.get("layers_truncated"):
        ranges.append((0, total_b))
    if tail_ms(ta) != tail_ms(tb):
        ranges.append((max(0, total_b - tail_ms(tb)), total_b))
    return _merge(ranges, total_b)


def _side(studio: Any, lib: Any, session: str, comp: Composition, evidence: dict, text: bool) -> dict:
    from . import montage_batch
    from . import montage_readiness as readiness
    from . import speech_integrity
    tape = comp.tape
    clips = multi_output_clips(tape)
    speech = speech_integrity.analyze(tape, evidence=evidence, text=text)
    render_state = _render_state(studio, lib, session, comp.digest, tape)
    assessed = readiness.assess(tape, sources=readiness.source_status(lib, session, tape), render=render_state,
                                speech=speech)
    output = (render_state["report"] or {}).get("output") or {}
    loudness = output.get("integrated_lufs") if render_state["status"] == "current" else None
    return {"duration_ms": comp.duration_ms, "clips": len(clips), "joins": max(0, len(clips) - 1),
            "risky_joins": int(speech["counts"].get("tight", 0) + speech["counts"].get("clipped", 0)),
            "captions": int(montage_batch.caption_collisions(tape)["cue_count"]),
            "issues": int(assessed["summary"]["error"] + assessed["summary"]["warning"]),
            "loudness_lufs": loudness if isinstance(loudness, (int, float)) and math.isfinite(loudness) else None}


def compare(studio: Any, args: dict, access: Any = None) -> dict:
    """Measured comparison of two composed paths of the same stage (any branches)."""
    from . import montage_compare
    from . import speech_integrity
    check_keys(args, ("session", "a", "b"), ("record",))
    a, b = node_id_arg(args["a"], "a"), node_id_arg(args["b"], "b")
    record = args.get("record", False)
    if type(record) is not bool:
        raise ProductionError("invalid_argument", "record deve essere booleano.")
    text = True if access is None else bool(getattr(access, "text", True))
    with studio.library() as lib:
        session = require_session(lib, args, access)
        director_limit(access, session, "compare")
        path_a, comp_a = compose_node(studio, lib, session, a)
        path_b, comp_b = compose_node(studio, lib, session, b)
        if path_a[-1]["stage"] != path_b[-1]["stage"]:
            raise ProductionError("invalid_argument", "Confronta due proposte dello stesso step.")
        shas = {c["source"]["sha256"] for comp in (comp_a, comp_b) for c in comp.tape.view.clips}
        evidence = speech_integrity.load_evidence(lib, session, shas, text=text)
        side_a = _side(studio, lib, session, comp_a, evidence, text)
        side_b = _side(studio, lib, session, comp_b, evidence, text)
        clips_a, clips_b = multi_output_clips(comp_a.tape), multi_output_clips(comp_b.tape)
        matched = montage_compare._matched_frames(clips_a, clips_b, fetchable={})["matches"][:MAX_MATCHED]
        result = {
            "a": a, "b": b, "sides": [side_a, side_b],
            "deltas": {"duration_ms": side_b["duration_ms"] - side_a["duration_ms"],
                       "joins": side_b["joins"] - side_a["joins"],
                       "issues": side_b["issues"] - side_a["issues"],
                       "changed_ranges": _changed_ranges(comp_a.tape, comp_b.tape, side_b["duration_ms"])},
            "matched_instants": [{"a_output_ms": m["baseline_output_ms"], "b_output_ms": m["candidate_output_ms"],
                                  "asset_id": m["asset_id"], "source_ms": m["source_ms"]} for m in matched],
        }
        if record:
            _record_comparison(lib, session, result, comp_a.digest, comp_b.digest,
                               "studio" if access is None else "mcp")
    return result


def _record_comparison(lib: Any, session: str, result: dict, da: str, db_: str, actor: str) -> None:
    raw = rq.dumps({"sides": result["sides"], "deltas": {k: v for k, v in result["deltas"].items()
                                                          if k != "changed_ranges"}})
    try:
        rq.ensure_tables(lib.db)
        with lib._write():
            lib.db.execute("INSERT INTO production_comparisons_v3 VALUES(?,?,?,?,?,?,?,?,?)",
                           (session, uuid.uuid4().hex, result["a"], result["b"], da, db_, actor,
                            raw, time.time()))
            lib.db.execute("DELETE FROM production_comparisons_v3 WHERE session=? AND comparison_id NOT IN "
                           "(SELECT comparison_id FROM production_comparisons_v3 WHERE session=? "
                           "ORDER BY created_at DESC LIMIT 200)", (session, session))
    except LibraryError:
        raise ProductionError("busy", "Libreria occupata: confronto non registrato, riprova.") from None


# -------------------------------------------------------------------- media

MEDIA_MIME = "video/mp4"


def _inside(lib: Any, path: Any) -> bool:
    """True when ``path`` is a regular file under the private library, no symlinks on the way."""
    try:
        root = lib.root.resolve()
        current = path
        while True:
            if current.is_symlink():
                return False
            if current == lib.root:
                break
            if current.parent == current:
                return False
            current = current.parent
        return path.resolve().is_relative_to(root) and path.is_file()
    except OSError:
        return False


def media_target(studio: Any, args: dict, access: Any = None) -> tuple:
    """Return ``(path, mime, download_name_or_None)`` for ``GET /api/v3/media``.

    Only content-addressed files inside the private library are ever returned:
    a node preview/excerpt (``node_id``) or the export of an approved, unchanged
    final video (``leaf_node_id``, ``kind=export``). No path comes from the client.
    """
    if not isinstance(args, dict) or "session" not in args or "kind" not in args:
        raise ProductionError("invalid_argument", "Parametri media non validi.")
    keys = set(args)
    if not keys <= {"session", "kind", "node_id", "leaf_node_id", "item_id", "excerpt"} or ("node_id" in keys) == ("leaf_node_id" in keys):
        raise ProductionError("invalid_argument", "Indica node_id oppure leaf_node_id.")
    kind = args["kind"]
    if kind not in ("excerpt", "preview", "export"):
        raise ProductionError("invalid_argument", "kind non valido.")
    if "item_id" in args and (kind != "excerpt" or not isinstance(args["item_id"], str)
                              or not _ITEM_ID.fullmatch(args["item_id"])):
        raise ProductionError("invalid_argument", "item_id non valido.")
    window = args.get("excerpt")
    if window is not None:
        if (kind != "excerpt" or not isinstance(window, dict) or set(window) != {"start_ms", "duration_ms"}
                or any(type(window[k]) is not int or window[k] < 0 for k in window)):
            raise ProductionError("invalid_argument", "excerpt non valido: {start_ms, duration_ms} in ms interi.")
    node_id = node_id_arg(args.get("node_id", args.get("leaf_node_id")))
    missing = ProductionError("not_found", "Media non disponibile: rigenera l'anteprima.")
    with studio.library() as lib:
        session = require_session(lib, args, access)
        if kind == "export":
            from . import production_finals
            target = production_finals.export_target(studio, lib, session, node_id)
            if target is None or not _inside(lib, target):
                raise missing
            return target, MEDIA_MIME, "pausio-final.mp4"
        digest = cached_digests(lib, session).get(node_id, (None, 0))[0]
        if digest is None:
            _, comp = compose_node(studio, lib, session, node_id)
            digest = comp.digest
        if kind == "preview":
            target = preview_file(lib, session, digest)
        else:
            rq.ensure_tables(lib.db)
            sql = ("SELECT start_ms,duration_ms FROM production_renders_v3 WHERE session=? AND kind='excerpt' "
                   "AND digest=? AND status='ready'")
            params: tuple = (session, digest)
            if "item_id" in args:
                sql += " AND item_id=?"
                params += (args["item_id"],)
            if window is not None:
                # Renders round windows to 100 ms: accept the render whose start is
                # within 100 ms of the request and that covers the requested span.
                sql += " AND ABS(start_ms-?)<=100 AND start_ms+duration_ms>=?"
                params += (window["start_ms"], window["start_ms"] + window["duration_ms"] - 100)
            row = lib.db.execute(sql + " ORDER BY created_at DESC LIMIT 1", params).fetchone()
            target = None if row is None else excerpt_file(lib, session, digest, (row["start_ms"], row["duration_ms"]))
        if target is None or not rq.published(target) or not _inside(lib, target):
            raise missing
        return target, MEDIA_MIME, None
