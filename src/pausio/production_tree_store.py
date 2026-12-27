"""SQLite persistence for the v3 proposal tree (private MediaLibrary DB).

Owned by track A (data). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.
"""
from __future__ import annotations

from typing import Any

from .production_contract import not_implemented


def ensure_tables(db: Any) -> None:
    """Create v3 tables if missing (idempotent)."""
    raise not_implemented("production_tree_store.ensure_tables")


def load_node(db: Any, session: str, node_id: str) -> dict | None:
    """Return one stored node or ``None``.

    Keys: node_id, stage, parent_id, derived_from, origin, actor, title,
    summary, rank, recommended, status, status_version, created_at,
    payload (validated dict), payload_digest, brief_fp, takes_fp,
    answers_request_id, rationale, tradeoffs, limitations, metrics (dict).
    """
    raise not_implemented("production_tree_store.load_node")


def load_path(db: Any, session: str, node_id: str) -> list[dict]:
    """Return the node's ancestry root→node (story first) as ``load_node`` dicts.

    Raises ``ProductionError("not_found")`` if any node is missing.
    """
    raise not_implemented("production_tree_store.load_path")
