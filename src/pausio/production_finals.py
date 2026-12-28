"""Final videos (leaf paths): projection, human approval and export (author or Director).

Owned by track B (render). Frozen interfaces are documented in docs/PRODUCTION_TREE_API.md
and in the docstrings below; keep signatures stable for the other tracks.

A final video is every kept sound leaf whose whole path (story → cut → look →
sound) is kept. Approval (human only) is bound to the path's
``composed_digest``: the composed tape is materialized into an internal hidden
assembly ``v3-final-<id>`` through the existing assembly save path and a
``timeline.approve`` event is appended, so the legacy export artifact and
readiness code read it unchanged. Unlike the legacy library approval, approving
a final never revokes the AI Director grant (owner decision 4). Export (author
or Director) is queued in ``render_queue`` and allowed only while
``approved_digest == composed_digest`` and the hidden assembly is unchanged.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from typing import Any

from . import montage_variants
from . import production_tree_store as tree_store
from . import render_queue as rq
from .media_library import LibraryError, _id
from .montage_range import tape_digest
from .production_contract import LIMITS, STAGES, ProductionError
from .production_render import (Composition, cache_digest, cached_digests, check_keys, compose, director_limit,
                                media_url, node_id_arg, readiness_counts, require_session)
from .project_commands import MULTI_SOURCE_MEDIA, ProjectTape

ASSEMBLY_PREFIX = "v3-final-"
TITLE_SEPARATOR = " · "
_HEX64 = re.compile(r"[0-9a-f]{64}")


def assembly_name(session: str, leaf_node_id: str) -> str:
    """Generated, never shown in the v3 UI; valid legacy variant id."""
    return ASSEMBLY_PREFIX + hashlib.sha256(f"{session}\0{leaf_node_id}".encode()).hexdigest()[:16]


def _letter(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def _order(node: dict) -> tuple:
    rank = node.get("rank")
    return (rank if type(rank) is int else 10**9, node.get("created_at") or 0, str(node.get("node_id")))


def story_letters(stories: list[dict]) -> dict[str, str]:
    """Story letter = position in rank order (ties: creation time, id)."""
    return {node["node_id"]: _letter(i) for i, node in enumerate(sorted(stories, key=_order))}


def _title(path: list[dict], letters: dict[str, str]) -> str:
    story = path[0]
    parts = [letters.get(story["node_id"]) or str(story.get("title") or "Storia")]
    parts += [str(node.get("title") or "")[:120] for node in path[1:]]
    return TITLE_SEPARATOR.join(parts)[:240]


def _kept_path(nodes_by_id: dict, leaf: dict) -> list[dict] | None:
    path = [leaf]
    while path[0].get("parent_id") is not None:
        parent = nodes_by_id.get(path[0]["parent_id"])
        if parent is None or len(path) >= len(STAGES):
            return None
        path.insert(0, parent)
    if [n.get("stage") for n in path] != list(STAGES) or any(n.get("status") != "kept" for n in path):
        return None
    return path


def _final_rows(lib: Any, session: str) -> dict[str, dict]:
    rq.ensure_tables(lib.db)
    return {row["leaf_node_id"]: dict(row) for row in lib.db.execute(
        "SELECT * FROM final_videos_v3 WHERE session=?", (session,))}


def _export_file(lib: Any, session: str, row: dict):
    """Legacy export artifact path of the hidden assembly (no replay, no mkdir)."""
    digest = row.get("assembly_digest")
    if not isinstance(digest, str) or not _HEX64.fullmatch(digest):
        return None
    try:
        return lib.root / "assemblies" / _id(session) / _id(row["assembly_variant"]) / f"export-{digest}.mp4"
    except LibraryError:
        return None


def _export_state(studio: Any, lib: Any, session: str, leaf: str, row: dict | None, digest: str,
                  memory: list[dict], stored: dict[str, dict]) -> dict:
    none = {"status": "none", "started_by": None}
    if not row or not row.get("approved_digest") or row["approved_digest"] != digest:
        return none
    key = ("export", session, row["assembly_variant"], row.get("assembly_digest"))
    if rq.published(_export_file(lib, session, row)):
        return {"status": "ready", "started_by": row.get("export_started_by"),
                "url": media_url(session, "export", leaf_node_id=leaf)}
    live = next((i for i in memory if i.get("key") == key and i["kind"] == "export"), None)
    if live is not None:
        return {"status": live["status"], "started_by": live.get("started_by")}
    item = stored.get(row.get("export_item_id") or "")
    if item is not None and row.get("export_digest") == digest:
        status = rq.settled_status(item)
        if status == "ready":   # record says ready but the file is gone (cleared data)
            status = "failed"
        return {"status": status, "started_by": row.get("export_started_by")}
    return none


def _project(studio: Any, lib: Any, session: str, path: list[dict], digest: str, duration: int,
             letters: dict[str, str], rows: dict, memory: list[dict], stored: dict, counts: dict) -> dict:
    leaf = path[-1]["node_id"]
    row = rows.get(leaf)
    return {
        "leaf_node_id": leaf, "path": [n["node_id"] for n in path], "title": _title(path, letters),
        "duration_ms": max(0, int(duration)), "composed_digest": digest,
        "approved_digest": row.get("approved_digest") if row else None,
        "approved_at": row.get("approved_at") if row else None,
        "export": _export_state(studio, lib, session, leaf, row, digest, memory, stored),
        "readiness": counts.get(digest) if digest else None,
    }


def _context(studio: Any, lib: Any, session: str) -> tuple[dict, list[dict], dict]:
    rows = _final_rows(lib, session)
    queue = rq.queue_if_any(studio)
    memory = queue.items(session) if queue is not None else []
    stored = {r["item_id"]: r for r in rq.stored_rows(lib.db, session, kinds=("export",))}
    wanted = {r["export_item_id"] for r in rows.values() if r.get("export_item_id")} - set(stored)
    for item_id in wanted:
        row = lib.db.execute("SELECT item_id,node_id,kind,digest,start_ms,duration_ms,variant,status,error,"
                             "started_by,run_id,created_at FROM production_renders_v3 WHERE item_id=?",
                             (item_id,)).fetchone()
        if row is not None:
            stored[item_id] = dict(row)
    return rows, memory, stored


def list_finals(studio: Any, lib: Any, session: str, nodes_by_id: dict) -> list[dict]:
    """FinalVideo list for TreeProjection.finals (no render, bounded).

    Digests come from the per-node cache; at most ``finals_per_call`` uncached
    leaves are composed per call (no FFmpeg), the rest report an empty digest
    until a later read. A leaf whose path no longer composes (for example a
    removed take) reports an empty digest and cannot be approved.
    """
    try:
        cache = cached_digests(lib, session)
        rows, memory, stored = _context(studio, lib, session)
    except (sqlite3.Error, LibraryError):
        return []
    letters = story_letters([n for n in nodes_by_id.values() if n.get("stage") == "story"])
    paths = []
    for node in nodes_by_id.values():
        if node.get("stage") == "sound" and node.get("status") == "kept":
            path = _kept_path(nodes_by_id, node)
            if path is not None:
                paths.append(path)
    paths.sort(key=lambda p: tuple(_order(n) for n in p))
    budget = LIMITS["finals_per_call"]
    results = []
    for path in paths:
        leaf = path[-1]["node_id"]
        digest, duration = cache.get(leaf, ("", 0))
        if not digest and budget > 0:
            budget -= 1
            try:
                full = path if all(isinstance(n.get("payload"), dict) for n in path) else \
                    tree_store.load_path(lib.db, session, leaf)
                comp = compose(studio, lib, session, full)
                cache_digest(lib, session, leaf, comp)
                digest, duration = comp.digest, comp.duration_ms
            except (ProductionError, LibraryError, sqlite3.Error):
                digest = ""
        if not digest:
            duration = int(((path[-1].get("metrics") or {}).get("duration_ms")) or 0)
        results.append((path, digest, duration))
    counts = readiness_counts(lib, session, {d for _, d, _ in results if d})
    return [_project(studio, lib, session, path, digest, duration, letters, rows, memory, stored, counts)
            for path, digest, duration in results]


# ------------------------------------------------------------------ helpers

def _load_final_path(lib: Any, session: str, leaf: str) -> list[dict]:
    path = tree_store.load_path(lib.db, session, leaf)
    if not path or path[-1].get("node_id") != leaf:
        raise ProductionError("not_found", "Video finale non trovato.")
    if [n.get("stage") for n in path] != list(STAGES):
        raise ProductionError("stage_order", "Un video finale è un percorso completo che termina con il suono.")
    return path


def _require_kept(path: list[dict], code: str = "stage_order") -> None:
    if any(n.get("status") != "kept" for n in path):
        raise ProductionError(code, "Porta avanti tutte le proposte del percorso prima di confermare o esportare.")


def _story_letters_from_db(lib: Any, session: str, story: dict) -> dict[str, str]:
    """Letters for responses outside a tree read (approve/export)."""
    try:
        rows = [dict(r) for r in lib.db.execute(
            "SELECT node_id, rank, created_at FROM proposal_nodes_v3 WHERE session=? AND stage='story'",
            (session,))]
    except sqlite3.Error:
        rows = []
    if any(r.get("node_id") == story["node_id"] for r in rows):
        return story_letters(rows)
    rank = story.get("rank")   # store not readable: the rank itself (1 -> A) as in the demo fixture
    return {story["node_id"]: _letter(rank - 1)} if type(rank) is int and rank >= 1 else {}


def _finals_for(studio: Any, lib: Any, session: str, plans: list[tuple[list[dict], Composition]]) -> list[dict]:
    rows, memory, stored = _context(studio, lib, session)
    counts = readiness_counts(lib, session, {comp.digest for _, comp in plans})
    out = []
    for path, comp in plans:
        letters = _story_letters_from_db(lib, session, path[0])
        out.append(_project(studio, lib, session, path, comp.digest, comp.duration_ms, letters, rows, memory,
                            stored, counts))
    return out


def _leaf_list(value: Any, field: str) -> list[str]:
    if (not isinstance(value, list) or not 1 <= len(value) <= LIMITS["finals_per_call"]
            or len(set(map(str, value))) != len(value)):
        raise ProductionError("invalid_argument", f"{field}: da 1 a {LIMITS['finals_per_call']} video distinti.")
    return [node_id_arg(v, field) for v in value]


def approved_assembly(studio: Any, lib: Any, session: str, leaf: str, digest: str):
    """``(approved tape, export path)`` when ``leaf`` is approved at ``digest`` and unchanged, else None."""
    try:
        row = _final_rows(lib, session).get(leaf)
        if not row or row.get("approved_digest") != digest:
            return None
        tape = studio._tape(lib, session, row["assembly_variant"])
    except (LibraryError, sqlite3.Error):
        return None
    if not tape.view.approved or tape_digest(tape) != row.get("assembly_digest"):
        return None
    return tape, _export_file(lib, session, row)


def export_target(studio: Any, lib: Any, session: str, leaf: str):
    """Published export of an approved, unchanged final video, else None."""
    row = _final_rows(lib, session).get(leaf)
    if not row or not row.get("approved_digest"):
        return None
    digest = cached_digests(lib, session).get(leaf, (None, 0))[0]
    if digest is None:
        try:
            comp = compose(studio, lib, session, _load_final_path(lib, session, leaf))
        except ProductionError:
            return None
        cache_digest(lib, session, leaf, comp)
        digest = comp.digest
    found = approved_assembly(studio, lib, session, leaf, digest)
    if found is None:
        return None
    tape, _ = found
    if not studio._ready(lib, session, row["assembly_variant"], tape, "export"):
        return None
    return studio._artifact(lib, session, row["assembly_variant"], tape, "export")


# ----------------------------------------------------------------- approval

def approve_finals(studio: Any, args: dict, access: Any = None) -> dict:
    """Human-only approval of one or many final videos, each bound to its digest."""
    if access is not None:
        raise ProductionError("forbidden", "La conferma dei video finali è riservata all'autore in Studio.")
    check_keys(args, ("session", "items"))
    items = args["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= LIMITS["finals_per_call"]:
        raise ProductionError("invalid_argument", f"items: da 1 a {LIMITS['finals_per_call']} video.")
    wanted = []
    for index, item in enumerate(items):
        if (not isinstance(item, dict) or set(item) != {"leaf_node_id", "composed_digest"}
                or not isinstance(item["composed_digest"], str) or not _HEX64.fullmatch(item["composed_digest"])):
            raise ProductionError("invalid_argument", "Ogni voce: leaf_node_id e composed_digest.",
                                  details=[{"index": index, "field": "items", "message": "voce non valida"}])
        wanted.append((node_id_arg(item["leaf_node_id"], "leaf_node_id"), item["composed_digest"]))
    if len({leaf for leaf, _ in wanted}) != len(wanted):
        raise ProductionError("invalid_argument", "Video ripetuti nella richiesta.")
    with studio.library() as lib:
        session = require_session(lib, args)
        rq.ensure_tables(lib.db)
        plans, conflicts = [], []
        for leaf, expected in wanted:
            path = _load_final_path(lib, session, leaf)
            _require_kept(path)
            comp = compose(studio, lib, session, path)
            cache_digest(lib, session, leaf, comp)
            if comp.digest != expected:
                conflicts.append({"leaf_node_id": leaf, "composed_digest": comp.digest})
            plans.append((path, comp))
        if conflicts:
            raise ProductionError("conflict", "Il video è cambiato rispetto a quello che hai visto: ricontrolla e conferma di nuovo.",
                                  latest={"items": conflicts})
        try:
            with studio.lock:
                if studio.closed:
                    raise ProductionError("busy", "Studio in chiusura.")
                with lib._write():
                    rows = _final_rows(lib, session)
                    for path, comp in plans:
                        _materialize(studio, lib, session, path[-1]["node_id"], comp, rows.get(path[-1]["node_id"]))
        except LibraryError as exc:
            if "busy" in str(exc).lower():
                raise ProductionError("busy", "Libreria occupata da un render: riprova tra poco.") from None
            raise ProductionError("validation", str(exc)[:300]) from None
        # Deliberately no grant change: the project-scoped Director keeps working on other branches.
        return {"finals": _finals_for(studio, lib, session, plans)}


def _materialize(studio: Any, lib: Any, session: str, leaf: str, comp: Composition, row: dict | None) -> None:
    """Write the approved composed tape into the hidden assembly (inside the writer lease)."""
    name = row["assembly_variant"] if row else assembly_name(session, leaf)
    exists = lib.db.execute("SELECT 1 FROM assemblies WHERE session_id=? AND variant=?", (session, name)).fetchone()
    if exists and row is None:
        raise ProductionError("conflict", "Nome interno del video finale già in uso.")
    if exists:
        current = studio._tape(lib, session, name)
        if (row.get("approved_digest") == comp.digest and current.view.approved
                and tape_digest(current) == row.get("assembly_digest")):
            return   # already approved and unchanged: keep approval time and any export
    approved = comp.tape.append("timeline.approve", {})
    if exists:
        # Replace the document; the revision stays monotonic for legacy readers.
        approved = ProjectTape(MULTI_SOURCE_MEDIA, approved.commands,
                               revision=max(current.revision + 1, approved.revision))
        studio._check_sources(lib, session, approved)
        studio._save(lib, session, name, approved)
    else:
        studio._check_sources(lib, session, approved)
        montage_variants._insert(lib, session, name, approved)
    lib.db.execute(
        "INSERT INTO final_videos_v3(session,leaf_node_id,assembly_variant,composed_digest,approved_digest,"
        "approved_at,assembly_digest,export_digest,export_started_by,export_item_id,updated_at) "
        "VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL,?) ON CONFLICT(session,leaf_node_id) DO UPDATE SET "
        "assembly_variant=excluded.assembly_variant, composed_digest=excluded.composed_digest, "
        "approved_digest=excluded.approved_digest, approved_at=excluded.approved_at, "
        "assembly_digest=excluded.assembly_digest, export_digest=NULL, export_started_by=NULL, "
        "export_item_id=NULL, updated_at=excluded.updated_at",
        (session, leaf, name, comp.digest, comp.digest, int(time.time()), tape_digest(approved), time.time()))


# ------------------------------------------------------------------- export

def _export_task(studio: Any, session: str, leaf: str, variant: str, assembly_digest: str, approved_digest: str):
    def run(item: dict, still_current) -> dict:
        with studio.library() as lib:
            tape = studio._tape(lib, session, variant)
            if not tape.view.approved or tape_digest(tape) != assembly_digest:
                raise LibraryError("Video finale modificato dopo la conferma: esportazione annullata.")
            output = studio._artifact(lib, session, variant, tape, "export")

            def current() -> bool:
                if not still_current():
                    return False
                row = _final_rows(lib, session).get(leaf)
                return bool(row and row.get("approved_digest") == approved_digest
                            and row.get("assembly_digest") == assembly_digest)
            studio.render_artifact(lib, session, tape, output, "export", still_current=current)
        return {}
    return run


def export_finals(studio: Any, args: dict, access: Any = None) -> dict:
    """Queue the 1080×1920 export of approved, unchanged final videos (author or Director).

    Never approves, never returns media bytes or paths; the download stays in Studio.
    """
    check_keys(args, ("session", "leaf_node_ids"))
    leaves = _leaf_list(args["leaf_node_ids"], "leaf_node_ids")
    started_by = "author" if access is None else "director"
    queue = rq.queue_for(studio)
    with studio.library() as lib:
        session = require_session(lib, args, access)
        director_limit(access, session, "export")
        rq.ensure_tables(lib.db)
        rows = _final_rows(lib, session)
        plans, items = [], []
        for leaf in leaves:
            row = rows.get(leaf)
            if not row or not row.get("approved_digest"):
                raise ProductionError("forbidden", "Conferma il video in Studio prima di esportarlo.",
                                      details=[{"index": leaves.index(leaf), "field": "leaf_node_ids",
                                                "message": "video non confermato"}])
            path = _load_final_path(lib, session, leaf)
            _require_kept(path, "conflict")
            comp = compose(studio, lib, session, path)
            cache_digest(lib, session, leaf, comp)
            if comp.digest != row["approved_digest"]:
                raise ProductionError("conflict", "Il video è cambiato dopo la conferma: confermalo di nuovo prima di esportarlo.",
                                      latest={"leaf_node_id": leaf, "composed_digest": comp.digest,
                                              "approved_digest": row["approved_digest"]})
            try:
                tape = studio._tape(lib, session, row["assembly_variant"])
            except LibraryError:
                tape = None
            if tape is None or not tape.view.approved or tape_digest(tape) != row.get("assembly_digest"):
                raise ProductionError("conflict", "Il video finale interno è stato modificato: confermalo di nuovo.",
                                      latest={"leaf_node_id": leaf, "composed_digest": comp.digest,
                                              "approved_digest": row["approved_digest"]})
            plans.append((path, comp))
            if studio._ready(lib, session, row["assembly_variant"], tape, "export"):
                continue
            items.append({"key": ("export", session, row["assembly_variant"], row["assembly_digest"]),
                          "session": session, "node_id": leaf, "kind": "export", "digest": comp.digest,
                          "start_ms": None, "duration_ms": None, "variant": row["assembly_variant"],
                          "started_by": started_by,
                          "task": _export_task(studio, session, leaf, row["assembly_variant"],
                                               row["assembly_digest"], comp.digest)})
        submitted = queue.submit(items) if items else []
        records = [(item["node_id"], item["item_id"], item.get("started_by") or started_by, item["digest"])
                   for item in submitted]

        def save(db):
            for leaf, item_id, who, digest in records:
                db.execute("UPDATE final_videos_v3 SET export_item_id=?, export_started_by=?, export_digest=?, "
                           "updated_at=? WHERE session=? AND leaf_node_id=?",
                           (item_id, who, digest, time.time(), session, leaf))
        if records:
            try:
                rq.write(studio, save)
            except ProductionError:
                pass  # status is still reported from the in-memory queue and the published file
        return {"finals": _finals_for(studio, lib, session, plans)}
