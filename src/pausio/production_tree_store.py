"""SQLite persistence for the v3 proposal tree (private MediaLibrary DB).

Owned by track A (data). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.

Tables (all ``ON DELETE CASCADE`` from ``sessions``):

* ``production_v3``        one row per project: ``tree_version`` (bumped by
  every write), brief, brief fingerprint/version, last story coverage.
* ``proposal_nodes_v3``     immutable proposal nodes; only ``status`` and
  ``status_version`` may change (enforced by an SQLite trigger).
* ``proposal_events_v3``    append-only audit log (UPDATE refused by trigger).
  ``seq`` is the ``tree_version`` produced by the write, so every event of
  one write shares the same ``seq`` (one undoable batch).
* ``director_requests_v3``  author requests to the Director.
* ``production_settings_v3`` per-project settings (``auto_requests``); a
  missing row means the defaults of ``production_contract.DEFAULT_SETTINGS``.

Callers own the transaction (``with lib._write():``) and the Studio lock;
functions here never commit. JSON columns are size-bounded.
"""
from __future__ import annotations

import json
import time
from typing import Any

from .editorial_workflow import canonical_digest
from .production_contract import DEFAULT_SETTINGS, LIMITS, NODE_ORIGINS, NODE_STATUSES, ProductionError, STAGES

MAX_BRIEF_BYTES = 16 * 1024
MAX_COVERAGE_BYTES = 64 * 1024
MAX_EVENT_BYTES = 8 * 1024
MAX_SMALL_JSON_BYTES = 8 * 1024
MAX_ANSWERED_BY = 64

_NODE_COLUMNS = (
    "node_id", "session", "stage", "parent_id", "derived_from", "origin", "actor",
    "answers_request_id", "title", "summary", "rationale", "tradeoffs", "limitations",
    "rank", "recommended", "payload_json", "payload_digest", "metrics_json",
    "warnings_json", "assets_json", "brief_fp", "takes_fp", "status", "status_version",
    "created_seq", "created_at",
)
_IMMUTABLE = ", ".join(c for c in _NODE_COLUMNS if c not in ("status", "status_version"))
_REQUEST_COLUMNS = (
    "request_id", "session", "stage", "target_node_id", "kind", "note", "status",
    "answered_by_json", "auto", "created_at", "updated_at", "created_seq",
)


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


def ensure_tables(db: Any) -> None:
    """Create v3 tables if missing (idempotent)."""
    statements = (
        """CREATE TABLE IF NOT EXISTS production_v3 (
            session TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
            tree_version INTEGER NOT NULL CHECK(tree_version >= 0),
            brief_json TEXT,
            brief_fp TEXT,
            brief_version INTEGER NOT NULL DEFAULT 0 CHECK(brief_version >= 0),
            coverage_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS proposal_nodes_v3 (
            node_id TEXT PRIMARY KEY,
            session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            stage TEXT NOT NULL CHECK(stage IN {_in(STAGES)}),
            parent_id TEXT,
            derived_from TEXT,
            origin TEXT NOT NULL CHECK(origin IN {_in(NODE_ORIGINS)}),
            actor TEXT NOT NULL CHECK(actor IN ('mcp','studio')),
            answers_request_id TEXT,
            title TEXT NOT NULL,
            summary TEXT NOT NULL,
            rationale TEXT NOT NULL,
            tradeoffs TEXT NOT NULL,
            limitations TEXT NOT NULL,
            rank INTEGER NOT NULL CHECK(rank >= 1),
            recommended INTEGER NOT NULL CHECK(recommended IN (0, 1)),
            payload_json TEXT NOT NULL,
            payload_digest TEXT NOT NULL,
            metrics_json TEXT NOT NULL,
            warnings_json TEXT NOT NULL,
            assets_json TEXT NOT NULL,
            brief_fp TEXT,
            takes_fp TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN {_in(NODE_STATUSES)}),
            status_version INTEGER NOT NULL CHECK(status_version >= 0),
            created_seq INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            CHECK((stage = 'story') = (parent_id IS NULL))
        )""",
        "CREATE INDEX IF NOT EXISTS idx_proposal_nodes_v3_session ON proposal_nodes_v3(session, created_seq)",
        "CREATE INDEX IF NOT EXISTS idx_proposal_nodes_v3_parent ON proposal_nodes_v3(session, parent_id)",
        # Invariant 2: a node's payload never changes; only status moves.
        f"""CREATE TRIGGER IF NOT EXISTS proposal_nodes_v3_immutable
            BEFORE UPDATE OF {_IMMUTABLE} ON proposal_nodes_v3
            BEGIN SELECT RAISE(ABORT, 'proposal nodes are immutable'); END""",
        """CREATE TABLE IF NOT EXISTS proposal_events_v3 (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            seq INTEGER NOT NULL CHECK(seq >= 1),
            kind TEXT NOT NULL,
            actor TEXT NOT NULL CHECK(actor IN ('mcp','studio')),
            node_id TEXT,
            request_id TEXT,
            data_json TEXT NOT NULL,
            created_at INTEGER NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS idx_proposal_events_v3_session ON proposal_events_v3(session, seq)",
        """CREATE TRIGGER IF NOT EXISTS proposal_events_v3_append_only
            BEFORE UPDATE ON proposal_events_v3
            BEGIN SELECT RAISE(ABORT, 'proposal events are append-only'); END""",
        f"""CREATE TABLE IF NOT EXISTS director_requests_v3 (
            request_id TEXT PRIMARY KEY,
            session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            stage TEXT NOT NULL CHECK(stage IN {_in(STAGES)}),
            target_node_id TEXT,
            kind TEXT NOT NULL CHECK(kind IN ('proposals','variant')),
            note TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('open','answered','cancelled')),
            answered_by_json TEXT NOT NULL DEFAULT '[]',
            auto INTEGER NOT NULL DEFAULT 0 CHECK(auto IN (0, 1)),
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            created_seq INTEGER NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS idx_director_requests_v3_session ON director_requests_v3(session, status)",
        """CREATE TABLE IF NOT EXISTS production_settings_v3 (
            session TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
            settings_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        )""",
    )
    for statement in statements:
        db.execute(statement)


