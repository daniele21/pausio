"""Final videos (leaf paths): projection, human approval and export (author or Director).

Owned by track B (render). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.
"""
from __future__ import annotations

from typing import Any

from .production_contract import not_implemented


def list_finals(studio: Any, lib: Any, session: str, nodes_by_id: dict) -> list[dict]:
    """FinalVideo list for TreeProjection.finals (no render, bounded)."""
    return []


def approve_finals(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("approve_finals")


def export_finals(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("export_finals")
