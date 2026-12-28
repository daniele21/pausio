"""v3 tree operations: projects, tree projection, nodes, brief, propose, derive, status, undo, requests.

Owned by track A (data). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.

Every function has the service shape ``fn(studio, args, access=None) -> dict``
and raises ``ProductionError``. ``access is None`` is the local Studio author;
otherwise ``access`` is the project-scoped Director grant (MCP). The server
assigns ``actor`` (``studio``/``mcp``) and ``origin`` (``author``/``director``);
client claims are rejected as unknown fields. Writes run in one SQLite
transaction under the Studio lock and bump ``tree_version`` exactly once.

Behaviour notes (documented choices):

* ``undo.expected_event_seq`` is the ``tree_version`` returned by the author
  action being undone (each write stores its events with ``seq`` equal to the
  ``tree_version`` it produced). Undo is multi-level: it always targets the
  newest author batch (``set_status``, ``derive`` or ``propose`` from Studio)
  not yet undone. ``TreeProjection.undo`` names that target
  (``{event_seq, label}``) so «Annulla» never compensates by hand.
* Auto-request: when the author keeps a node on an open path whose child stage
  has no proposals and no open request, an open ``proposals`` request for that
  child stage is recorded in the same write (undo cancels it if still open),
  unless the project setting ``auto_requests`` is off.
  Such an auto-request closes by itself (``answered``, nodes linked through
  ``answers_request_id``) when proposals for exactly that stage and parent
  arrive without an explicit ``answers_request_id`` (also an author proposal
  such as «Esporta senza suoni aggiunti»; undoing it reopens the request);
  requests written by the author are only answered explicitly.
* ``get_tree(since_version=n)`` returns ``{schema_version, session,
  tree_version, unchanged: true}`` plus the volatile fields (``takes``,
  ``queue``, ``director``, ``finals``, ``preparation``) when nothing in the
  tree changed: take preparation, queue, exports and Director activity do not
  bump ``tree_version``.
* ``prepare_takes`` runs the missing proxy → transcript → audio-qc batches
  one after the other (``production_prepare``).
"""
from __future__ import annotations

import calendar
import functools
import re
import threading
import time
import unicodedata
import uuid
from collections import deque
from contextlib import contextmanager
from typing import Any, Iterator

from . import editorial_workflow as wf
from . import library_jobs
from . import production_prepare as prep
from . import production_tree as tree
from . import production_tree_store as store
from . import proposal_metrics as pm
from . import proposal_payloads as pp
from .media_library import LibraryError
from .production_contract import (CHILD_STAGE, DEFAULT_SETTINGS, LIMITS, NODE_SECTIONS, NODE_STATUSES,
                                  PREPARE_KINDS, ProductionError, REQUEST_KINDS, REQUEST_STATUSES,
                                  SCHEMA_VERSION, STAGES)

_SESSION_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# Same pattern as the v3 MCP tool schemas, so Studio and the Director accept the same IDs.
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
DEFAULT_SECTIONS = ("metrics", "preview")
TEXT_SECTIONS = frozenset({"text", "words"})
# Light guard only: production_access applies 12 writes / 20 dry runs per minute per grant.
GUARD_PER_MINUTE = {"write": 24, "validate": 40}
_GUARD: dict[tuple, deque] = {}
_GUARD_LOCK = threading.Lock()
_TABLES = ("production_v3", "proposal_nodes_v3", "proposal_events_v3", "director_requests_v3",
           "proposal_nodes_v3_immutable", "proposal_events_v3_append_only", "production_settings_v3")


# =================================================================== plumbing

def _guard(fn):
    """Map library/validator failures to structured, path-free ``ProductionError``s."""
    @functools.wraps(fn)
    def wrapper(studio: Any, args: dict, access: Any = None) -> dict:
        try:
            return fn(studio, args, access)
        except ProductionError:
            raise
        except wf.WorkflowValidationError as exc:
            raise ProductionError("validation", str(exc)[:300]) from exc
        except LibraryError as exc:
            message = str(exc)
            code = "busy" if ("busy" in message or "in corso" in message) else "validation"
            raise ProductionError(code, message[:300]) from exc
    return wrapper


def _args(args: Any, required: set[str], optional: set[str] = frozenset()) -> dict:
    if not isinstance(args, dict):
        raise ProductionError("invalid_argument", "È richiesto un oggetto JSON.")
    unknown = set(args) - required - set(optional)
    if unknown:
        raise ProductionError("invalid_argument", "Parametri non riconosciuti: " +
                              ", ".join(sorted(str(k)[:40] for k in unknown)[:8]) + ".")
    missing = required - set(args)
    if missing:
        raise ProductionError("invalid_argument", "Parametri mancanti: " + ", ".join(sorted(missing)) + ".")
    return args


def _session(args: dict, access: Any) -> str:
    session = args.get("session")
    if not isinstance(session, str) or not _SESSION_ID.fullmatch(session):
        raise ProductionError("invalid_argument", "Progetto non valido.")
    if access is not None and session != getattr(access, "session", None):
        raise ProductionError("forbidden", "Il grant del Director riguarda un altro progetto.")
    return session


def _int(value: Any, name: str, *, minimum: int = 0, maximum: int = 10**12) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ProductionError("invalid_argument", f"{name} deve essere un intero tra {minimum} e {maximum}.")
    return value


def _bool(value: Any, name: str) -> bool:
    if type(value) is not bool:
        raise ProductionError("invalid_argument", f"{name} deve essere vero o falso.")
    return value


def _human_only(access: Any) -> None:
    if access is not None:
        raise ProductionError("forbidden", "Questa azione è riservata all'autore in Studio.")


def _actor(access: Any) -> tuple[str, str]:
    """(actor, origin) assigned by the server, never by the client."""
    return ("mcp", "director") if access is not None else ("studio", "author")


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _rate(access: Any, kind: str, session: str) -> None:
    """Light defence-in-depth budget for Director writes and dry runs.

    ``production_access`` already applies the per-grant budgets (12 writes,
    20 dry runs per minute) before calling the service; this guard only stops
    a caller that bypasses the adapter, at twice those rates, per grant scope.
    """
    if access is None:
        return
    key = (session, str(getattr(access, "scope", "")), kind)
    now = time.monotonic()
    with _GUARD_LOCK:
        queue = _GUARD.setdefault(key, deque())
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= GUARD_PER_MINUTE[kind]:
            raise ProductionError("rate_limited", "Limite di richieste dell'AI Director raggiunto: riprova tra un minuto.")
        queue.append(now)
        if len(_GUARD) > 1024:
            for stale in [k for k, q in _GUARD.items() if not q or q[-1] <= now - 60]:
                del _GUARD[stale]


def _ensure(lib: Any) -> None:
    names = ",".join("?" * len(_TABLES))
    present = lib.db.execute(f"SELECT COUNT(*) FROM sqlite_master WHERE name IN ({names})", _TABLES).fetchone()[0]
    if present < len(_TABLES):
        with _transaction(lib):
            store.ensure_tables(lib.db)


@contextmanager
def _transaction(lib: Any) -> Iterator[None]:
    try:
        manager = lib._write()
        manager.__enter__()
    except LibraryError as exc:
        raise ProductionError("busy", "Archivio occupato: riprova tra un istante.") from exc
    try:
        yield
    except BaseException as exc:
        manager.__exit__(type(exc), exc, exc.__traceback__)
        raise
    else:
        manager.__exit__(None, None, None)


@contextmanager
def _library(studio: Any) -> Iterator[Any]:
    with studio.lock, studio.library() as lib:
        _ensure(lib)
        yield lib