# ------------------------------------------------------------------ encoding

def encode(data: Any, max_bytes: int, label: str) -> str:
    """Canonical bounded JSON (no NaN); raises a ``validation`` error when too large."""
    try:
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ProductionError("validation", f"{label}: JSON non valido.") from exc
    if len(raw.encode("utf-8")) > max_bytes:
        raise ProductionError("validation", f"{label} supera la dimensione massima di {max_bytes} byte.")
    return raw


def payload_size(payload: Any) -> int:
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8"))


def now_s() -> int:
    return int(time.time())


# ------------------------------------------------------------------ project

def load_project(db: Any, session: str) -> dict:
    """Project row (defaults when the tree is still empty)."""
    row = db.execute(
        "SELECT tree_version, brief_json, brief_fp, brief_version, coverage_json, updated_at "
        "FROM production_v3 WHERE session=?", (session,)).fetchone()
    if row is None:
        return {"tree_version": 0, "brief": None, "brief_fp": None, "brief_version": 0,
                "coverage": [], "updated_at": None}
    return {"tree_version": int(row[0]),
            "brief": json.loads(row[1]) if row[1] is not None else None,
            "brief_fp": row[2], "brief_version": int(row[3]),
            "coverage": json.loads(row[4]), "updated_at": int(row[5])}


def bump(db: Any, session: str, *, brief: dict | None = None, brief_fp: str | None = None,
         coverage: list | None = None, now: int | None = None) -> int:
    """Advance ``tree_version`` by exactly one (every write calls this once) and return it.

    ``brief``/``coverage`` are stored only when given (``brief`` bumps
    ``brief_version``)."""
    ts = now_s() if now is None else now
    current = load_project(db, session)
    version = current["tree_version"] + 1
    brief_json = current_brief_json = None
    if current["brief"] is not None:
        current_brief_json = encode(current["brief"], MAX_BRIEF_BYTES, "Il brief")
    brief_version = current["brief_version"]
    if brief is not None:
        brief_json = encode(brief, MAX_BRIEF_BYTES, "Il brief")
        brief_version += 1
    else:
        brief_json, brief_fp = current_brief_json, current["brief_fp"]
    coverage_json = encode(coverage if coverage is not None else current["coverage"],
                           MAX_COVERAGE_BYTES, "La copertura dei take")
    db.execute(
        """INSERT INTO production_v3(session, tree_version, brief_json, brief_fp, brief_version, coverage_json, updated_at)
           VALUES(?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(session) DO UPDATE SET tree_version=excluded.tree_version,
               brief_json=excluded.brief_json, brief_fp=excluded.brief_fp,
               brief_version=excluded.brief_version, coverage_json=excluded.coverage_json,
               updated_at=excluded.updated_at""",
        (session, version, brief_json, brief_fp, brief_version, coverage_json, ts))
    return version


