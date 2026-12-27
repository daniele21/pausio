"""SQLite persistence store for sequential editorial workflow v2.

Uses the existing private ``MediaLibrary`` SQLite connection (respecting
0600/0700 permissions and ``ON DELETE CASCADE`` from ``assemblies``).
"""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from .media_library import LibraryError

MAX_BRIEF_BYTES = 16 * 1024
MAX_ANALYSIS_BYTES = 64 * 1024
MAX_SELECTION_BYTES = 32 * 1024


class ConflictError(LibraryError):
    """Raised when an optimistic concurrency workflow version check fails."""


def ensure_tables(db: sqlite3.Connection) -> None:
    """Create editorial workflow v2 tables if they do not already exist."""
    db.execute("""CREATE TABLE IF NOT EXISTS sound_profile_v1 (
        session TEXT NOT NULL, variant TEXT NOT NULL, version INTEGER NOT NULL,
        settings TEXT NOT NULL, PRIMARY KEY(session,variant),
        FOREIGN KEY(session,variant) REFERENCES assemblies(session_id,variant) ON DELETE CASCADE
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS editorial_outro_v1 (
        session TEXT NOT NULL, variant TEXT NOT NULL, profile_id TEXT NOT NULL,
        template TEXT NOT NULL CHECK(template IN ('A','B','off')),
        PRIMARY KEY(session, variant, profile_id),
        FOREIGN KEY(session, variant) REFERENCES assemblies(session_id, variant) ON DELETE CASCADE
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS editorial_brand_v2 (
        session TEXT NOT NULL, variant TEXT NOT NULL, profile_id TEXT NOT NULL,
        PRIMARY KEY(session, variant),
        FOREIGN KEY(session, variant) REFERENCES assemblies(session_id, variant) ON DELETE CASCADE
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS custom_brand_profiles (
        profile_id TEXT PRIMARY KEY,
        label TEXT NOT NULL,
        intent TEXT NOT NULL,
        base_profile_id TEXT,
        tokens_json TEXT NOT NULL,
        updated_at INTEGER NOT NULL
    )""")
    db.execute(
        """CREATE TABLE IF NOT EXISTS editorial_workflow_v2 (
            session TEXT NOT NULL,
            variant TEXT NOT NULL,
            workflow_version INTEGER NOT NULL,
            brief_json TEXT,
            brief_fp TEXT,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY(session, variant),
            FOREIGN KEY(session, variant) REFERENCES assemblies(session_id, variant) ON DELETE CASCADE
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS editorial_analyses_v2 (
            analysis_id TEXT PRIMARY KEY,
            session TEXT NOT NULL,
            variant TEXT NOT NULL,
            phase TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            actor TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            FOREIGN KEY(session, variant) REFERENCES assemblies(session_id, variant) ON DELETE CASCADE
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS editorial_selections_v2 (
            selection_id TEXT PRIMARY KEY,
            session TEXT NOT NULL,
            variant TEXT NOT NULL,
            phase TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            actor TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            FOREIGN KEY(session, variant) REFERENCES assemblies(session_id, variant) ON DELETE CASCADE
        )"""
    )
    db.execute(
        """CREATE INDEX IF NOT EXISTS idx_editorial_analyses_v2_pair
           ON editorial_analyses_v2(session, variant, version DESC)"""
    )
    db.execute(
        """CREATE INDEX IF NOT EXISTS idx_editorial_selections_v2_pair
           ON editorial_selections_v2(session, variant, version DESC)"""
    )


def _current_version(db: sqlite3.Connection, session: str, variant: str) -> int:
    row = db.execute(
        "SELECT workflow_version FROM editorial_workflow_v2 WHERE session=? AND variant=?",
        (session, variant),
    ).fetchone()
    return int(row[0]) if row else 0


