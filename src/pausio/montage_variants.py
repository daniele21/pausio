"""List, create and duplicate multi-take variants (one service for Studio and MCP).

A variant is one ``assemblies`` row holding a v11 ProjectTape. Creating and
duplicating never touch source media, renders or other variants. A duplicate
is always a new unapproved draft: ``timeline.approve`` events are dropped, so
final approval stays a human Studio action on every copy.

Agent-created variants join the active full AI Director grant (see
``SessionAccess.variants``); human-created variants still need a Studio grant.
Call with the Studio mutation lock held and inside ``lib._write()`` for writes.
"""
from __future__ import annotations

import json
import sqlite3

from .media_library import LibraryError, _id
from .project_commands import MULTI_SOURCE_MEDIA, ProjectTape, multi_output_clips

MAX_VARIANTS = 100
HISTORY_MODES = ("full", "active")
# What a duplicate never carries over; reported so a client cannot assume it.
NOT_COPIED = ("renders", "preview_ranges", "experiment_log", "editorial_workflow_v2", "approval")
_VARIANT_OPS = ("pausio_list_variants", "pausio_create_variant", "pausio_duplicate_variant")
VARIANT_OPERATIONS = frozenset(_VARIANT_OPS)
WRITES_PER_MINUTE = 6


def _names(lib, session) -> list[str]:
    return [r["variant"] for r in lib.db.execute(
        "SELECT variant FROM assemblies WHERE session_id=? ORDER BY variant LIMIT ?", (session, MAX_VARIANTS + 1))]


def _table(lib, name) -> bool:
    return lib.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _insert(lib, session, name, tape) -> None:
    _id(name)
    lib._require_session(session)
    if len(_names(lib, session)) >= MAX_VARIANTS:
        raise LibraryError(f"Limite di {MAX_VARIANTS} montaggi per sessione raggiunto.")
    try:
        lib.db.execute("INSERT INTO assemblies VALUES(?,?,?)",
                       (session, name, json.dumps(tape.as_dict(), ensure_ascii=False)))
    except sqlite3.IntegrityError as exc:
        raise LibraryError("Variante già esistente.") from exc


def summary(tape) -> dict:
    clips = multi_output_clips(tape)
    return {"revision": tape.revision, "approved": tape.view.approved, "clips": len(clips),
            "duration_ms": clips[-1]["output_end_ms"] if clips else 0,
            "history_length": len(tape.commands), "history_cursor": tape.history_cursor}


def listing(studio, lib, session) -> list[dict]:
    return [{"variant": name, **summary(studio._tape(lib, session, name))} for name in _names(lib, session)[:MAX_VARIANTS]]


def create(lib, session, name) -> ProjectTape:
    tape = ProjectTape(MULTI_SOURCE_MEDIA)
    _insert(lib, session, name, tape)
    return tape


def copy_tape(tape, history: str) -> ProjectTape:
    """Same visible timeline as ``tape`` at its cursor, unapproved.

    ``full`` keeps undo and redo history; ``active`` keeps only the events up
    to the cursor (no redo tail). Command IDs and payloads are unchanged, so
    replay is identical apart from the dropped approval events.
    """
    if history not in HISTORY_MODES:
        raise LibraryError("Storia non valida: usa full o active.")
    drop = lambda rows: [c for c in rows if c["type"] != "timeline.approve"]
    prefix = drop(tape.commands[:tape.history_cursor])
    commands = prefix if history == "active" else prefix + drop(tape.commands[tape.history_cursor:])
    return ProjectTape(MULTI_SOURCE_MEDIA, commands, history_cursor=len(prefix))


