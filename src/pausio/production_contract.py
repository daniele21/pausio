"""Frozen contract constants for the v3 proposal tree (production tree).

Single Python source of truth for enums, stage order and technical bounds.
``schemas/pausio-production-tree-v3.schema.json`` and
``studio_web/src/studio/api/v3.ts`` mirror these values; the parity test in
``tests/test_production_contract.py`` fails when they drift.

No I/O, no FFmpeg, no UI. See docs/PRODUCTION_TREE_API.md.
"""
from __future__ import annotations

SCHEMA_VERSION = 3

# Stage order: every node's parent belongs to the previous stage.
STAGES = ("story", "cut", "look", "sound")
PARENT_STAGE = {"story": None, "cut": "story", "look": "cut", "sound": "look"}
CHILD_STAGE = {"story": "cut", "cut": "look", "look": "sound", "sound": None}
LEAF_STAGE = "sound"

# UI step identifiers (Girato and Esporta are steps, not node stages).
STEPS = ("takes", "story", "cut", "look", "sound", "export")

NODE_STATUSES = ("proposed", "kept", "discarded")
# Who authored a node. Pausio itself never authors proposals.
NODE_ORIGINS = ("director", "author", "migrated")
# Which client performed the write (assigned server-side, never trusted).
ACTORS = ("mcp", "studio")

REQUEST_KINDS = ("proposals", "variant")
REQUEST_STATUSES = ("open", "answered", "cancelled")

COVERAGE_STATUSES = ("included", "excluded", "missing_transcript", "unusable")
EDGE_STATUSES = ("ok", "tight", "clipped", "unknown")
WARNING_SEVERITIES = ("error", "warning")

RENDER_KINDS = ("excerpt", "preview")          # what render() accepts
QUEUE_KINDS = ("excerpt", "preview", "export")  # RenderItem.kind (export is started via export_finals)
JOB_STATUSES = ("none", "queued", "running", "ready", "failed", "cancelled")
EXPORT_STARTERS = ("author", "director")

DERIVE_KINDS = ("cut_range", "restore_cut", "speed", "caption_text", "commands", "brand")
NODE_SECTIONS = (
    "text", "words", "clips", "cuts", "joins", "beats", "events",
    "timeline", "metrics", "evidence", "preview",
)
EVIDENCE_KINDS = ("cut", "look", "sound")
# Take preparations run by prepare_takes, in this order (library job kinds
# ``proxy``/``transcript``/``audio-qc``; the contract uses ``audio_qc`` like
# ``Take.prepared``).
PREPARE_KINDS = ("proxy", "transcript", "audio_qc")

# Project settings (TreeProjection.settings) and their defaults.
DEFAULT_SETTINGS = {"auto_requests": True}

# TreeProjection fields that change without bumping tree_version; the
# get_tree(since_version) "unchanged" body carries them (UnchangedTree).
VOLATILE_FIELDS = ("takes", "queue", "director", "finals", "preparation")

ERROR_CODES = (
    "invalid_argument",   # 400 malformed request or unknown field
    "validation",         # 400 payload violates a domain rule; see details[]
    "stage_order",        # 400 parent missing, wrong stage or not kept
    "not_found",          # 404 unknown project/node/request/final
    "forbidden",          # 403 grant/scope/human-only gate
    "stale_version",      # 409 expected version no longer current; see latest
    "conflict",           # 409 concurrent change or digest mismatch
    "busy",               # 409 queue full or exclusive job running
    "rate_limited",       # 429 per-grant/per-minute budget exhausted; retry later
    "not_implemented",    # 501 contract defined, implementation pending
    "internal",           # 500 unexpected server failure (details never leak paths)
)
ERROR_HTTP_STATUS = {
    "invalid_argument": 400,
    "validation": 400,
    "stage_order": 400,
    "not_found": 404,
    "forbidden": 403,
    "stale_version": 409,
    "conflict": 409,
    "busy": 409,
    "rate_limited": 429,
    "not_implemented": 501,
    "internal": 500,
}

# Technical abuse bounds only. There is deliberately no product cap on how many
# proposals exist or are kept (owner decision 1); these limits protect memory,
# disk and the local render worker.
LIMITS = {
    "proposals_per_call": 16,
    "nodes_per_project": 2000,
    "node_payload_bytes": 64 * 1024,
    # The v11 renderer opens one decoder per clip (media.py, MAX_MULTI_CLIPS=24);
    # raising this needs batched pre-concat first (backlog), not a bigger number.
    "clips_per_node": 24,
    "commands_per_node": 48,
    "title_chars": 120,
    "summary_chars": 240,
    "rationale_chars": 1000,
    "note_chars": 1000,
    "open_requests_per_project": 200,
    "render_nodes_per_call": 8,
    "render_queue_length": 32,
    "status_changes_per_call": 64,
    "derive_nodes_per_call": 16,
    "finals_per_call": 32,
    "prepare_takes_per_call": 32,
    "excerpt_min_ms": 500,
    "excerpt_max_ms": 8000,
}


class ProductionError(ValueError):
    """Structured v3 error shared by HTTP and MCP adapters.

    ``code`` is one of ``ERROR_CODES``. ``details`` is a bounded list of
    ``{"index": int|None, "field": str, "message": str}``; ``latest`` may carry
    the current version(s) after a ``stale_version``/``conflict``.
    """

    def __init__(self, code: str, message: str, *, details: list | None = None,
                 latest: dict | None = None) -> None:
        if code not in ERROR_HTTP_STATUS:
            raise AssertionError(f"unknown production error code {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = list(details or [])[:32]
        self.latest = latest

    @property
    def http_status(self) -> int:
        return ERROR_HTTP_STATUS[self.code]

    def to_dict(self) -> dict:
        out: dict = {"error": self.message, "code": self.code}
        if self.details:
            out["details"] = self.details
        if self.latest is not None:
            out["latest"] = self.latest
        return out


def not_implemented(feature: str) -> ProductionError:
    return ProductionError("not_implemented", f"{feature}: non ancora disponibile nel v3.")
