"""Composition of a path into a candidate v11 tape, render queue, compare, readiness and media.

Owned by track B (render). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.
"""
from __future__ import annotations

from typing import Any

from .production_contract import not_implemented


def compose_tape(studio: Any, lib: Any, session: str, path_nodes: list[dict]) -> tuple[Any, str]:
    """Compose ``path_nodes`` (root→node, ``load_node`` dicts) into an
    in-memory ProjectTape through the v11 reducer. Returns
    ``(tape, composed_digest)``. Never saves or mutates a stored tape."""
    raise not_implemented("compose_tape")


def queue_summary(studio: Any, session: str) -> dict:
    """Queue shape for TreeProjection.queue (bounded, this session only)."""
    return {"active": None, "queued": [], "recent": []}


def preview_states(studio: Any, lib: Any, session: str, node_ids: list[str]) -> dict:
    """Map node_id -> PreviewState for TreeProjection nodes (cheap, no render)."""
    return {node_id: {"status": "none"} for node_id in node_ids}


def compare(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("compare")


def render(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("render")


def get_queue(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_queue")


def cancel_render(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("cancel_render")


def get_readiness(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_readiness")


def media_target(studio: Any, args: dict, access: Any = None) -> tuple:
    """Return ``(path, mime, download_name_or_None)`` for ``GET /api/v3/media``."""
    raise not_implemented("media")