def _require_expected_version(db: sqlite3.Connection, session: str, variant: str, expected_version: int) -> int:
    current = _current_version(db, session, variant)
    if type(expected_version) is not int or expected_version != current:
        raise ConflictError("Versione del workflow superata. Rileggi lo stato.")
    return current


def _bump_workflow_row(
    db: sqlite3.Connection,
    session: str,
    variant: str,
    new_version: int,
    now: int,
    *,
    brief_json: str | None = None,
    brief_fp: str | None = None,
    update_brief: bool = False,
) -> None:
    if update_brief:
        db.execute(
            """INSERT INTO editorial_workflow_v2(session, variant, workflow_version, brief_json, brief_fp, updated_at)
               VALUES(?, ?, ?, ?, ?, ?)
               ON CONFLICT(session, variant) DO UPDATE SET
                   workflow_version=excluded.workflow_version,
                   brief_json=excluded.brief_json,
                   brief_fp=excluded.brief_fp,
                   updated_at=excluded.updated_at""",
            (session, variant, new_version, brief_json, brief_fp, now),
        )
    else:
        db.execute(
            """INSERT INTO editorial_workflow_v2(session, variant, workflow_version, brief_json, brief_fp, updated_at)
               VALUES(?, ?, ?, NULL, NULL, ?)
               ON CONFLICT(session, variant) DO UPDATE SET
                   workflow_version=excluded.workflow_version,
                   updated_at=excluded.updated_at""",
            (session, variant, new_version, now),
        )


def _encode_bounded(data: Any, max_bytes: int, label: str) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > max_bytes:
        raise LibraryError(f"{label} supera la dimensione massima consentita ({max_bytes} byte).")
    return raw


def _decode_analysis_row(row: Any) -> dict[str, Any]:
    record = json.loads(row[5])
    record["analysis_id"] = row[0]
    record["phase"] = row[3]
    record["version"] = int(row[4])
    record["actor"] = row[6]
    record["created_at"] = int(row[7])
    return record


def _decode_selection_row(row: Any) -> dict[str, Any]:
    record = json.loads(row[5])
    record["selection_id"] = row[0]
    record["phase"] = row[3]
    record["version"] = int(row[4])
    record["actor"] = row[6]
    record["created_at"] = int(row[7])
    return record


def load_raw(db: sqlite3.Connection, session: str, variant: str) -> dict[str, Any]:
    """Load raw workflow v2 state for ``(session, variant)``, newest first."""
    ensure_tables(db)
    meta_row = db.execute(
        """SELECT workflow_version, brief_json, brief_fp, updated_at
           FROM editorial_workflow_v2 WHERE session=? AND variant=?""",
        (session, variant),
    ).fetchone()
    if meta_row:
        workflow_version = int(meta_row[0])
        brief = json.loads(meta_row[1]) if meta_row[1] is not None else None
        brief_fp = meta_row[2]
        updated_at = int(meta_row[3])
    else:
        workflow_version = 0
        brief = None
        brief_fp = None
        updated_at = None

    analysis_rows = db.execute(
        """SELECT analysis_id, session, variant, phase, version, payload_json, actor, created_at
           FROM editorial_analyses_v2
           WHERE session=? AND variant=?
           ORDER BY version DESC, created_at DESC""",
        (session, variant),
    ).fetchall()
    selection_rows = db.execute(
        """SELECT selection_id, session, variant, phase, version, payload_json, actor, created_at
           FROM editorial_selections_v2
           WHERE session=? AND variant=?
           ORDER BY version DESC, created_at DESC""",
        (session, variant),
    ).fetchall()

    return {
        "workflow_version": workflow_version,
        "brief": brief,
        "brief_fp": brief_fp,
        "updated_at": updated_at,
        "analyses": [_decode_analysis_row(row) for row in analysis_rows],
        "selections": [_decode_selection_row(row) for row in selection_rows],
    }


