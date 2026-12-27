"""Read-only evidence for the Director to build proposals (cut/look/sound). Never creates proposals.

Owned by track C (evidence). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.
"""
from __future__ import annotations

from typing import Any

from .production_contract import not_implemented


def get_evidence(studio: Any, args: dict, access: Any = None) -> dict:
    raise not_implemented("get_evidence")