# ----------------------------------------------------------------- settings

def load_settings(db: Any, session: str) -> dict:
    """Project settings merged over ``DEFAULT_SETTINGS`` (unknown stored keys are ignored)."""
    row = db.execute("SELECT settings_json FROM production_settings_v3 WHERE session=?", (session,)).fetchone()
    out = dict(DEFAULT_SETTINGS)
    if row is not None:
        stored = json.loads(row[0])
        if isinstance(stored, dict):
            out.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS
                        and type(v) is type(DEFAULT_SETTINGS[k])})
    return out


def save_settings(db: Any, session: str, settings: dict, *, now: int | None = None) -> None:
    """Store the full settings object (already validated by the caller)."""
    db.execute(
        "INSERT INTO production_settings_v3(session, settings_json, updated_at) VALUES(?, ?, ?) "
        "ON CONFLICT(session) DO UPDATE SET settings_json=excluded.settings_json, updated_at=excluded.updated_at",
        (session, encode(settings, MAX_SMALL_JSON_BYTES, "Le impostazioni"), now_s() if now is None else now))


# -------------------------------------------------------------------- nodes

def _decode_node(row: Any) -> dict:
    record = dict(zip(_NODE_COLUMNS, row))
    out = {
        "node_id": record["node_id"], "stage": record["stage"], "parent_id": record["parent_id"],
        "derived_from": record["derived_from"], "origin": record["origin"], "actor": record["actor"],
        "title": record["title"], "summary": record["summary"], "rank": int(record["rank"]),
        "recommended": bool(record["recommended"]), "status": record["status"],
        "status_version": int(record["status_version"]), "created_at": int(record["created_at"]),
        "payload": json.loads(record["payload_json"]), "payload_digest": record["payload_digest"],
        "brief_fp": record["brief_fp"], "takes_fp": record["takes_fp"],
        "answers_request_id": record["answers_request_id"], "rationale": record["rationale"],
        "tradeoffs": record["tradeoffs"], "limitations": record["limitations"],
        "metrics": json.loads(record["metrics_json"]),
        # Extra keys (not part of the frozen list, safe to ignore).
        "warnings": json.loads(record["warnings_json"]),
        "assets": json.loads(record["assets_json"]),
        "created_seq": int(record["created_seq"]),
    }
    return out


_SELECT_NODE = "SELECT " + ", ".join(_NODE_COLUMNS) + " FROM proposal_nodes_v3"


def load_node(db: Any, session: str, node_id: str) -> dict | None:
    """Return one stored node or ``None``.

    Keys: node_id, stage, parent_id, derived_from, origin, actor, title,
    summary, rank, recommended, status, status_version, created_at,
    payload (validated dict), payload_digest, brief_fp, takes_fp,
    answers_request_id, rationale, tradeoffs, limitations, metrics (dict).
    Extra keys: warnings (list), assets (sorted take ids the node depends
    on), created_seq (tree_version of the creating write).
    """
    if not isinstance(node_id, str) or not node_id or len(node_id) > 64:
        return None
    row = db.execute(_SELECT_NODE + " WHERE session=? AND node_id=?", (session, node_id)).fetchone()
    return _decode_node(row) if row else None


def load_path(db: Any, session: str, node_id: str) -> list[dict]:
    """Return the node's ancestry root→node (story first) as ``load_node`` dicts.

    Raises ``ProductionError("not_found")`` if any node is missing.
    """
    chain: list[dict] = []
    current: str | None = node_id
    while current is not None:
        node = load_node(db, session, current)
        if node is None or len(chain) >= len(STAGES):
            raise ProductionError("not_found", "Proposta non trovata.")
        chain.append(node)
        current = node["parent_id"]
    chain.reverse()
    return chain


def load_nodes(db: Any, session: str) -> list[dict]:
    """All nodes of the project in creation order (bounded by ``nodes_per_project``)."""
    rows = db.execute(_SELECT_NODE + " WHERE session=? ORDER BY created_seq, rowid LIMIT ?",
                      (session, LIMITS["nodes_per_project"]))
    return [_decode_node(row) for row in rows]