def _project_title(lib: Any, session: str) -> str:
    row = lib.db.execute("SELECT title FROM sessions WHERE id=?", (session,)).fetchone()
    if row is None:
        raise ProductionError("not_found", "Progetto non trovato.")
    return str(row[0])


def _one_line(value: Any, limit: int, name: str, *, allow_empty: bool = False) -> str:
    try:
        return pp._one_line(value, limit, name, allow_empty=allow_empty)
    except wf.WorkflowValidationError as exc:
        raise ProductionError("validation", str(exc), details=[pp.error(None, name, str(exc))]) from exc


# ===================================================================== context

class _Takes:
    """Takes of a project as the library sees them now."""

    def __init__(self, lib: Any, session: str) -> None:
        self.raw = lib.list_media(session)
        self.by_id = {t["asset_id"]: t for t in self.raw}
        self.durations = {t["asset_id"]: int(t["metadata"]["duration_ms"]) for t in self.raw if t["present"]}
        self.has_audio = {t["asset_id"]: bool(t["metadata"].get("has_audio", False)) for t in self.raw}
        self._fps: dict[tuple, str | None] = {}

    def fingerprint(self, assets: list[str] | set[str]) -> str | None:
        key = tuple(sorted(set(assets)))
        if key not in self._fps:
            self._fps[key] = pm.takes_fingerprint(self.by_id, key)
        return self._fps[key]


def _style_resolver(db: Any):
    from . import editorial_workflow_store as v2_store
    from . import style_profiles
    builtin = {p["profile_id"]: p["label"] for p in style_profiles.catalog()["profiles"]}
    # Read custom brand kits only when their table exists (no DDL from a read or a dry run).
    has_custom = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='custom_brand_profiles'"
                            ).fetchone() is not None

    def resolve(ident: str) -> str | None:
        if not isinstance(ident, str):
            return None
        if ident in builtin:
            return builtin[ident]
        custom = v2_store.get_custom_brand(db, ident) if has_custom else None
        return custom["label"] if custom else None
    return resolve


def _stale(node: dict, project: dict, takes: _Takes) -> dict:
    return tree.stale_flags(node, brief_fp=project["brief_fp"], takes_fp=takes.fingerprint(node["assets"]))


def _previews(studio: Any, lib: Any, session: str, node_ids: list[str]) -> dict:
    from . import production_render
    try:
        states = production_render.preview_states(studio, lib, session, node_ids)
    except ProductionError as exc:
        if exc.code != "not_implemented":
            raise
        states = {}
    return states if isinstance(states, dict) else {}


def _finals(studio: Any, lib: Any, session: str, nodes_by_id: dict) -> list[dict]:
    from . import production_finals
    try:
        finals = production_finals.list_finals(studio, lib, session, nodes_by_id)
    except ProductionError as exc:
        if exc.code != "not_implemented":
            raise
        finals = []
    return list(finals or [])


def _queue(studio: Any, session: str) -> dict:
    from . import production_render
    try:
        return production_render.queue_summary(studio, session)
    except ProductionError as exc:
        if exc.code != "not_implemented":
            raise
        return {"active": None, "queued": [], "recent": []}


def _director(studio: Any, session: str, open_requests: int, take_ids: set[str]) -> dict:
    """``TreeProjection.director``: the project grant's own status (track D),
    with getattr fallbacks for an access object without ``director_status``.

    ``covers_all_takes`` is false when takes were added after the grant: Studio
    then renews the grant, because the Director cannot read uncovered takes."""
    access = getattr(studio, "access", None)
    status = getattr(access, "director_status", None)
    if callable(status):
        info = status(session)
        active, seen = bool(info.get("active")), info.get("last_seen_at")
    else:
        same = access is not None and getattr(access, "session", None) == session
        active = bool(access is not None and getattr(access, "project", False) and same
                      and access.summary().get("active"))
        seen = getattr(access, "last_seen_at", None) if same else None
    if isinstance(seen, bool) or not isinstance(seen, (int, float)) or seen < 0:
        seen = None
    granted = getattr(access, "assets", None) if active else None
    covers = bool(active and isinstance(granted, (set, frozenset)) and take_ids <= granted)
    return {"active": active, "last_seen_at": int(seen) if seen is not None else None,
            "open_requests": open_requests, "covers_all_takes": covers}


def _take_views(studio: Any, lib: Any, session: str, takes: _Takes) -> list[dict]:
    pending: set[str] = set()
    try:
        summary = library_jobs.summary(lib, session)
        if summary and summary["status"] == "running":
            record = library_jobs.read(lib, session)
            pending = set(record["request"]["assets"][record["done"]:]) if record else set()
    except LibraryError:
        pending = set()
    chained, chain_errors = prep.take_state(studio, session)
    pending |= chained
    errors: dict[str, str] = {}
    job = dict(getattr(studio, "job", {}) or {})
    if job.get("session") == session and job.get("kind") in prep.CONTRACT_KIND:
        for item in job.get("results") or []:
            if isinstance(item, dict) and item.get("status") == "error" and isinstance(item.get("error"), str):
                errors[item.get("asset_id")] = item["error"]
    out = []
    for take in takes.raw:
        kinds = {r["kind"] for r in take["derived"] if r["present"]}
        prepared = {"proxy": "proxy" in kinds, "transcript": "transcript" in kinds, "audio_qc": "audio-qc" in kinds}
        error = None if take["present"] else "File originale non disponibile o modificato."
        # A chained step's error stays visible until that preparation succeeds.
        error = error or next((chain_errors[(take["asset_id"], kind)] for kind in PREPARE_KINDS
                               if (take["asset_id"], kind) in chain_errors and not prepared[kind]), None)
        error = error or errors.get(take["asset_id"])
        out.append({
            "asset_id": take["asset_id"], "label": str(take["label"])[:240],
            "duration_ms": int(take["metadata"]["duration_ms"]),
            "has_audio": bool(take["metadata"].get("has_audio", False)),
            "prepared": prepared,
            "preparing": take["asset_id"] in pending,
            "error": error[:240] if error else None,
        })
    return out


def _undo_target(lib: Any, session: str, nodes_by_id: dict, letters: dict) -> dict | None:
    """``TreeProjection.undo``: the author's newest undoable action, or null."""
    plan = tree.plan_undo(store.load_events(lib.db, session, kinds=tree.UNDO_EVENT_KINDS))
    if plan is None:
        return None
    return {"event_seq": plan["seq"], "label": tree.undo_label(plan, nodes_by_id, letters)}


def _volatile(studio: Any, lib: Any, session: str, *, takes: _Takes, nodes_by_id: dict,
              open_requests: int) -> dict:
    """``VOLATILE_FIELDS``: change without bumping ``tree_version`` (also in the unchanged body)."""
    return {
        "takes": _take_views(studio, lib, session, takes),
        "queue": _queue(studio, session),
        "director": _director(studio, session, open_requests, set(takes.by_id)),
        "finals": _finals(studio, lib, session, nodes_by_id),
        "preparation": prep.summary(studio, lib, session),
    }