def duplicate(studio, lib, session, source, name, *, history="full", editorial_notebook=True, brand=True) -> dict:
    if any(type(v) is not bool for v in (editorial_notebook, brand)):
        raise LibraryError("Opzioni di copia non valide.")
    original = studio._tape(lib, session, source)
    tape = copy_tape(original, history)
    _insert(lib, session, name, tape)
    notes = 0
    if editorial_notebook and _table(lib, "editorial_v1"):
        notes = lib.db.execute(
            "INSERT INTO editorial_v1(session,variant,version,entry) "
            "SELECT session,?,version,entry FROM editorial_v1 WHERE session=? AND variant=?",
            (name, session, source)).rowcount
    copied_brand = False
    if brand and _table(lib, "sound_profile_v1"):
        lib.db.execute(
            "INSERT INTO sound_profile_v1 SELECT session,?,version,settings "
            "FROM sound_profile_v1 WHERE session=? AND variant=?", (name,session,source))
    if brand and _table(lib, "editorial_brand_v2"):
        copied_brand = lib.db.execute(
            "INSERT INTO editorial_brand_v2(session,variant,profile_id) "
            "SELECT session,?,profile_id FROM editorial_brand_v2 WHERE session=? AND variant=?",
            (name, session, source)).rowcount == 1
    return {"variant": name, "source_variant": source, **summary(tape),
            "copied": {"history": history, "editorial_notebook_entries": notes, "brand": copied_brand},
            "not_copied": list(NOT_COPIED)}


def _options(args, keys, optional=()):
    if not isinstance(args, dict) or not set(keys) <= set(args) <= set(keys) | set(optional):
        raise LibraryError("Parametri non validi.")


def handle(access, studio, op, args) -> dict:
    """MCP entry point. ``access`` is the active SessionAccess (lock held)."""
    if op == "pausio_list_variants":
        _options(args, ("scope",))
        with studio.library() as lib:
            rows = listing(studio, lib, access.session)
            if access.full_director:
                access.refresh_composition(lib)
        editable = {row["variant"] for row in rows} if access.full_director else (access.variants if access.edit else set())
        return {"variants": [{**row, "active": access.edit and row["variant"] == access.variant,
                              "editable": row["variant"] in editable and not row["approved"],
                              "created_by_agent": row["variant"] in access.agent_variants} for row in rows],
                "active_variant": access.variant if access.edit else None, "max_variants": MAX_VARIANTS}
    if not access.full_director:
        raise LibraryError("Serve AI Director completo per creare o duplicare montaggi.")
    if op == "pausio_create_variant":
        _options(args, ("scope", "variant"))
    else:
        _options(args, ("scope", "source_variant", "variant"), ("history", "editorial_notebook", "brand"))
    access.limit(access.variant_writes, WRITES_PER_MINUTE)
    name = args["variant"]
    with studio.mutation(), studio.library() as lib, lib._write():
        if op == "pausio_create_variant":
            result = {"variant": name, **summary(create(lib, access.session, name)), "source_variant": None}
        else:
            source = args["source_variant"]
            if not isinstance(source, str):
                raise LibraryError("Variante non trovata.")
            # Reading another montage reveals its timeline: every take it uses
            # must already be inside this grant.
            access.montage.check_tape(access, studio._tape(lib, access.session, source))
            result = duplicate(studio, lib, access.session, source, name,
                               history=args.get("history", "full"),
                               editorial_notebook=args.get("editorial_notebook", True),
                               brand=args.get("brand", True))
        if not access.summary().get("active"):
            raise LibraryError("Consenso scaduto.")
    access.variants.add(name)
    access.agent_variants.add(name)
    return {**result, "editable": True,
            "next": "Pass this variant name to montage tools; the AI Director grant follows it."}


def select(access, args, studio=None) -> None:
    """Move the full Director grant to any draft inside the granted project.

    Restricted legacy grants remain bound to their single Studio variant.
    ``bound`` still verifies that the variant exists, that every take it uses
    is authorized, and mutating commands still reject approved drafts.
    """
    target = args.get("variant") if isinstance(args, dict) else None
    if not (access.edit and access.full_director and isinstance(target, str) and target != access.variant):
        return
    if target not in access.variants and studio is not None:
        with studio.library() as lib:
            names = set(_names(lib, access.session))
        if target in names:
            access.variants = names | ({access.variant} if access.variant else set())
    if target in access.variants:
        access.variant = target
        access.montage.clear()