def load_index(db: Any, session: str) -> list[dict]:
    """Cheap node index in creation order (no payload): node_id, stage,
    parent_id, status, status_version, title."""
    rows = db.execute("SELECT node_id, stage, parent_id, status, status_version, title FROM proposal_nodes_v3 "
                      "WHERE session=? ORDER BY created_seq, rowid LIMIT ?",
                      (session, LIMITS["nodes_per_project"]))
    return [{"node_id": r[0], "stage": r[1], "parent_id": r[2], "status": r[3],
             "status_version": int(r[4]), "title": r[5]} for r in rows]


def count_nodes(db: Any, session: str) -> int:
    return int(db.execute("SELECT COUNT(*) FROM proposal_nodes_v3 WHERE session=?", (session,)).fetchone()[0])


def child_stats(db: Any, session: str, parent_id: str | None, stage: str) -> tuple[int, int]:
    """(number of nodes, highest rank) among nodes of ``stage`` under ``parent_id``."""
    if parent_id is None:
        row = db.execute("SELECT COUNT(*), COALESCE(MAX(rank), 0) FROM proposal_nodes_v3 "
                         "WHERE session=? AND stage=? AND parent_id IS NULL", (session, stage)).fetchone()
    else:
        row = db.execute("SELECT COUNT(*), COALESCE(MAX(rank), 0) FROM proposal_nodes_v3 "
                         "WHERE session=? AND stage=? AND parent_id=?", (session, stage, parent_id)).fetchone()
    return int(row[0]), int(row[1])


def has_children(db: Any, session: str, node_id: str) -> bool:
    return db.execute("SELECT 1 FROM proposal_nodes_v3 WHERE session=? AND parent_id=? LIMIT 1",
                      (session, node_id)).fetchone() is not None


def insert_node(db: Any, session: str, node: dict) -> None:
    """Insert one validated node. ``node`` carries every column except the JSON encodings."""
    payload_json = encode(node["payload"], LIMITS["node_payload_bytes"], "Il contenuto della proposta")
    values = {
        **{k: node[k] for k in ("node_id", "stage", "parent_id", "derived_from", "origin", "actor",
                                "answers_request_id", "title", "summary", "rationale", "tradeoffs",
                                "limitations", "rank", "brief_fp", "takes_fp", "status",
                                "status_version", "created_seq", "created_at")},
        "session": session,
        "recommended": 1 if node["recommended"] else 0,
        "payload_json": payload_json,
        "payload_digest": canonical_digest(node["payload"]),
        "metrics_json": encode(node["metrics"], MAX_SMALL_JSON_BYTES, "Le metriche"),
        "warnings_json": encode(node["warnings"], MAX_SMALL_JSON_BYTES, "Gli avvisi"),
        "assets_json": encode(sorted(node["assets"]), MAX_SMALL_JSON_BYTES, "I take della proposta"),
    }
    db.execute(f"INSERT INTO proposal_nodes_v3({', '.join(_NODE_COLUMNS)}) VALUES({', '.join('?' * len(_NODE_COLUMNS))})",
               tuple(values[c] for c in _NODE_COLUMNS))


def set_status(db: Any, session: str, node_id: str, status: str, expected_version: int) -> int:
    """Compare-and-set the status; returns the new ``status_version``."""
    if status not in NODE_STATUSES:
        raise ProductionError("invalid_argument", "Stato non valido.")
    cursor = db.execute(
        "UPDATE proposal_nodes_v3 SET status=?, status_version=status_version+1 "
        "WHERE session=? AND node_id=? AND status_version=?",
        (status, session, node_id, expected_version))
    if cursor.rowcount != 1:
        raise ProductionError("conflict", "Proposta modificata nel frattempo. Ricarica l'albero.")
    return expected_version + 1


# ------------------------------------------------------------------- events

def append_event(db: Any, session: str, seq: int, kind: str, actor: str, *,
                 node_id: str | None = None, request_id: str | None = None,
                 data: dict | None = None, now: int | None = None) -> None:
    db.execute(
        "INSERT INTO proposal_events_v3(session, seq, kind, actor, node_id, request_id, data_json, created_at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        (session, seq, kind, actor, node_id, request_id,
         encode(data or {}, MAX_EVENT_BYTES, "L'evento"), now_s() if now is None else now))


def load_events(db: Any, session: str, *, kinds: tuple[str, ...] | None = None,
                limit: int = 4000) -> list[dict]:
    """Events newest first (bounded)."""
    query = ("SELECT event_id, seq, kind, actor, node_id, request_id, data_json, created_at "
             "FROM proposal_events_v3 WHERE session=?")
    params: list[Any] = [session]
    if kinds:
        query += " AND kind IN (" + ",".join("?" * len(kinds)) + ")"
        params.extend(kinds)
    query += " ORDER BY seq DESC, event_id DESC LIMIT ?"
    params.append(limit)
    return [{"event_id": int(r[0]), "seq": int(r[1]), "kind": r[2], "actor": r[3], "node_id": r[4],
             "request_id": r[5], "data": json.loads(r[6]), "created_at": int(r[7])}
            for r in db.execute(query, params)]


