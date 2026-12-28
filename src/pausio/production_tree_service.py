"""Application service façade for the v3 proposal tree (HTTP and MCP share it).

Frozen M0 interface: docs/PRODUCTION_TREE_API.md §1. Every public function has
the shape ``fn(studio, args, access=None) -> dict`` and raises
``production_contract.ProductionError``. ``access=None`` is the local Studio
author; otherwise ``access`` is the project-scoped Director grant already
validated by ``production_access.py`` (``args["session"] == access.session``).

This file only delegates. Each track implements its functions in the module
it owns, so parallel tracks never edit the same file:

- track A (data):     ``production_tree_ops``  — projects, tree, nodes, brief,
                       settings, take preparation (``production_prepare``),
                       propose, derive, status, undo, requests
- track B (render):   ``production_render``    — compare, render, queue,
                       readiness, media; ``production_finals`` — approve, export
- track C (evidence): ``production_evidence``  — get_evidence
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

from .production_contract import ProductionError

# Functions that only a local Studio author may call (never through MCP).
HUMAN_ONLY = frozenset({"undo", "create_request", "cancel_request", "approve_finals", "create_project",
                        "save_settings"})

OWNERS = {
    "list_projects": "production_tree_ops",
    "create_project": "production_tree_ops",
    "get_tree": "production_tree_ops",
    "get_node": "production_tree_ops",
    "save_brief": "production_tree_ops",
    "propose": "production_tree_ops",
    "derive": "production_tree_ops",
    "set_status": "production_tree_ops",
    "undo": "production_tree_ops",
    "list_requests": "production_tree_ops",
    "create_request": "production_tree_ops",
    "cancel_request": "production_tree_ops",
    "save_settings": "production_tree_ops",
    "prepare_takes": "production_tree_ops",
    "compare": "production_render",
    "render": "production_render",
    "get_queue": "production_render",
    "cancel_render": "production_render",
    "get_readiness": "production_render",
    "media_target": "production_render",
    "approve_finals": "production_finals",
    "export_finals": "production_finals",
    "get_evidence": "production_evidence",
}


def _call(name: str, studio: Any, args: dict, access: Any) -> Any:
    if access is not None and name in HUMAN_ONLY:
        raise ProductionError("forbidden", "Questa azione è riservata all'autore in Studio.")
    if not isinstance(args, dict):
        raise ProductionError("invalid_argument", "È richiesto un oggetto JSON.")
    module = import_module(f".{OWNERS[name]}", __package__)
    return getattr(module, name)(studio, args, access)


def _make(name: str):
    def fn(studio: Any, args: dict, access: Any = None) -> Any:
        return _call(name, studio, args, access)
    fn.__name__ = name
    fn.__qualname__ = name
    fn.__doc__ = f"Delegates to {OWNERS[name]}.{name} (see docs/PRODUCTION_TREE_API.md)."
    return fn


for _name in OWNERS:
    globals()[_name] = _make(_name)
del _name