def list_custom_brands(db: sqlite3.Connection) -> list[dict[str, Any]]:
    ensure_tables(db)
    rows = db.execute(
        "SELECT profile_id, label, intent, base_profile_id, tokens_json, updated_at "
        "FROM custom_brand_profiles ORDER BY updated_at DESC, label"
    ).fetchall()
    return [
        {
            "profile_id": r[0],
            "version": 1,
            "label": r[1],
            "intent": r[2],
            "base_profile_id": r[3],
            "tokens": json.loads(r[4]),
            "custom": True,
            "updated_at": r[5],
        }
        for r in rows
    ]


def get_custom_brand(db: sqlite3.Connection, profile_id: str) -> dict[str, Any] | None:
    ensure_tables(db)
    row = db.execute(
        "SELECT profile_id, label, intent, base_profile_id, tokens_json, updated_at "
        "FROM custom_brand_profiles WHERE profile_id=?",
        (profile_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "profile_id": row[0],
        "version": 1,
        "label": row[1],
        "intent": row[2],
        "base_profile_id": row[3],
        "tokens": json.loads(row[4]),
        "custom": True,
        "updated_at": row[5],
    }


def upsert_custom_brand(
    db: sqlite3.Connection,
    profile_id: str,
    label: str,
    intent: str,
    base_profile_id: str | None,
    tokens: dict[str, Any],
) -> dict[str, Any]:
    ensure_tables(db)
    now = int(time.time())
    db.execute(
        "INSERT OR REPLACE INTO custom_brand_profiles "
        "(profile_id, label, intent, base_profile_id, tokens_json, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (profile_id, label, intent, base_profile_id, json.dumps(tokens, ensure_ascii=False), now),
    )
    return {
        "profile_id": profile_id,
        "version": 1,
        "label": label,
        "intent": intent,
        "base_profile_id": base_profile_id,
        "tokens": tokens,
        "custom": True,
        "updated_at": now,
    }


def delete_custom_brand(db: sqlite3.Connection, profile_id: str) -> bool:
    ensure_tables(db)
    cur = db.execute("DELETE FROM custom_brand_profiles WHERE profile_id=?", (profile_id,))
    return cur.rowcount > 0


def save_brief(
    db: sqlite3.Connection,
    session: str,
    variant: str,
    *,
    expected_version: int,
    brief: dict[str, Any],
    brief_fp: str,
    now: int | None = None,
) -> int:
    """Persist the editorial brief with optimistic concurrency check."""
    ensure_tables(db)
    current = _require_expected_version(db, session, variant, expected_version)
    brief_json = _encode_bounded(brief, MAX_BRIEF_BYTES, "Il brief editoriale")
    new_version = current + 1
    ts = int(time.time()) if now is None else int(now)
    _bump_workflow_row(
        db,
        session,
        variant,
        new_version,
        ts,
        brief_json=brief_json,
        brief_fp=brief_fp,
        update_brief=True,
    )
    return new_version


def save_analysis(
    db: sqlite3.Connection,
    session: str,
    variant: str,
    *,
    expected_version: int,
    analysis_id: str,
    phase: str,
    payload: dict[str, Any],
    actor: str,
    brief_fp: str | None,
    takes_fp: str,
    parent_selection_id: str | None = None,
    now: int | None = None,
) -> dict[str, Any]:
    """Persist a validated phase analysis and advance ``workflow_version``."""
    ensure_tables(db)
    current = _require_expected_version(db, session, variant, expected_version)
    new_version = current + 1
    ts = int(time.time()) if now is None else int(now)
    record = dict(payload)
    record["analysis_id"] = analysis_id
    record["phase"] = phase
    record["version"] = new_version
    record["actor"] = actor
    record["created_at"] = ts
    record["brief_fingerprint"] = brief_fp
    record["takes_fingerprint"] = takes_fp
    record["parent_selection_id"] = parent_selection_id
    encoded = _encode_bounded(record, MAX_ANALYSIS_BYTES, "L'analisi editoriale")
    _bump_workflow_row(db, session, variant, new_version, ts, update_brief=False)
    db.execute(
        """INSERT INTO editorial_analyses_v2(
               analysis_id, session, variant, phase, version, payload_json, actor, created_at
           ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
        (analysis_id, session, variant, phase, new_version, encoded, actor, ts),
    )
    return record


def save_selection(
    db: sqlite3.Connection,
    session: str,
    variant: str,
    *,
    expected_version: int,
    selection_id: str,
    phase: str,
    payload: dict[str, Any],
    actor: str,
    analysis_id: str,
    brief_fp: str | None,
    takes_fp: str,
    parent_selection_id: str | None = None,
    now: int | None = None,
) -> dict[str, Any]:
    """Persist a validated phase selection and advance ``workflow_version``."""
    ensure_tables(db)
    current = _require_expected_version(db, session, variant, expected_version)
    new_version = current + 1
    ts = int(time.time()) if now is None else int(now)
    record = dict(payload)
    record["selection_id"] = selection_id
    record["phase"] = phase
    record["version"] = new_version
    record["actor"] = actor
    record["created_at"] = ts
    record["analysis_id"] = analysis_id
    record["brief_fingerprint"] = brief_fp
    record["takes_fingerprint"] = takes_fp
    record["parent_selection_id"] = parent_selection_id
    encoded = _encode_bounded(record, MAX_SELECTION_BYTES, "La selezione editoriale")
    _bump_workflow_row(db, session, variant, new_version, ts, update_brief=False)
    db.execute(
        """INSERT INTO editorial_selections_v2(
               selection_id, session, variant, phase, version, payload_json, actor, created_at
           ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
        (selection_id, session, variant, phase, new_version, encoded, actor, ts),
    )
    return record


def get_analysis(
    db: sqlite3.Connection,
    session: str,
    variant: str,
    analysis_id: str,
) -> dict[str, Any] | None:
    """Fetch a single analysis record bound to ``(session, variant)``."""
    ensure_tables(db)
    row = db.execute(
        """SELECT analysis_id, session, variant, phase, version, payload_json, actor, created_at
           FROM editorial_analyses_v2
           WHERE session=? AND variant=? AND analysis_id=?""",
        (session, variant, analysis_id),
    ).fetchone()
    return _decode_analysis_row(row) if row else None


def get_selection(
    db: sqlite3.Connection,
    session: str,
    variant: str,
    selection_id: str,
) -> dict[str, Any] | None:
    """Fetch a single selection record bound to ``(session, variant)``."""
    ensure_tables(db)
    row = db.execute(
        """SELECT selection_id, session, variant, phase, version, payload_json, actor, created_at
           FROM editorial_selections_v2
           WHERE session=? AND variant=? AND selection_id=?""",
        (session, variant, selection_id),
    ).fetchone()
    return _decode_selection_row(row) if row else None


def read_legacy_v1(db: sqlite3.Connection, session: str, variant: str) -> dict[str, Any]:
    """Read legacy ``editorial_v1`` notes summary without modifying or promoting them."""
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='editorial_v1'"
    ).fetchone()
    if not exists:
        return {"present": False, "version": 0, "steps": [], "resume": ""}
    rows = db.execute(
        "SELECT version, entry FROM editorial_v1 WHERE session=? AND variant=? ORDER BY version DESC",
        (session, variant),
    ).fetchall()
    if not rows:
        return {"present": False, "version": 0, "steps": [], "resume": ""}
    latest_version = int(rows[0][0])
    steps: list[str] = []
    seen: set[str] = set()
    resume = ""
    for _, raw in rows:
        try:
            item = json.loads(raw)
        except (TypeError, ValueError):
            continue
        step = item.get("step") if isinstance(item, dict) else None
        if isinstance(step, str) and step:
            if not resume:
                resume = step
            if step not in seen:
                seen.add(step)
                steps.append(step)
    return {
        "present": True,
        "version": latest_version,
        "steps": steps,
        "resume": resume,
    }
