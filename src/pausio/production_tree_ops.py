"""v3 tree operations: projects, tree projection, nodes, brief, propose, derive, status, undo, requests.

Owned by track A (data). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.
"""
from __future__ import annotations

from typing import Any

from .production_contract import not_implemented


def list_projects(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("list_projects")


def create_project(studio: Any, args: dict, access: Any = None) -> dict:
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
    raise not_implemented("undo")


def list_requests(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("list_requests")


def create_request(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("create_request")


def cancel_request(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("cancel_request")
