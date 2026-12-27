"""Application service for the v3 proposal tree, shared by Studio HTTP and MCP.

Frozen M0 interface: see docs/PRODUCTION_TREE_API.md §1. Every function has
the shape ``fn(studio, args, access=None) -> dict`` and raises
``production_contract.ProductionError``. ``access=None`` is local Studio (the
author); otherwise ``access`` is the project-scoped Director grant resolved by
``production_access.py`` and ``args`` carries ``scope`` instead of
``session``.

Track B (backend core) owns the implementation. Until then each function
raises ``not_implemented`` so routes and tools can be wired and tested.
"""
from __future__ import annotations

from typing import Any

from .production_contract import ProductionError, not_implemented

# Functions that only a local Studio author may call (never through MCP).
HUMAN_ONLY = frozenset({"undo", "create_request", "cancel_request", "approve_finals", "create_project"})


def _human_only(name: str, access: Any) -> None:
    if access is not None and name in HUMAN_ONLY:
        raise ProductionError("forbidden", "Questa azione è riservata all'autore in Studio.")


def list_projects(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("list_projects")


def create_project(studio: Any, args: dict, access: Any = None) -> dict:
    _human_only("create_project", access)
    raise not_implemented("create_project")


def get_tree(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_tree")


def get_node(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_node")


def save_brief(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("save_brief")


def propose(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("propose")


def derive(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("derive")


def set_status(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("set_status")


def undo(studio: Any, args: dict, access: Any = None) -> dict:
    _human_only("undo", access)
    raise not_implemented("undo")


def compare(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("compare")


def render(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("render")


def get_queue(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_queue")


def cancel_render(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("cancel_render")


def get_evidence(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_evidence")


def get_readiness(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_readiness")


def list_requests(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("list_requests")


def create_request(studio: Any, args: dict, access: Any = None) -> dict:
    _human_only("create_request", access)
    raise not_implemented("create_request")


def cancel_request(studio: Any, args: dict, access: Any = None) -> dict:
    _human_only("cancel_request", access)
    raise not_implemented("cancel_request")


def approve_finals(studio: Any, args: dict, access: Any = None) -> dict:
    _human_only("approve_finals", access)
    raise not_implemented("approve_finals")


def export_finals(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("export_finals")


def media_target(studio: Any, args: dict, access: Any = None) -> tuple:
    """Return ``(path, mime, download_name_or_None)`` for ``GET /api/v3/media``.

    Never returns a path outside the private workspace; never used by MCP.
    """
    raise not_implemented("media")