def _projection(studio: Any, lib: Any, session: str) -> dict:
    """Full ``TreeProjection`` (API §3)."""
    title = _project_title(lib, session)
    project = store.load_project(lib.db, session)
    takes = _Takes(lib, session)
    nodes = store.load_nodes(lib.db, session)
    nodes_by_id = {n["node_id"]: n for n in nodes}
    letters = tree.story_letters(nodes)
    previews = _previews(studio, lib, session, [n["node_id"] for n in nodes])
    lights = [tree.node_light(n, stale=_stale(n, project, takes), preview=previews.get(n["node_id"]))
              for n in nodes]
    requests = store.load_requests(lib.db, session)
    project_title = title[:120]
    views = [tree.request_view(r, project_title=project_title, nodes_by_id=nodes_by_id, letters=letters)
             for r in requests]
    open_count = sum(1 for r in requests if r["status"] == "open")
    volatile = _volatile(studio, lib, session, takes=takes, nodes_by_id=nodes_by_id, open_requests=open_count)
    return {
        "schema_version": SCHEMA_VERSION, "session": session, "project_title": project_title,
        "tree_version": project["tree_version"], "brief": project["brief"],
        "brief_version": project["brief_version"], "coverage": project["coverage"],
        "takes": volatile["takes"], "nodes": lights, "requests": views, "finals": volatile["finals"],
        "director": volatile["director"],
        "queue": volatile["queue"],
        "next_actions": tree.next_actions(takes=volatile["takes"], brief=project["brief"], nodes=nodes,
                                          requests=requests, finals=volatile["finals"], letters=letters),
        "undo": _undo_target(lib, session, nodes_by_id, letters),
        "settings": store.load_settings(lib.db, session),
        "preparation": volatile["preparation"],
    }


def _request_view(lib: Any, session: str, request: dict) -> dict:
    index = store.load_index(lib.db, session)
    return tree.request_view(request, project_title=_project_title(lib, session)[:120],
                             nodes_by_id={n["node_id"]: n for n in index}, letters=tree.story_letters(index))


# ==================================================================== projects

