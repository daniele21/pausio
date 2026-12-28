"""Bounded serial render queue for the v3 production tree (excerpt, preview, export).

Owned by track B (render). One queue and at most one worker thread per Studio
(``SessionStudio``); items run one at a time, so there is a single heavy v3
render at any moment. The worker does not start an item while a legacy Studio
job or the legacy workflow-preview queue is running (legacy jobs started during
a v3 render are not blocked: the legacy slot is left untouched so tree edits and
v2 work never wait on v3 renders), and it never holds ``studio.lock`` or the
SQLite writer lease while FFmpeg runs: every item
carries an in-memory composed tape (proposal nodes are immutable) and every
publish is staged, verified and atomic, so a crash never leaves a partial file.

There is no second renderer: previews and exports go through
``SessionStudio.render_artifact`` (the variant render path), excerpts through
``media.render(range_window=...)`` with ``SessionStudio._render_inputs`` and the
same verification as ``montage_range.run``.

State: the in-memory deque is authoritative while the process lives; every
status transition is persisted to ``production_renders_v3`` (best effort with
a short retry, re-flushed later when the library writer lease is busy). After
a restart, records left ``queued``/``running`` by a previous process are
marked ``failed`` (interrupted); nothing restarts on its own because renders
only run on request.
"""
from __future__ import annotations

from collections import OrderedDict, deque
import json
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import weakref
from pathlib import Path
from typing import Any, Callable

from .media import probe, render
from .media_library import LibraryError, _id, _private_directory
from .preview_window import plan_range
from .production_contract import LIMITS, ProductionError
from .project_commands import ProjectFormatError

QUEUE_KINDS = ("excerpt", "preview", "export")
ITEM_STATUSES = ("queued", "running", "ready", "failed", "cancelled")
MAX_QUEUED = LIMITS["render_queue_length"]   # waiting items, the running one excluded
MAX_RECENT = 24                               # finished items kept in memory per Studio
MAX_ROWS_PER_SESSION = 400                    # persisted render records per project
MAX_DIGEST_FOLDERS = 64                       # preview/excerpt folders kept per project
EXCERPT_KEEP = 6                              # excerpt files kept per composed digest
LEGACY_POLL_S = 0.25
PERSIST_ATTEMPTS = 3
EXCERPT_SIZE = (540, 960)                     # same size/encoder as the range preview
_HEX64 = re.compile(r"[0-9a-f]{64}")
_RANK = "(CASE {} WHEN 'queued' THEN 0 WHEN 'running' THEN 1 ELSE 2 END)"
_INTERRUPTED = "Render interrotto: Pausio è stato chiuso durante l'elaborazione. Riprova."
_GENERIC = "Render non riuscito; originali e proposte restano salvati."


# ----------------------------------------------------------------- storage

