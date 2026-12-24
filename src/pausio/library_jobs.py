"""One recoverable FIFO of take preparations per session, with a process lease."""
import json
import os
import uuid
from contextlib import contextmanager

from pausio.media_library import LibraryError, _id


@contextmanager
def lease(lib, session):
    # The OS releases this lock even when a Studio process is killed.
    path = lib.root / (".batch-" + _id(session) + ".lock")
    if path.is_symlink():
        raise LibraryError("Lock non sicuro.")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LibraryError("Elaborazione in corso in un altro Studio.") from exc
        yield
    finally:
        os.close(fd)


def read(lib, session):
    lib._require_session(session)
    if not lib.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='take_batches'").fetchone():
        return None
    row = lib.db.execute("SELECT document FROM take_batches WHERE session_id=?", (session,)).fetchone()
    if row is None:
        return None
    record = json.loads(row[0])
    if record["request"]["session"] != session or record["request"]["kind"] not in ("proxy","audio-qc","transcript","face-track"):
        raise LibraryError("Coda non valida.")
    return record


def save(lib, record):
    with lib._write():
        lib.db.execute("CREATE TABLE IF NOT EXISTS take_batches "
                       "(session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE, document TEXT NOT NULL)")
        lib.db.execute("INSERT OR REPLACE INTO take_batches VALUES (?,?)",
                       (record["request"]["session"], json.dumps(record)))


def begin(lib, body, resume_id):
    previous = read(lib, body["session"])
    if resume_id is not None:
        if not previous or previous["id"] != resume_id or previous["request"] != body or previous["status"] == "done":
            raise LibraryError("Versione della coda superata.")
    elif previous and previous["status"] in ("running", "interrupted"):
        raise LibraryError("Riprendi o elimina la coda interrotta prima di sostituirla.")
    record = {"id": uuid.uuid4().hex, "request": body, "status": "running",
              "done": 0, "failed": 0, "reused": 0}
    save(lib, record)
    return record


def summary(lib, session):
    record = read(lib, session)
    if not record:
        return None
    view = {k: record[k] for k in ("id", "status", "done", "failed", "reused")}
    view.update(kind=record["request"]["kind"], total=len(record["request"]["assets"]))
    if view["status"] == "running":
        try:
            with lease(lib, session):
                view["status"] = "interrupted"
        except LibraryError:
            pass
    return view