def _unix(created_at: Any) -> int | None:
    try:
        return calendar.timegm(time.strptime(str(created_at), "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return None


def _summary(studio: Any, lib: Any, row: dict) -> dict:
    session = row["id"]
    project = store.load_project(lib.db, session)
    finals_ready = 0
    if project["updated_at"] is not None and store.count_nodes(lib.db, session):
        nodes = store.load_nodes(lib.db, session)
        finals = _finals(studio, lib, session, {n["node_id"]: n for n in nodes})
        finals_ready = sum(1 for f in finals if (f.get("export") or {}).get("status") == "ready")
    return {"session": session, "project_title": str(row["title"])[:120], "takes": int(row["take_count"]),
            "finals_ready": finals_ready,
            "updated_at": project["updated_at"] if project["updated_at"] is not None else _unix(row["created_at"])}


@_guard
def list_projects(studio: Any, args: dict, access: Any = None) -> dict:
    """``{projects: [ProjectSummary]}``, newest first. A Director only sees its project."""
    _args(args, set(), {"session"})
    if access is not None:
        only = getattr(access, "session", None)
        if "session" in args:
            _session(args, access)
    else:
        only = _session(args, None) if "session" in args else None
    with _library(studio) as lib:
        rows = [r for r in lib.list_sessions() if only is None or r["id"] == only][:200]
        projects = [_summary(studio, lib, r) for r in rows]
    projects.sort(key=lambda p: (p["updated_at"] or 0, p["session"]), reverse=True)
    return {"projects": projects}


def _slug(title: str) -> str:
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:48].strip("-")
    return text or "progetto"


@_guard
def create_project(studio: Any, args: dict, access: Any = None) -> dict:
    """Create an empty project (library session) from a title. Human only."""
    _human_only(access)
    _args(args, {"title"})
    title = _one_line(args["title"], LIMITS["title_chars"], "title")
    base = _slug(title)
    with _library(studio) as lib:
        taken = {r["id"] for r in lib.list_sessions()}
        candidates = [base] + [f"{base}-{n}" for n in range(2, 50)] + [f"{base}-{uuid.uuid4().hex[:8]}"]
        for candidate in candidates:
            if candidate in taken:
                continue
            try:
                lib.create_session(candidate, title)
            except LibraryError as exc:
                if "already exists" in str(exc):
                    continue
                raise
            row = next(r for r in lib.list_sessions() if r["id"] == candidate)
            return _summary(studio, lib, row)
    raise ProductionError("conflict", "Impossibile creare il progetto: riprova.")


# ======================================================================== tree

@_guard
def get_tree(studio: Any, args: dict, access: Any = None) -> dict:
    """``TreeProjection``; ``since_version`` equal to the current version returns
    the ``UnchangedTree`` body: ``{schema_version, session, tree_version,
    unchanged: true}`` plus the volatile ``takes``, ``queue``, ``director``,
    ``finals`` and ``preparation`` (they change without bumping the version)."""
    _args(args, {"session"}, {"since_version"})
    session = _session(args, access)
    since = args.get("since_version")
    if since is not None:
        since = _int(since, "since_version")
    with _library(studio) as lib:
        _project_title(lib, session)
        version = store.load_project(lib.db, session)["tree_version"]
        if since is not None and since == version:
            nodes = store.load_nodes(lib.db, session)
            volatile = _volatile(studio, lib, session, takes=_Takes(lib, session),
                                 nodes_by_id={n["node_id"]: n for n in nodes},
                                 open_requests=store.count_open_requests(lib.db, session))
            return {"schema_version": SCHEMA_VERSION, "session": session, "tree_version": version,
                    "unchanged": True, **volatile}
        return _projection(studio, lib, session)


@_guard
def get_node(studio: Any, args: dict, access: Any = None) -> dict:
    """``NodeDetail`` with the requested ``sections`` (default: metrics, preview).

    Text-bearing sections (``text``, ``words``, cut texts) need the grant's text
    consent; ``timeline`` is omitted while composition is not implemented."""
    _args(args, {"session", "node_id"}, {"sections"})
    session = _session(args, access)
    node_id = args["node_id"]
    if not _is_id(node_id):
        raise ProductionError("invalid_argument", "node_id non valido.")
    sections = args.get("sections", list(DEFAULT_SECTIONS))
    if (not isinstance(sections, list) or len(sections) > len(NODE_SECTIONS)
            or any(s not in NODE_SECTIONS for s in sections) or len(set(sections)) != len(sections)):
        raise ProductionError("invalid_argument", "sections: valori ammessi " + ", ".join(NODE_SECTIONS) + ".")
    text_ok = access is None or bool(getattr(access, "text", False))
    with _library(studio) as lib:
        _project_title(lib, session)
        node = store.load_node(lib.db, session, node_id)
        if node is None:
            raise ProductionError("not_found", "Proposta non trovata.")
        path = store.load_path(lib.db, session, node_id)
        project = store.load_project(lib.db, session)
        takes = _Takes(lib, session)
        previews = _previews(studio, lib, session, [n["node_id"] for n in path])
        lights = [tree.node_light(n, stale=_stale(n, project, takes), preview=previews.get(n["node_id"]))
                  for n in path]
        out = {"node": lights[-1], "path": lights[:-1], "payload": node["payload"],
               "rationale": node["rationale"], "tradeoffs": node["tradeoffs"],
               "limitations": node["limitations"],
               "sections": _sections(studio, lib, session, node, path, takes, sections, text_ok,
                                     lights[-1]["preview"])}
        return out


def _sections(studio: Any, lib: Any, session: str, node: dict, path: list[dict], takes: _Takes,
              wanted: list[str], text_ok: bool, preview: dict) -> dict:
    stage = node["stage"]
    clips = pp.path_clips(path)
    parent_payload = path[-2]["payload"] if stage == "cut" and len(path) > 1 else None
    needs = {"text", "words", "cuts", "joins", "evidence"} & set(wanted)
    evidence = pm.load(lib, session, {c["asset_id"] for c in clips} & set(takes.durations)) if needs else {}
    judge = pm.EdgeJudge(evidence, takes.durations, takes.has_audio, text=text_ok)
    out: dict[str, Any] = {}
    for name in wanted:
        if name in TEXT_SECTIONS and not text_ok:
            continue
        if name == "text" and stage in ("story", "cut"):
            out["text"] = pm.text_section(clips, evidence, takes.durations)
        elif name == "words":
            out["words"] = pm.words_section(clips, evidence, takes.durations)
        elif name == "clips":
            out["clips"] = pm.clips_section(clips)
        elif name == "cuts":
            out["cuts"] = pm.cuts_section(stage, node["payload"], parent_payload, evidence, takes.durations,
                                          text=text_ok)
        elif name == "joins":
            out["joins"] = pm.joins(clips, judge)[:pm.MAX_SECTION_ITEMS]
        elif name == "beats":
            out["beats"] = pm.beats_section(node["payload"]) if stage == "look" else []
        elif name == "events":
            out["events"] = (pm.events_section(node["payload"], node["metrics"]["duration_ms"])
                             if stage == "sound" else [])
        elif name == "timeline":
            timeline = _timeline(studio, lib, session, path, text_ok)
            if timeline is not None:
                out["timeline"] = timeline
        elif name == "metrics":
            out["metrics"] = dict(node["metrics"])
        elif name == "evidence":
            edges = pm.joins(clips, judge)
            counts = {status: sum(1 for j in edges if j["status"] == status) for status in pm.SEVERITY}
            out["evidence"] = {
                "evidence_refs": list(node["payload"].get("evidence_refs", [])),
                "joins": counts,
                "takes": [{"asset_id": a, "transcript": (evidence.get(a) or {}).get("transcript") is not None}
                          for a in sorted({c["asset_id"] for c in clips})][:pm.MAX_SECTION_ITEMS],
            }
        elif name == "preview":
            out["preview"] = dict(preview)
    return out


def _timeline(studio: Any, lib: Any, session: str, path: list[dict], text_ok: bool) -> dict | None:
    from . import composition_assets
    from . import production_render
    from .montage_access import describe
    try:
        tape, digest = production_render.compose_tape(studio, lib, session, path)
    except ProductionError as exc:
        if exc.code == "not_implemented":
            return None
        raise
    allowed = frozenset(row["sha256"] for row in composition_assets.catalog(lib, session))
    view = describe(tape, text=text_ok, composition=allowed)
    view["composed_digest"] = digest
    return view


# ======================================================================= brief

@_guard
def save_brief(studio: Any, args: dict, access: Any = None) -> dict:
    """Store the project brief (``expected_tree_version``); returns the projection."""
    _args(args, {"session", "expected_tree_version", "brief"})
    session = _session(args, access)
    expected = _int(args["expected_tree_version"], "expected_tree_version")
    try:
        brief = wf.validate_brief(args["brief"])
    except wf.WorkflowValidationError as exc:
        raise ProductionError("validation", str(exc), details=[pp.error(None, "brief", str(exc))]) from exc
    actor, _ = _actor(access)
    with _library(studio) as lib:
        _rate(access, "write", session)
        _project_title(lib, session)
        with _transaction(lib):
            project = store.load_project(lib.db, session)
            if project["tree_version"] != expected:
                raise ProductionError("stale_version", "Il progetto è cambiato: ricarica e riprova.",
                                      latest={"tree_version": project["tree_version"],
                                              "brief_version": project["brief_version"]})
            seq = store.bump(lib.db, session, brief=brief, brief_fp=wf.canonical_digest(brief))
            store.append_event(lib.db, session, seq, "brief", actor,
                               data={"brief_version": project["brief_version"] + 1})
        return _projection(studio, lib, session)


# ===================================================================== propose

def _compose_error(studio: Any, lib: Any, session: str, path: list[dict]) -> tuple[str, str] | None:
    """Validate by composing the path on the v11 reducer (track B ``compose_tape``).

    Returns ``(field, message)``; the field is relative to the candidate proposal
    (``commands[2]``) or keeps the ancestor stage prefix (``story.clips``)."""
    from . import production_render
    from .project_commands import ProjectFormatError
    stage = path[-1]["stage"]
    try:
        production_render.compose_tape(studio, lib, session, path)
    except ProductionError as exc:
        if exc.code == "not_implemented":
            return None
        field = str((exc.details[0] if exc.details else {}).get("field") or "")
        if field.startswith(stage + "."):
            field = field[len(stage) + 1:]
        return (field or ("commands" if stage in ("look", "sound") else "clips"))[:120], exc.message[:300]
    except (LibraryError, ProjectFormatError) as exc:
        return ("commands" if stage in ("look", "sound") else "clips"), str(exc)[:300]
    return None


def _candidate(stage: str, parent_id: str | None, payload: dict, metrics: dict) -> dict:
    """``load_node``-shaped dict of a node that is not stored yet (for composition)."""
    return {"node_id": "candidate", "stage": stage, "parent_id": parent_id, "derived_from": None,
            "origin": "director", "actor": "mcp", "title": "", "summary": "", "rank": 1,
            "recommended": False, "status": "proposed", "status_version": 0, "created_at": 0,
            "payload": payload, "payload_digest": wf.canonical_digest(payload), "brief_fp": None,
            "takes_fp": "", "answers_request_id": None, "rationale": "", "tradeoffs": "",
            "limitations": "", "metrics": metrics, "warnings": [], "assets": [], "created_seq": 0}


class _Builder:
    """Validate proposals for one parent and compute server metrics."""

    def __init__(self, studio: Any, lib: Any, session: str, stage: str, parent: dict | None,
                 takes: _Takes) -> None:
        self.studio, self.lib, self.session = studio, lib, session
        self.stage, self.parent, self.takes = stage, parent, takes
        self.path = store.load_path(lib.db, session, parent["node_id"]) if parent else []
        self.style_label = _style_resolver(lib.db)
        self.ctx = pp.StageContext(stage=stage, durations=takes.durations, parent=parent,
                                   path_duration_ms=int(parent["metrics"]["duration_ms"]) if parent else 0,
                                   style_label=self.style_label)
        self._evidence: dict = {}

    def evidence_for(self, raws: list[Any]) -> None:
        assets = set()
        for raw in raws:
            if isinstance(raw, dict):
                for key in ("clips", "exclusions"):
                    for clip in raw.get(key) or [] if isinstance(raw.get(key), list) else []:
                        if isinstance(clip, dict) and isinstance(clip.get("asset_id"), str):
                            assets.add(clip["asset_id"])
        if self.parent is not None and self.stage == "cut":
            assets |= {c["asset_id"] for c in self.parent["payload"]["clips"]}
        assets &= set(self.takes.durations)
        missing = assets - set(self._evidence)
        if missing:
            self._evidence.update(pm.load(self.lib, self.session, missing))

    def build(self, raw: Any, index: int, *, server_fields: bool = False) -> tuple[dict | None, list[dict]]:
        normalized, errors = pp.validate_proposal(self.stage, raw, self.ctx, index=index,
                                                  server_fields=server_fields)
        if errors:
            return None, errors
        payload = normalized["payload"]
        judge = pm.EdgeJudge(self._evidence, self.takes.durations, self.takes.has_audio)
        if self.stage == "story":
            metrics, warnings = pm.story_metrics(payload, judge)
            assets = {c["asset_id"] for c in payload["clips"]}
        elif self.stage == "cut":
            metrics, warnings, blocking = pm.cut_metrics(payload, self.parent["payload"], judge)
            if blocking:
                return None, [pp.error(index, f, m) for f, m in blocking]
            assets = {c["asset_id"] for c in payload["clips"]}
        elif self.stage == "look":
            metrics, warnings = pm.look_metrics(payload, self.ctx.path_duration_ms,
                                                self.style_label(payload["style_profile"]) or "")
            assets = set(self.parent["assets"])
        else:
            metrics, warnings = pm.sound_metrics(payload, self.ctx.path_duration_ms)
            assets = set(self.parent["assets"])
        if store.payload_size(payload) > LIMITS["node_payload_bytes"]:
            return None, [pp.error(index, "proposal", f"La proposta supera {LIMITS['node_payload_bytes']} byte.")]
        problem = _compose_error(self.studio, self.lib, self.session,
                                 self.path + [_candidate(self.stage, self.parent["node_id"] if self.parent else None,
                                                         payload, metrics)])
        if problem:
            return None, [pp.error(index, problem[0], problem[1])]
        return {"common": normalized["common"], "payload": payload, "metrics": metrics,
                "warnings": warnings[:8], "assets": sorted(assets),
                "takes_fp": self.takes.fingerprint(assets)}, []


def _result(dry_run: bool, created: list[str], errors: list[dict], version: int) -> dict:
    return {"dry_run": dry_run, "created": created, "errors": errors[:32], "tree_version": version}


def _fail(dry_run: bool, errors: list[dict], version: int, *, code: str = "validation") -> dict:
    if dry_run:
        return _result(True, [], errors, version)
    message = errors[0]["message"]
    if len(errors) > 1:
        message = f"{message} (+{len(errors) - 1} altri problemi)"
    raise ProductionError(code, message[:480], details=errors)


@_guard
def propose(studio: Any, args: dict, access: Any = None) -> dict:
    """Create 1–16 proposals under one parent (story: ``parent_id`` null).

    ``dry_run`` returns the same indexed errors without writing. The server
    computes metrics, assigns actor/origin and links ``answers_request_id``."""
    _args(args, {"session", "stage", "proposals"}, {"parent_id", "coverage", "answers_request_id", "dry_run"})
    session = _session(args, access)
    stage = args["stage"]
    if stage not in STAGES:
        raise ProductionError("invalid_argument", "stage deve essere story, cut, look o sound.")
    parent_id = args.get("parent_id")
    if parent_id is not None and not _is_id(parent_id):
        raise ProductionError("invalid_argument", "parent_id non valido.")
    proposals = args["proposals"]
    if not isinstance(proposals, list) or not 1 <= len(proposals) <= LIMITS["proposals_per_call"]:
        raise ProductionError("invalid_argument", f"proposals: da 1 a {LIMITS['proposals_per_call']} proposte per chiamata.")
    dry_run = _bool(args.get("dry_run", False), "dry_run")
    request_id = args.get("answers_request_id")
    if request_id is not None and not _is_id(request_id):
        raise ProductionError("invalid_argument", "answers_request_id non valido.")
    actor, origin = _actor(access)
    with _library(studio) as lib:
        _rate(access, "validate" if dry_run else "write", session)
        _project_title(lib, session)
        with (_transaction(lib) if not dry_run else _nothing()):
            version = store.load_project(lib.db, session)["tree_version"]
            parent = store.load_node(lib.db, session, parent_id) if parent_id is not None else None
            try:
                tree.check_parent(stage, parent, parent_id)
            except ProductionError as exc:
                return _fail(dry_run, [pp.error(None, "parent_id", exc.message)], version, code="stage_order")
            takes = _Takes(lib, session)
            errors: list[dict] = []
            coverage = None
            if "coverage" in args:
                if stage != "story":
                    errors.append(pp.error(None, "coverage", "La copertura dei take si invia solo con le storie."))
                else:
                    coverage, cov_errors = pp.validate_coverage(args["coverage"], set(takes.by_id))
                    errors += cov_errors
            request = None
            if request_id is not None:
                request = store.load_request(lib.db, session, request_id)
                if request is None:
                    errors.append(pp.error(None, "answers_request_id", "Richiesta non trovata."))
                else:
                    target = (store.load_node(lib.db, session, request["target_node_id"])
                              if request["target_node_id"] else None)
                    problem = tree.answer_matches(request, stage=stage, parent_id=parent_id, target=target)
                    if problem:
                        errors.append(pp.error(None, "answers_request_id", problem))
            if store.count_nodes(lib.db, session) + len(proposals) > LIMITS["nodes_per_project"]:
                errors.append(pp.error(None, "proposals",
                                       f"Limite tecnico di {LIMITS['nodes_per_project']} proposte per progetto raggiunto."))
            if sum(1 for p in proposals if isinstance(p, dict) and p.get("recommended") is True) > 1:
                errors.append(pp.error(None, "recommended", "Al massimo una proposta consigliata per chiamata."))
            builder = _Builder(studio, lib, session, stage, parent, takes)
            builder.evidence_for(proposals)
            built = []
            for index, raw in enumerate(proposals):
                item, item_errors = builder.build(raw, index)
                errors += item_errors
                built.append(item)
            if errors:
                return _fail(dry_run, errors, version)
            if dry_run:
                return _result(True, [], [], version)
            if request is None:
                # Pausio's own auto-request for this path closes by itself when
                # proposals arrive; author-written requests need an explicit link.
                implicit = store.find_open_request(lib.db, session, stage, parent_id, "proposals")
                if implicit is not None and implicit["auto"]:
                    request, request_id = implicit, implicit["request_id"]
            count, _ = store.child_stats(lib.db, session, parent_id, stage)
            seq = store.bump(lib.db, session, coverage=coverage)
            now = store.now_s()
            brief_fp = store.load_project(lib.db, session)["brief_fp"]
            created = []
            for index, item in enumerate(built):
                node_id = tree.new_node_id(stage)
                common = item["common"]
                store.insert_node(lib.db, session, {
                    "node_id": node_id, "stage": stage, "parent_id": parent_id, "derived_from": None,
                    "origin": origin, "actor": actor, "answers_request_id": request_id,
                    "title": common["title"], "summary": common["summary"], "rationale": common["rationale"],
                    "tradeoffs": common["tradeoffs"], "limitations": common["limitations"],
                    "rank": common["rank"] or count + index + 1, "recommended": common["recommended"],
                    "payload": item["payload"], "metrics": item["metrics"], "warnings": item["warnings"],
                    "assets": item["assets"], "brief_fp": brief_fp, "takes_fp": item["takes_fp"],
                    "status": "proposed", "status_version": 0, "created_seq": seq, "created_at": now})
                store.append_event(lib.db, session, seq, "propose", actor, node_id=node_id,
                                   data={"stage": stage, "parent_id": parent_id, "answers_request_id": request_id},
                                   now=now)
                created.append(node_id)
            if request is not None:
                store.update_request(lib.db, session, request_id, status="answered",
                                     answered_by=request["answered_by"] + created,
                                     expected_status=request["status"], now=now)
                store.append_event(lib.db, session, seq, "request_answer", actor, request_id=request_id,
                                   data={"nodes": created}, now=now)
            return _result(False, created, [], seq)


@contextmanager
def _nothing() -> Iterator[None]:
    yield


# ====================================================================== derive

def _brand_resolver(db: Any):
    """v2 brand resolution (builtin or custom kit) for ``derive`` ``brand`` edits."""
    from . import style_profiles
    from .editorial_workflow_service import _resolve_brand_apply

    def resolve(profile: str) -> tuple[str, dict, dict]:
        try:
            return _resolve_brand_apply(profile, db=db)
        except style_profiles.StyleProfileError as exc:
            raise pp.PayloadError("edit.style_profile", str(exc)) from exc
    return resolve


@_guard
def derive(studio: Any, args: dict, access: Any = None) -> dict:
    """Create one derived sibling per node in ``node_ids`` (same parent,
    ``derived_from`` set, original untouched) by applying ``edit``."""
    _args(args, {"session", "node_ids", "edit"}, {"title", "dry_run"})
    session = _session(args, access)
    node_ids = args["node_ids"]
    if (not isinstance(node_ids, list) or not 1 <= len(node_ids) <= LIMITS["derive_nodes_per_call"]
            or any(not _is_id(n) for n in node_ids)
            or len(set(node_ids)) != len(node_ids)):
        raise ProductionError("invalid_argument",
                              f"node_ids: da 1 a {LIMITS['derive_nodes_per_call']} proposte distinte.")
    edit = pp.validate_edit(args["edit"])
    title = _one_line(args["title"], LIMITS["title_chars"], "title") if "title" in args else None
    dry_run = _bool(args.get("dry_run", False), "dry_run")
    actor, origin = _actor(access)
    author = "del Director" if access is not None else "dell'autore"
    with _library(studio) as lib:
        _rate(access, "validate" if dry_run else "write", session)
        _project_title(lib, session)
        with (_transaction(lib) if not dry_run else _nothing()):
            version = store.load_project(lib.db, session)["tree_version"]
            takes = _Takes(lib, session)
            errors: list[dict] = []
            built: list[tuple[dict, dict]] = []
            if store.count_nodes(lib.db, session) + len(node_ids) > LIMITS["nodes_per_project"]:
                errors.append(pp.error(None, "node_ids",
                                       f"Limite tecnico di {LIMITS['nodes_per_project']} proposte per progetto raggiunto."))
            for index, node_id in enumerate(node_ids):
                node = store.load_node(lib.db, session, node_id)
                if node is None:
                    errors.append(pp.error(index, f"node_ids[{index}]", "Proposta non trovata."))
                    continue
                parent = store.load_node(lib.db, session, node["parent_id"]) if node["parent_id"] else None
                try:
                    tree.check_parent(node["stage"], parent, node["parent_id"])
                except ProductionError as exc:
                    errors.append(pp.error(index, f"node_ids[{index}]", exc.message))
                    continue
                builder = _Builder(studio, lib, session, node["stage"], parent, takes)
                try:
                    raw = pp.apply_edit(node, parent, edit, author=author, style_label=builder.style_label,
                                        brand=_brand_resolver(lib.db))
                except pp.PayloadError as exc:
                    errors.append(pp.error(index, exc.field, exc.message))
                    continue
                except wf.WorkflowValidationError as exc:
                    errors.append(pp.error(index, "edit", str(exc)))
                    continue
                if title is not None:
                    raw["title"] = title
                builder.evidence_for([raw])
                item, item_errors = builder.build(raw, index, server_fields=True)
                if item_errors:
                    errors += item_errors
                    continue
                if wf.canonical_digest(item["payload"]) == node["payload_digest"]:
                    errors.append(pp.error(index, "edit", "La modifica non cambia la proposta."))
                    continue
                built.append((node, item))
            if errors:
                return _fail(dry_run, errors, version)
            if dry_run:
                return _result(True, [], [], version)
            seq = store.bump(lib.db, session)
            now = store.now_s()
            created = []
            ranks: dict[tuple, int] = {}
            for node, item in built:
                key = (node["parent_id"], node["stage"])
                if key not in ranks:
                    ranks[key] = store.child_stats(lib.db, session, node["parent_id"], node["stage"])[1]
                ranks[key] += 1
                common = item["common"]
                node_id = tree.new_node_id(node["stage"])
                store.insert_node(lib.db, session, {
                    "node_id": node_id, "stage": node["stage"], "parent_id": node["parent_id"],
                    "derived_from": node["node_id"], "origin": origin, "actor": actor, "answers_request_id": None,
                    "title": common["title"], "summary": common["summary"], "rationale": common["rationale"],
                    "tradeoffs": common["tradeoffs"], "limitations": common["limitations"],
                    "rank": ranks[key], "recommended": False, "payload": item["payload"],
                    "metrics": item["metrics"], "warnings": item["warnings"], "assets": item["assets"],
                    # Content authored under the original's brief: keep its fingerprint.
                    "brief_fp": node["brief_fp"], "takes_fp": item["takes_fp"],
                    "status": "proposed", "status_version": 0, "created_seq": seq, "created_at": now})
                store.append_event(lib.db, session, seq, "derive", actor, node_id=node_id,
                                   data={"derived_from": node["node_id"], "edit": edit["kind"]}, now=now)
                created.append(node_id)
            return _result(False, created, [], seq)


# ====================================================================== status

def _verdict(value: Any) -> str:
    """Short verdict text (same 240-char bound as the MCP tool)."""
    if not isinstance(value, str):
        raise ProductionError("invalid_argument", "verdict deve essere un testo (massimo 240 caratteri).")
    return _prose(value, 240, "verdict")


def _prose(value: Any, limit: int, name: str) -> str:
    try:
        return wf._prose(value, limit, allow_empty=True, field=name)
    except wf.WorkflowValidationError as exc:
        raise ProductionError("invalid_argument", str(exc)) from exc


def _approved_nodes(studio: Any, lib: Any, session: str) -> set[str]:
    nodes = store.load_nodes(lib.db, session)
    finals = _finals(studio, lib, session, {n["node_id"]: n for n in nodes})
    return {node_id for f in finals if f.get("approved_digest") for node_id in f.get("path", [])}


@_guard
def set_status(studio: Any, args: dict, access: Any = None) -> dict:
    """Keep / discard / restore nodes (all-or-nothing, ``expected_status_version`` per node).

    Never touches any other node. When the author keeps a node, the
    auto-request rule may record an open request for the next stage."""
    _args(args, {"session", "changes"}, {"reason", "verdict"})
    session = _session(args, access)
    changes = args["changes"]
    if not isinstance(changes, list) or not 1 <= len(changes) <= LIMITS["status_changes_per_call"]:
        raise ProductionError("invalid_argument", f"changes: da 1 a {LIMITS['status_changes_per_call']} modifiche.")
    seen: set[str] = set()
    for change in changes:
        _args(change, {"node_id", "status", "expected_status_version"})
        if not _is_id(change["node_id"]) or change["node_id"] in seen:
            raise ProductionError("invalid_argument", "changes: node_id non valido o ripetuto.")
        if change["status"] not in NODE_STATUSES:
            raise ProductionError("invalid_argument", "changes: stato non valido.")
        _int(change["expected_status_version"], "expected_status_version")
        seen.add(change["node_id"])
    extra: dict[str, Any] = {}
    if "reason" in args:
        extra["reason"] = _prose(args["reason"], LIMITS["note_chars"], "reason")
    if "verdict" in args:
        extra["verdict"] = _verdict(args["verdict"])
    actor, _ = _actor(access)
    with _library(studio) as lib:
        _rate(access, "write", session)
        _project_title(lib, session)
        with _transaction(lib):
            current = {}
            for change in changes:
                node = store.load_node(lib.db, session, change["node_id"])
                if node is None:
                    raise ProductionError("not_found", "Proposta non trovata.")
                current[node["node_id"]] = node
            stale = [{"node_id": n["node_id"], "status": n["status"], "status_version": n["status_version"]}
                     for c in changes for n in [current[c["node_id"]]]
                     if n["status_version"] != c["expected_status_version"]]
            if stale:
                raise ProductionError("stale_version", "Proposta aggiornata nel frattempo: ricarica e riprova.",
                                      latest={"nodes": stale,
                                              "tree_version": store.load_project(lib.db, session)["tree_version"]})
            effective = [c for c in changes if current[c["node_id"]]["status"] != c["status"]]
            if access is not None and effective:
                locked = _approved_nodes(studio, lib, session) & {c["node_id"] for c in effective}
                if locked:
                    raise ProductionError("forbidden", "Un video confermato è in sola lettura per il Director.")
            if effective:
                seq = store.bump(lib.db, session)
                now = store.now_s()
                for position, change in enumerate(effective):
                    node = current[change["node_id"]]
                    new_version = store.set_status(lib.db, session, node["node_id"], change["status"],
                                                   node["status_version"])
                    data = {"before": node["status"], "after": change["status"], "status_version": new_version}
                    if position == 0:
                        data.update(extra)
                    store.append_event(lib.db, session, seq, "status", actor, node_id=node["node_id"],
                                       data=data, now=now)
                if access is None and store.load_settings(lib.db, session)["auto_requests"]:
                    _auto_requests(lib, session, seq, now, [c["node_id"] for c in effective if c["status"] == "kept"])
        return _projection(studio, lib, session)


def _auto_requests(lib: Any, session: str, seq: int, now: int, kept_ids: list[str]) -> None:
    if not kept_ids:
        return
    index = {n["node_id"]: n for n in store.load_index(lib.db, session)}
    for node_id in kept_ids:
        node = index[node_id]
        child = CHILD_STAGE[node["stage"]]
        if child is None:
            continue
        if not tree.needs_auto_request(node, index,
                                       has_children=store.has_children(lib.db, session, node_id),
                                       open_request=store.find_open_request(lib.db, session, child, node_id) is not None):
            continue
        if store.count_open_requests(lib.db, session) >= LIMITS["open_requests_per_project"]:
            return
        request_id = tree.new_request_id()
        store.insert_request(lib.db, session, {
            "request_id": request_id, "stage": child, "target_node_id": node_id, "kind": "proposals",
            "note": "", "status": "open", "answered_by": [], "auto": True,
            "created_at": now, "updated_at": now, "created_seq": seq})
        store.append_event(lib.db, session, seq, "request", "studio", request_id=request_id,
                           data={"auto": True, "stage": child, "target_node_id": node_id}, now=now)


# ======================================================================== undo

@_guard
def undo(studio: Any, args: dict, access: Any = None) -> dict:
    """Undo the author's newest status batch, derivation or Studio proposal (human only).

    ``expected_event_seq`` must be ``TreeProjection.undo.event_seq`` (the
    ``tree_version`` returned by that action). A proposal kept since then by
    someone else, or a status moved since then, answers ``conflict``."""
    _human_only(access)
    _args(args, {"session", "expected_event_seq"})
    session = _session(args, access)
    expected = _int(args["expected_event_seq"], "expected_event_seq")
    with _library(studio) as lib:
        _project_title(lib, session)
        with _transaction(lib):
            events = store.load_events(lib.db, session, kinds=tree.UNDO_EVENT_KINDS)
            plan = tree.plan_undo(events)
            version = store.load_project(lib.db, session)["tree_version"]
            if plan is None:
                raise ProductionError("not_found", "Nessuna azione da annullare.")
            if plan["seq"] != expected:
                raise ProductionError("stale_version", "L'ultima azione da annullare è cambiata: ricarica.",
                                      latest={"event_seq": plan["seq"], "tree_version": version})
            nodes = {n: store.load_node(lib.db, session, n)
                     for n in [r["node_id"] for r in plan["revert"]] + plan["discard"]}
            moved = []
            for row in plan["revert"]:
                node = nodes[row["node_id"]]
                if node is None or node["status"] != row["after"]:
                    moved.append({"node_id": row["node_id"], "status": node["status"] if node else None,
                                  "status_version": node["status_version"] if node else None})
            for node_id in plan["discard"]:
                node = nodes[node_id]
                if node is not None and node["status"] == "kept":
                    # Kept after this action (e.g. by the Director): never discard a kept path silently.
                    moved.append({"node_id": node_id, "status": "kept", "status_version": node["status_version"]})
            if moved:
                raise ProductionError("conflict", "Una proposta è cambiata dopo questa azione: annullamento non possibile.",
                                      latest={"nodes": moved, "tree_version": version})
            seq = store.bump(lib.db, session)
            now = store.now_s()
            for row in plan["revert"]:
                node = nodes[row["node_id"]]
                store.set_status(lib.db, session, node["node_id"], row["before"], node["status_version"])
                store.append_event(lib.db, session, seq, "undo", "studio", node_id=node["node_id"],
                                   data={"undoes": plan["seq"], "before": row["after"], "after": row["before"]}, now=now)
            for node_id in plan["discard"]:
                node = nodes[node_id]
                if node is not None and node["status"] != "discarded":
                    store.set_status(lib.db, session, node_id, "discarded", node["status_version"])
                    store.append_event(lib.db, session, seq, "undo", "studio", node_id=node_id,
                                       data={"undoes": plan["seq"], "before": node["status"], "after": "discarded"},
                                       now=now)
            for request_id in plan["cancel_requests"]:
                request = store.load_request(lib.db, session, request_id)
                if request is not None and request["status"] == "open":
                    store.update_request(lib.db, session, request_id, status="cancelled",
                                         answered_by=request["answered_by"], expected_status="open", now=now)
                    store.append_event(lib.db, session, seq, "undo", "studio", request_id=request_id,
                                       data={"undoes": plan["seq"], "request": "cancelled"}, now=now)
            for answer in plan["reopen_requests"]:
                request = store.load_request(lib.db, session, answer["request_id"])
                if request is None or request["status"] != "answered":
                    continue
                remaining = [n for n in request["answered_by"] if n not in set(answer["nodes"])]
                store.update_request(lib.db, session, answer["request_id"],
                                     status="answered" if remaining else "open", answered_by=remaining,
                                     expected_status="answered", now=now)
                store.append_event(lib.db, session, seq, "undo", "studio", request_id=answer["request_id"],
                                   data={"undoes": plan["seq"], "request": "answered" if remaining else "open"},
                                   now=now)
            store.append_event(lib.db, session, seq, "undo", "studio", data={"undoes": plan["seq"]}, now=now)
        return _projection(studio, lib, session)


# ==================================================================== requests

@_guard
def list_requests(studio: Any, args: dict, access: Any = None) -> dict:
    """Open requests plus the newest 50 closed ones (or only ``status``)."""
    _args(args, {"session"}, {"status"})
    session = _session(args, access)
    status = args.get("status")
    if status is not None and status not in REQUEST_STATUSES:
        raise ProductionError("invalid_argument", "status deve essere open, answered o cancelled.")
    with _library(studio) as lib:
        title = _project_title(lib, session)[:120]
        index = store.load_index(lib.db, session)
        nodes_by_id, letters = {n["node_id"]: n for n in index}, tree.story_letters(index)
        return {"requests": [tree.request_view(r, project_title=title, nodes_by_id=nodes_by_id, letters=letters)
                             for r in store.load_requests(lib.db, session, status=status)]}


@_guard
def create_request(studio: Any, args: dict, access: Any = None) -> dict:
    """Record an author request to the Director (human only); returns it with its chat message."""
    _human_only(access)
    _args(args, {"session", "stage", "target_node_id", "kind", "note"})
    session = _session(args, access)
    stage, kind, target_id = args["stage"], args["kind"], args["target_node_id"]
    if stage not in STAGES:
        raise ProductionError("invalid_argument", "stage deve essere story, cut, look o sound.")
    if kind not in REQUEST_KINDS:
        raise ProductionError("invalid_argument", "kind deve essere proposals o variant.")
    if target_id is not None and not _is_id(target_id):
        raise ProductionError("invalid_argument", "target_node_id non valido.")
    try:
        note = wf._prose(args["note"], LIMITS["note_chars"], allow_empty=True, field="note")
    except wf.WorkflowValidationError as exc:
        raise ProductionError("validation", str(exc), details=[pp.error(None, "note", str(exc))]) from exc
    with _library(studio) as lib:
        _project_title(lib, session)
        with _transaction(lib):
            target = store.load_node(lib.db, session, target_id) if target_id is not None else None
            tree.check_request_target(stage, kind, target, target_id)
            if store.count_open_requests(lib.db, session) >= LIMITS["open_requests_per_project"]:
                raise ProductionError("validation", f"Troppe richieste aperte ({LIMITS['open_requests_per_project']}): "
                                                    "annullane qualcuna.")
            seq = store.bump(lib.db, session)
            now = store.now_s()
            request = {"request_id": tree.new_request_id(), "stage": stage, "target_node_id": target_id,
                       "kind": kind, "note": note, "status": "open", "answered_by": [], "auto": False,
                       "created_at": now, "updated_at": now, "created_seq": seq}
            store.insert_request(lib.db, session, request)
            store.append_event(lib.db, session, seq, "request", "studio", request_id=request["request_id"],
                               data={"auto": False, "stage": stage, "target_node_id": target_id}, now=now)
        return _request_view(lib, session, store.load_request(lib.db, session, request["request_id"]))


@_guard
def cancel_request(studio: Any, args: dict, access: Any = None) -> dict:
    """Cancel an open author request (human only)."""
    _human_only(access)
    _args(args, {"session", "request_id"})
    session = _session(args, access)
    request_id = args["request_id"]
    if not _is_id(request_id):
        raise ProductionError("invalid_argument", "request_id non valido.")
    with _library(studio) as lib:
        _project_title(lib, session)
        with _transaction(lib):
            request = store.load_request(lib.db, session, request_id)
            if request is None:
                raise ProductionError("not_found", "Richiesta non trovata.")
            if request["status"] != "open":
                raise ProductionError("conflict", "La richiesta non è più aperta.",
                                      latest={"request": _request_view(lib, session, request)})
            seq = store.bump(lib.db, session)
            store.update_request(lib.db, session, request_id, status="cancelled",
                                 answered_by=request["answered_by"], expected_status="open")
            store.append_event(lib.db, session, seq, "request_cancel", "studio", request_id=request_id)
        return _request_view(lib, session, store.load_request(lib.db, session, request_id))


# ==================================================================== settings

@_guard
def save_settings(studio: Any, args: dict, access: Any = None) -> dict:
    """Store project settings (human only, ``expected_tree_version``); returns the projection.

    ``settings`` may carry any subset of ``DEFAULT_SETTINGS`` keys (booleans);
    omitted keys keep their current value."""
    _human_only(access)
    _args(args, {"session", "expected_tree_version", "settings"})
    session = _session(args, access)
    expected = _int(args["expected_tree_version"], "expected_tree_version")
    raw = args["settings"]
    if not isinstance(raw, dict) or not raw or set(raw) - set(DEFAULT_SETTINGS):
        raise ProductionError("invalid_argument", "settings: campi ammessi " + ", ".join(DEFAULT_SETTINGS) + ".")
    for key, value in raw.items():
        if type(value) is not type(DEFAULT_SETTINGS[key]):
            raise ProductionError("invalid_argument", f"settings.{key} deve essere vero o falso.")
    with _library(studio) as lib:
        _project_title(lib, session)
        with _transaction(lib):
            project = store.load_project(lib.db, session)
            if project["tree_version"] != expected:
                raise ProductionError("stale_version", "Il progetto è cambiato: ricarica e riprova.",
                                      latest={"tree_version": project["tree_version"]})
            settings = {**store.load_settings(lib.db, session), **raw}
            seq = store.bump(lib.db, session)
            store.save_settings(lib.db, session, settings)
            store.append_event(lib.db, session, seq, "settings", "studio", data=dict(raw))
        return _projection(studio, lib, session)


# ============================================================== preparation

@_guard
def prepare_takes(studio: Any, args: dict, access: Any = None) -> dict:
    """Run the missing preparations of the given takes (default: all), one kind
    after the other: proxy → transcript → audio_qc (``kinds`` narrows them).

    Reuses the library batches (single job slot: ``busy`` when taken). ASR uses
    the default offline cached model, never a download. Returns ``{started,
    steps: [{kind, asset_ids}], takes, preparation}``; progress then appears in
    ``TreeProjection.takes[].preparing/error`` and ``preparation``."""
    _args(args, {"session"}, {"asset_ids", "kinds"})
    session = _session(args, access)
    if access is not None and not getattr(access, "prepare", False):
        raise ProductionError("forbidden", "Preparazione non autorizzata per il Director.")
    kinds = args.get("kinds", list(PREPARE_KINDS))
    if (not isinstance(kinds, list) or not kinds or len(set(map(str, kinds))) != len(kinds)
            or any(k not in PREPARE_KINDS for k in kinds)):
        raise ProductionError("invalid_argument", "kinds: valori ammessi " + ", ".join(PREPARE_KINDS) + ".")
    asset_ids = args.get("asset_ids")
    if asset_ids is not None and (
            not isinstance(asset_ids, list) or not 1 <= len(asset_ids) <= LIMITS["prepare_takes_per_call"]
            or any(not isinstance(a, str) or not 1 <= len(a) <= 128 for a in asset_ids)
            or len(set(asset_ids)) != len(asset_ids)):
        raise ProductionError("invalid_argument",
                              f"asset_ids: da 1 a {LIMITS['prepare_takes_per_call']} video distinti.")
    granted = getattr(access, "assets", None) if access is not None else None
    with _library(studio) as lib:
        _rate(access, "write", session)
        _project_title(lib, session)
        takes = _Takes(lib, session)
        if asset_ids is None:
            asset_ids = [t["asset_id"] for t in takes.raw if t["present"]
                         and (granted is None or t["asset_id"] in granted)][:LIMITS["prepare_takes_per_call"]]
        unknown = [a for a in asset_ids if a not in takes.by_id]
        if unknown:
            raise ProductionError("not_found", "Video non trovato nel progetto.")
        if granted is not None and any(a not in granted for a in asset_ids):
            raise ProductionError("forbidden", "Video non coperto dall'accesso del Director.")
        missing = [a for a in asset_ids if not takes.by_id[a]["present"]]
        if missing:
            raise ProductionError("validation", "File originale non disponibile o modificato: reimporta il video.")
        steps = prep.plan(takes.raw, asset_ids, kinds)
    if steps:
        prep.start(studio, session, steps)
    with _library(studio) as lib:
        return {"started": bool(steps), "steps": [{"kind": k, "asset_ids": a} for k, a in steps],
                "takes": _take_views(studio, lib, session, _Takes(lib, session)),
                "preparation": prep.summary(studio, lib, session)}