def ensure_tables(db: sqlite3.Connection) -> None:
    """Track B tables (idempotent). Session deletion cascades like assemblies."""
    db.execute("""CREATE TABLE IF NOT EXISTS production_renders_v3 (
        item_id TEXT PRIMARY KEY,
        session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        node_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('excerpt','preview','export')),
        digest TEXT NOT NULL,
        start_ms INTEGER, duration_ms INTEGER,
        variant TEXT,
        status TEXT NOT NULL CHECK(status IN ('queued','running','ready','failed','cancelled')),
        error TEXT,
        started_by TEXT CHECK(started_by IS NULL OR started_by IN ('author','director')),
        run_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS production_renders_v3_digest "
               "ON production_renders_v3(session, digest, kind)")
    db.execute("""CREATE TABLE IF NOT EXISTS production_digests_v3 (
        session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        node_id TEXT NOT NULL,
        compose_version INTEGER NOT NULL,
        digest TEXT NOT NULL,
        duration_ms INTEGER NOT NULL,
        updated_at REAL NOT NULL,
        PRIMARY KEY(session, node_id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS production_readiness_v3 (
        session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        digest TEXT NOT NULL,
        errors INTEGER NOT NULL,
        warnings INTEGER NOT NULL,
        measured_on TEXT NOT NULL,
        updated_at REAL NOT NULL,
        PRIMARY KEY(session, digest)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS production_comparisons_v3 (
        session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        comparison_id TEXT NOT NULL,
        a TEXT NOT NULL, b TEXT NOT NULL,
        a_digest TEXT NOT NULL, b_digest TEXT NOT NULL,
        actor TEXT NOT NULL CHECK(actor IN ('mcp','studio')),
        measures TEXT NOT NULL,
        created_at REAL NOT NULL,
        PRIMARY KEY(session, comparison_id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS final_videos_v3 (
        session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        leaf_node_id TEXT NOT NULL,
        assembly_variant TEXT NOT NULL,
        composed_digest TEXT NOT NULL,
        approved_digest TEXT,
        approved_at INTEGER,
        assembly_digest TEXT,
        export_digest TEXT,
        export_started_by TEXT CHECK(export_started_by IS NULL OR export_started_by IN ('author','director')),
        export_item_id TEXT,
        updated_at REAL NOT NULL,
        PRIMARY KEY(session, leaf_node_id)
    )""")


def write(studio: Any, fn: Callable[[sqlite3.Connection], Any], *, attempts: int = PERSIST_ATTEMPTS) -> Any:
    """Run ``fn(db)`` inside one short writer transaction on a fresh connection.

    Retries a few times when another writer (a legacy render holding the lease)
    keeps the library busy; raises ``ProductionError('busy')`` afterwards.
    """
    last: Exception | None = None
    for attempt in range(max(1, attempts)):
        try:
            with studio.library() as lib:
                ensure_tables(lib.db)
                with lib._write():
                    return fn(lib.db)
        except (LibraryError, sqlite3.OperationalError) as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(0.2 * (attempt + 1))
        except sqlite3.Error as exc:   # integrity/corruption: retrying cannot help
            raise ProductionError("internal", "Errore interno della libreria.") from exc
    raise ProductionError("busy", "Libreria occupata da un'altra operazione: riprova tra poco.") from last


# ------------------------------------------------------------------ folders

def _checked(path: Path) -> Path | None:
    return None if path.is_symlink() or not path.is_dir() else path


def digest_folder(lib: Any, session: str, digest: str, *, create: bool) -> Path | None:
    """Private folder of one composed digest: ``<library>/production_v3/<session>/<digest>``."""
    if not isinstance(digest, str) or not _HEX64.fullmatch(digest):
        raise ProductionError("invalid_argument", "Digest non valido.")
    parts = (lib.root / "production_v3", lib.root / "production_v3" / _id(session),
             lib.root / "production_v3" / _id(session) / digest)
    if create:
        for part in parts:
            _private_directory(part)
        return parts[-1]
    for part in parts:
        if _checked(part) is None:
            return None
    return parts[-1]


def preview_name(digest: str) -> str:
    return f"preview-{digest}.mp4"


def excerpt_name(window: tuple[int, int]) -> str:
    return f"excerpt-{int(window[0])}-{int(window[1])}.mp4"


def published(path: Path | None) -> bool:
    try:
        return path is not None and not path.is_symlink() and path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def prune_folders(lib: Any, session: str, keep: set[str]) -> None:
    """Keep the newest ``MAX_DIGEST_FOLDERS`` preview/excerpt folders of a project."""
    base = lib.root / "production_v3" / _id(session)
    if _checked(lib.root / "production_v3") is None or _checked(base) is None:
        return
    try:
        rows = [(p.stat().st_mtime_ns, p) for p in base.iterdir()
                if _HEX64.fullmatch(p.name) and not p.is_symlink() and p.is_dir()]
    except OSError:
        return
    rows.sort(reverse=True)
    for _, folder in rows[MAX_DIGEST_FOLDERS:]:
        if folder.name not in keep:
            shutil.rmtree(folder, ignore_errors=True)


def _prune_excerpts(folder: Path, current: Path) -> None:
    pattern = re.compile(r"excerpt-\d{1,9}-\d{1,9}\.mp4")
    try:
        rows = sorted(((p.stat().st_mtime_ns, p) for p in folder.glob("excerpt-*.mp4")
                       if pattern.fullmatch(p.name) and not p.is_symlink() and p.is_file()), reverse=True)
    except OSError:
        return
    for _, path in rows[EXCERPT_KEEP:]:
        if path != current:
            path.unlink(missing_ok=True)


# ---------------------------------------------------------------- renderers

def render_excerpt(studio: Any, lib: Any, session: str, tape: Any, output: Path,
                   window: tuple[int, int], still_current: Callable[[], bool]) -> dict:
    """Range render of an in-memory composed tape (same graph as the full preview).

    Mirrors ``montage_range.run``: verified inputs, ``media.render(range_window=...)``,
    probe check, atomic publish. Range audio is never measured.
    """
    from . import montage_range
    has_audio = any(c["source"]["has_audio"] for c in tape.view.clips)
    try:
        plan = plan_range([c["end_ms"] - c["start_ms"] for c in tape.view.clips], window,
                          has_audio=has_audio or bool(tape.view.audio_clips))
    except ValueError as exc:
        raise LibraryError(str(exc)) from None
    paths = montage_range._paths(studio, lib, session, tape, plan)
    if output.is_symlink():
        raise LibraryError("Destinazione non sicura.")
    lib._space(window[1] * 1600 + 8 * 1024**2)
    segments, inputs, options = studio._render_inputs(tape, paths)
    with tempfile.TemporaryDirectory(prefix=".excerpt-", dir=output.parent) as tmp:
        staged = Path(tmp) / "excerpt.mp4"
        plan_audio: dict = {}
        render(inputs[0][0], staged, segments, size=EXCERPT_SIZE, range_window=window,
               range_audio=plan_audio, **options)
        info = probe(staged)
        if (abs(info.duration_ms - window[1]) > 100 or (info.width, info.height) != EXCERPT_SIZE
                or info.has_audio != (has_audio or bool(tape.view.audio_clips))):
            raise LibraryError("Estratto non coerente con durata, risoluzione o audio del percorso.")
        if not still_current():
            raise LibraryError("Render annullato; estratto non pubblicato.")
        staged.chmod(0o600)
        staged.replace(output)
    _prune_excerpts(output.parent, output)
    return {"loudnorm": plan_audio.get("loudnorm", "not_applicable")}


# -------------------------------------------------------------------- queue

def _public(item: dict, position: int) -> dict:
    return {"item_id": item["item_id"], "node_id": item["node_id"], "kind": item["kind"],
            "status": item["status"], "position": position, "digest": item["digest"]}


class _Cancelled(Exception):
    pass


class RenderQueue:
    """Bounded FIFO of render items with one worker thread (started on demand)."""

    def __init__(self, studio: Any) -> None:
        self._studio = weakref.ref(studio)
        self.lock = threading.Lock()          # leaf lock: never held while calling out
        self.queued: deque[dict] = deque()
        self.active: dict | None = None
        self.recent: OrderedDict[str, dict] = OrderedDict()
        self.dirty: OrderedDict[str, dict] = OrderedDict()
        self.worker: threading.Thread | None = None
        self.run_id = uuid.uuid4().hex
        self.recovered = False

    # ---- persistence
    def recover(self) -> None:
        """Mark records left queued/running by a previous process as failed (once)."""
        if self.recovered:
            return
        studio = self._studio()
        if studio is None:
            return
        try:
            write(studio, lambda db: db.execute(
                "UPDATE production_renders_v3 SET status='failed', error=?, updated_at=? "
                "WHERE status IN ('queued','running') AND run_id<>?",
                (_INTERRUPTED, time.time(), self.run_id)), attempts=1)
            self.recovered = True
        except ProductionError:
            pass  # retried on the next access; readers already treat such rows as interrupted

    def _row(self, item: dict) -> tuple:
        return (item["item_id"], item["session"], item["node_id"], item["kind"], item["digest"],
                item.get("start_ms"), item.get("duration_ms"), item.get("variant"), item["status"],
                item.get("error"), item.get("started_by"), self.run_id, item["created_at"], time.time())

    def persist(self, item: dict, *, attempts: int = PERSIST_ATTEMPTS) -> bool:
        studio = self._studio()
        if studio is None:
            return False
        row = self._row(item)

        def save(db):
            db.execute(
                "INSERT INTO production_renders_v3(item_id,session,node_id,kind,digest,start_ms,duration_ms,"
                "variant,status,error,started_by,run_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(item_id) DO UPDATE SET status=excluded.status, error=excluded.error, "
                "run_id=excluded.run_id, updated_at=excluded.updated_at "
                # Monotonic: queued -> running -> final; a late write never regresses a status.
                f"WHERE {_RANK.format('production_renders_v3.status')} <= {_RANK.format('excluded.status')}", row)
            if item["status"] not in ("queued", "running"):
                db.execute(
                    "DELETE FROM production_renders_v3 WHERE session=? AND status NOT IN ('queued','running') "
                    "AND item_id NOT IN (SELECT export_item_id FROM final_videos_v3 "
                    "WHERE session=? AND export_item_id IS NOT NULL) "
                    "AND item_id NOT IN (SELECT item_id FROM production_renders_v3 WHERE session=? "
                    "ORDER BY created_at DESC LIMIT ?)",
                    (item["session"], item["session"], item["session"], MAX_ROWS_PER_SESSION))
        try:
            write(studio, save, attempts=attempts)
        except (ProductionError, OSError):
            with self.lock:
                self.dirty[item["item_id"]] = item
                while len(self.dirty) > MAX_QUEUED + MAX_RECENT + 1:
                    self.dirty.popitem(last=False)
            return False
        with self.lock:
            self.dirty.pop(item["item_id"], None)
        return True

    def flush(self) -> None:
        with self.lock:
            pending = list(self.dirty.values())
        for item in pending:
            if not self.persist(item, attempts=1):
                break

    # ---- queue operations
    def find(self, key: tuple) -> dict | None:
        with self.lock:
            if self.active is not None and self.active["key"] == key:
                return self.active
            return next((item for item in self.queued if item["key"] == key), None)

    def submit(self, items: list[dict]) -> list[dict]:
        """Atomically enqueue ``items``; an identical key already waiting or
        running is joined instead (dedupe). Raises ``busy`` when full."""
        studio = self._studio()
        if studio is None or studio.closed:
            raise ProductionError("busy", "Studio in chiusura: riprova dopo il riavvio.")
        self.recover()
        now = time.time()
        out: list[dict] = []
        fresh: list[dict] = []
        with self.lock:
            pending = {item["key"]: item for item in self.queued}
            if self.active is not None:
                pending[self.active["key"]] = self.active
            for item in items:
                if item["kind"] not in QUEUE_KINDS:
                    raise AssertionError("unknown render kind")
                existing = pending.get(item["key"])
                if existing is None:
                    item.update(item_id=uuid.uuid4().hex, status="queued", error=None, cancel=False,
                                created_at=now)
                    pending[item["key"]] = item
                    fresh.append(item)
                    existing = item
                out.append(existing)
            if len(self.queued) + len(fresh) > MAX_QUEUED:
                raise ProductionError(
                    "busy", f"Coda render piena (massimo {MAX_QUEUED} in attesa). Attendi o annulla un render.")
            self.queued.extend(fresh)
            if self.worker is None:
                self.worker = threading.Thread(target=self._run, name="pausio-v3-render", daemon=True)
                self.worker.start()
        for item in fresh:
            self.persist(item, attempts=1)
        return out

    def cancel(self, session: str, item_id: str) -> dict:
        with self.lock:
            for item in list(self.queued):
                if item["item_id"] == item_id and item["session"] == session:
                    self.queued.remove(item)
                    item.update(status="cancelled", error=None, cancel=True)
                    item.pop("task", None)   # release the composed tape
                    self._remember(item)
                    break
            else:
                item = self.active
                if item is None or item["item_id"] != item_id or item["session"] != session:
                    item = None
                else:
                    item["cancel"] = True   # the worker discards the result before publishing
        if item is None:
            return {}
        if item["status"] == "cancelled":
            self.persist(item, attempts=1)
        return item

    def _remember(self, item: dict) -> None:
        self.recent[item["item_id"]] = item
        self.recent.move_to_end(item["item_id"])
        while len(self.recent) > MAX_RECENT:
            self.recent.popitem(last=False)

    def lookup(self, session: str, item_id: str) -> dict | None:
        with self.lock:
            if self.active is not None and self.active["item_id"] == item_id:
                found = self.active
            else:
                found = next((i for i in self.queued if i["item_id"] == item_id), None) or self.recent.get(item_id)
        return dict(found) if found is not None and found["session"] == session else None

    def items(self, session: str) -> list[dict]:
        """Snapshot of this project's in-memory items (active, queued, recent)."""
        with self.lock:
            rows = ([self.active] if self.active is not None else []) + list(self.queued) + list(self.recent.values())
            return [dict(item) for item in rows if item["session"] == session]

    def summary(self, session: str, kinds: tuple[str, ...] = QUEUE_KINDS) -> dict:
        """``Queue`` shape for one project; positions are global (serial queue)."""
        with self.lock:
            active = None
            if self.active is not None and self.active["session"] == session and self.active["kind"] in kinds:
                active = _public(self.active, 0)
            queued = [_public(item, index) for index, item in enumerate(self.queued, 1)
                      if item["session"] == session and item["kind"] in kinds]
            recent = [_public(item, 0) for item in reversed(self.recent.values())
                      if item["session"] == session and item["kind"] in kinds]
        return {"active": active, "queued": queued, "recent": recent}

    def position(self, item: dict) -> int:
        with self.lock:
            if self.active is item:
                return 0
            for index, queued in enumerate(self.queued, 1):
                if queued is item:
                    return index
        return 0

    # ---- worker
    def _legacy_busy(self, studio: Any) -> bool:
        with studio.lock:
            return studio.job.get("status") == "running" or studio.preview_active is not None

    def _run(self) -> None:
        try:
            self._loop()
        finally:
            with self.lock:   # never leave a dead worker registered (the queue would stall)
                if self.worker is threading.current_thread():
                    self.worker = None
                    if self.active is not None:
                        self.active.update(status="failed", error=_GENERIC)
                        self._remember(self.active)
                        self.active = None

    def _loop(self) -> None:
        while True:
            studio = self._studio()
            # One heavy job at a time: wait (unlocked) while a legacy job encodes.
            while studio is not None and not studio.closed and self.queued and self._legacy_busy(studio):
                time.sleep(LEGACY_POLL_S)
            with self.lock:
                if studio is None or studio.closed or not self.queued:
                    self.active = None
                    self.worker = None   # under the lock: submit() starts a new worker
                    return
                item = self.queued.popleft()
                item["status"] = "running"
                self.active = item
            del studio
            self.persist(item)
            self._execute(item)
            with self.lock:
                self.active = None
                self._remember(item)
            self.persist(item)
            self.flush()

    def _execute(self, item: dict) -> None:
        studio = self._studio()
        status, error = "failed", _GENERIC

        def still_current() -> bool:
            return not item["cancel"] and studio is not None and not studio.closed
        try:
            if not still_current():
                raise _Cancelled()
            item["result"] = item["task"](item, still_current) or {}
            status, error = "ready", None
        except _Cancelled:
            status, error = "cancelled", None
        except ProductionError as exc:
            error = exc.message[:180]
        except (LibraryError, ProjectFormatError) as exc:
            error = str(exc)[:180]
        except Exception:  # FFmpeg/OS failures: never leak paths or stack traces
            error = _GENERIC
        if status != "ready" and item["cancel"]:
            status, error = "cancelled", None
        if studio is not None and studio.closed and status == "failed":
            error = _INTERRUPTED
        item["status"], item["error"] = status, error
        item.pop("task", None)   # drop the composed tape once finished


_QUEUES: "weakref.WeakKeyDictionary[Any, RenderQueue]" = weakref.WeakKeyDictionary()
_QUEUES_LOCK = threading.Lock()


def queue_for(studio: Any) -> RenderQueue:
    """The one render queue of this Studio instance (created lazily)."""
    with _QUEUES_LOCK:
        queue = _QUEUES.get(studio)
        if queue is None:
            queue = _QUEUES[studio] = RenderQueue(studio)
    queue.recover()
    return queue


def queue_if_any(studio: Any) -> RenderQueue | None:
    with _QUEUES_LOCK:
        return _QUEUES.get(studio)


def stored_rows(db: sqlite3.Connection, session: str, *, kinds: tuple[str, ...] = QUEUE_KINDS,
                limit: int = MAX_ROWS_PER_SESSION) -> list[dict]:
    """Persisted render records of one project, newest first (bounded)."""
    ensure_tables(db)
    marks = ",".join("?" for _ in kinds)
    rows = db.execute(
        f"SELECT item_id,node_id,kind,digest,start_ms,duration_ms,variant,status,error,started_by,run_id,"
        f"created_at FROM production_renders_v3 WHERE session=? AND kind IN ({marks}) "
        f"ORDER BY created_at DESC LIMIT ?", (session, *kinds, limit)).fetchall()
    return [dict(row) for row in rows]


def effective_status(row: dict, queue: RenderQueue | None) -> str:
    """Status of a stored record; queued/running rows of a previous process are interrupted."""
    if row["status"] in ("queued", "running") and (queue is None or row["run_id"] != queue.run_id):
        return "failed"
    return row["status"]


def settled_status(row: dict) -> str:
    """Status of a stored record that is NOT in the in-memory queue: it cannot be live."""
    return "failed" if row["status"] in ("queued", "running") else row["status"]


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