# ----------------------------------------------------------------- requests

def _decode_request(row: Any) -> dict:
    record = dict(zip(_REQUEST_COLUMNS, row))
    return {
        "request_id": record["request_id"], "stage": record["stage"],
        "target_node_id": record["target_node_id"], "kind": record["kind"], "note": record["note"],
        "status": record["status"], "answered_by": json.loads(record["answered_by_json"]),
        "auto": bool(record["auto"]), "created_at": int(record["created_at"]),
        "updated_at": int(record["updated_at"]), "created_seq": int(record["created_seq"]),
    }


_SELECT_REQUEST = "SELECT " + ", ".join(_REQUEST_COLUMNS) + " FROM director_requests_v3"


def insert_request(db: Any, session: str, request: dict) -> None:
    db.execute(
        f"INSERT INTO director_requests_v3({', '.join(_REQUEST_COLUMNS)}) VALUES({', '.join('?' * len(_REQUEST_COLUMNS))})",
        (request["request_id"], session, request["stage"], request["target_node_id"], request["kind"],
         request["note"], request["status"], encode(request.get("answered_by", []), MAX_SMALL_JSON_BYTES, "Risposte"),
         1 if request.get("auto") else 0, request["created_at"], request["updated_at"], request["created_seq"]))


def load_request(db: Any, session: str, request_id: str) -> dict | None:
    if not isinstance(request_id, str) or not request_id or len(request_id) > 64:
        return None
    row = db.execute(_SELECT_REQUEST + " WHERE session=? AND request_id=?", (session, request_id)).fetchone()
    return _decode_request(row) if row else None


def load_requests(db: Any, session: str, *, status: str | None = None, closed_limit: int = 50) -> list[dict]:
    """Open requests (oldest first, bounded) followed by the newest ``closed_limit`` closed ones."""
    open_limit = LIMITS["open_requests_per_project"]
    out: list[dict] = []
    if status in (None, "open"):
        out += [_decode_request(r) for r in db.execute(
            _SELECT_REQUEST + " WHERE session=? AND status='open' ORDER BY created_seq, created_at, request_id LIMIT ?",
            (session, open_limit))]
    if status != "open":
        statuses = ("answered", "cancelled") if status is None else (status,)
        out += [_decode_request(r) for r in db.execute(
            _SELECT_REQUEST + " WHERE session=? AND status IN (" + ",".join("?" * len(statuses)) + ")"
            " ORDER BY updated_at DESC, created_seq DESC LIMIT ?",
            (session, *statuses, closed_limit))]
    return out


def count_open_requests(db: Any, session: str) -> int:
    return int(db.execute("SELECT COUNT(*) FROM director_requests_v3 WHERE session=? AND status='open'",
                          (session,)).fetchone()[0])


def find_open_request(db: Any, session: str, stage: str, target_node_id: str | None,
                      kind: str = "proposals") -> dict | None:
    if target_node_id is None:
        row = db.execute(_SELECT_REQUEST + " WHERE session=? AND status='open' AND stage=? AND kind=? "
                         "AND target_node_id IS NULL LIMIT 1", (session, stage, kind)).fetchone()
    else:
        row = db.execute(_SELECT_REQUEST + " WHERE session=? AND status='open' AND stage=? AND kind=? "
                         "AND target_node_id=? LIMIT 1", (session, stage, kind, target_node_id)).fetchone()
    return _decode_request(row) if row else None


def update_request(db: Any, session: str, request_id: str, *, status: str, answered_by: list[str],
                   expected_status: str, now: int | None = None) -> None:
    cursor = db.execute(
        "UPDATE director_requests_v3 SET status=?, answered_by_json=?, updated_at=? "
        "WHERE session=? AND request_id=? AND status=?",
        (status, encode(answered_by[-MAX_ANSWERED_BY:], MAX_SMALL_JSON_BYTES, "Risposte"),
         now_s() if now is None else now, session, request_id, expected_status))
    if cursor.rowcount != 1:
        raise ProductionError("conflict", "Richiesta modificata nel frattempo. Ricarica le richieste.")
