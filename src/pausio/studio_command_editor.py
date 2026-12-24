"""Human Studio command batches: descriptors, dry run ("Verifica") and apply.

The creator authors a batch of typed v11 commands in Studio's collapsed
advanced editor. ``build`` is what the existing ``command-batch`` mutation
applies; ``dry_run`` runs ``montage_batch.validate_batch`` (the same
``build_candidate`` loop and canonical ``SessionStudio.edit_tape`` reducer
used by MCP stage/apply/validate) and ``montage_batch.report`` on an
in-memory candidate. A dry run never writes SQLite, stages a proposal,
renders, touches undo history, consumes Director budgets or clears consent.

Authority differs from an MCP grant only in scope: the local creator owns
every take, composition asset and text of the session. The command set is the
same v11 allowlist the agent uses, and final approval stays its own explicit
"Conferma montaggio" action (never part of a batch).
"""
from __future__ import annotations

from . import composition_assets, montage_batch
from .media_library import LibraryError
from .montage_access import MONTAGE_EDIT_TYPES
from .project_commands import multi_output_clips

# Same typed commands as the agent allowlist; timeline.approve is excluded on
# purpose (explicit human button), as for agents.
HUMAN_BATCH_TYPES = MONTAGE_EDIT_TYPES


class HumanAccess:
    """Creator authority over one session, shaped like the agent access object."""

    director = None

    def __init__(self, lib, session):
        self.session = session
        self.text = True
        self._lib = lib
        self.composition = frozenset(row["sha256"] for row in composition_assets.catalog(lib, session))

    def check(self, asset):
        self._lib._asset(self.session, asset)  # LibraryError unless a take of this session


def _check_tape(access, tape):
    for clip in tape.view.clips:
        access.check(clip["source"]["sha256"])
    for entry in tape.view.source_captions:
        access.check(entry["sha256"])


def _duration(tape):
    clips = multi_output_clips(tape)
    return clips[-1]["output_end_ms"] if clips else 0


def build(studio, lib, session, base, commands):
    """Candidate for ``command-batch``; caller owns transaction and revision check."""
    montage_batch.check_batch_shape(commands)
    return montage_batch.build_candidate(HumanAccess(lib, session), studio, lib, base, commands,
                                         allowed=HUMAN_BATCH_TYPES, check_tape=_check_tape, actor="human")


def dry_run(studio, body):
    """Read-only twin of ``command-batch`` for the current session/variant/revision.

    SP-04: ``recipe`` instead of ``commands`` expands a scene recipe into
    existing typed commands first; the result carries ``recipe`` (commands,
    layers, geometry, issues) and those commands go through the same checks.
    """
    keys, commands = montage_batch.request_commands(body, ("session", "variant", "revision"))
    studio._keys(body, keys)
    if commands is not None:
        montage_batch.check_batch_shape(commands)
    with studio.library() as lib:
        base = studio._tape(lib, body["session"], body["variant"])
        if type(body["revision"]) is not int or body["revision"] != base.revision:
            raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
        access = HumanAccess(lib, body["session"])
        recipe = None
        if commands is None:
            recipe = montage_batch.plan_recipe(body["recipe"], base, composition_assets.catalog(lib, body["session"]),
                                               face=montage_batch.recipe_face(lib, body["session"], base))
            commands = recipe["commands"]
        if commands:
            candidate, errors, collection = montage_batch.validate_batch(
                access, studio, lib, base, commands, allowed=HUMAN_BATCH_TYPES, check_tape=_check_tape, actor="human")
        else:
            candidate, errors, collection = None, [], "none"
        result = {"ok": not errors, "persisted": False, "variant": body["variant"], "revision": base.revision,
                  "commands": len(commands), "errors": errors, "error_collection": collection,
                  "before_duration_ms": _duration(base),
                  "write_blockers": ["job_running"] if studio.job.get("status") == "running" else [],
                  "resets_approval": bool(base.view.approved and candidate is not None),
                  "mode": "human"}
        if candidate is not None:
            result.update(montage_batch.report(access, lib, base, candidate, duration=_duration))
        else:
            result.update({k: None for k in montage_batch.REPORT_KEYS})
        return montage_batch.merge_recipe(result, recipe) if recipe is not None else result


def descriptors(studio, body):
    """The MCP ``pausio_get_capabilities`` descriptors, unpaged, for the Studio form."""
    from . import montage_command_catalog as catalog
    studio._keys(body, ())
    return {"protocol_version": catalog.CAPABILITIES_PROTOCOL,
            "batch": {"max_commands": montage_batch.MAX_BATCH_EDITS, "max_bytes": montage_batch.MAX_BATCH_BYTES,
                      "atomic": True},
            "clocks": catalog.discovery_summary()["clocks"],
            "descriptors": [catalog.descriptor(kind) for kind in catalog.COMMAND_TYPES
                            if kind in HUMAN_BATCH_TYPES]}
