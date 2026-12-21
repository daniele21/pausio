"""Local Studio session workspace: shared registry, canonical ProjectTape v11.

All durable edits are SQLite transactions; one active preparation/render per
Studio, SQLite serializes costly writers across other local Studio/CLI processes.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
import tempfile
import uuid

from pausio.domain import Interval
from pausio.library_media import PROXY_PROFILES
from pausio.media import MediaError, probe, render
from pausio.media_library import (MediaLibrary, LibraryError, DEFAULT_MAX_BYTES,
                                  MAX_BATCH, _digest, _id, _private_directory)
from pausio.project_commands import (ProjectTape, ProjectFormatError, MULTI_SOURCE_MEDIA,
                                     multi_output_clips, MULTI_TYPES)


class SessionStudio:
    def __init__(self, directory: Path | None = None):
        self.directory = directory
        self.lock = threading.RLock()
        self.verify_lock = threading.Lock()
        self.verified = OrderedDict()
        self.job = {"status": "idle", "kind": None, "done": 0, "total": 0, "error": None}
        self.worker: threading.Thread | None = None

    def library(self):
        return MediaLibrary(self.directory)

    @contextmanager
    def mutation(self):
        with self.lock:
            if self.job["status"] == "running":
                raise LibraryError("Operazione in corso; attendi il completamento.")
            yield

    @staticmethod
    def _keys(body, keys):
        if not isinstance(body, dict) or set(body) != set(keys):
            raise LibraryError("Parametri non validi.")

    @staticmethod
    def _tape(lib, session, variant):
        lib._require_session(session)
        row = lib.db.execute("SELECT document FROM assemblies WHERE session_id=? AND variant=?",
                             (session, _id(variant))).fetchone()
        if row is None:
            raise LibraryError("Variante non trovata.")
        tape = ProjectTape.from_dict(json.loads(row["document"]))
        if not tape.is_multi_source:
            raise LibraryError("Progetto non multi-sorgente.")
        return tape

    @staticmethod
    def _save(lib, session, variant, tape):
        lib.db.execute("UPDATE assemblies SET document=? WHERE session_id=? AND variant=?",
                       (json.dumps(tape.as_dict(), ensure_ascii=False), session, variant))

    @staticmethod
    def _source(lib, session, asset):
        row = lib._asset(session, asset)
        meta = json.loads(row["metadata"])
        return {"sha256": asset, "filename": row["label"],
                "duration_ms": meta["duration_ms"], "has_audio": meta["has_audio"]}

    @staticmethod
    def _check_sources(lib, session, tape, *, verify=False, history=False):
        sources = [c["source"] for c in tape.view.clips]
        if history:
            sources += [c["payload"]["source"] for c in tape.commands if c["type"] == "clip.add"]
        resolved = {}
        for source in sources:
            asset = source["sha256"]
            actual = SessionStudio._source(lib, session, asset)
            if any(actual[k] != source[k] for k in ("duration_ms", "has_audio")):
                raise LibraryError("Metadati del take non corrispondenti al progetto.")
            if verify and asset not in resolved:
                resolved[asset] = lib.original(session, asset)
        return resolved

    @staticmethod
    def _artifact(lib, session, variant, tape, kind):
        if kind not in {"preview", "export"}:
            raise LibraryError("Tipo di render non valido.")
        directory = _private_directory(_private_directory(_private_directory(lib.root / "assemblies") / _id(session)) / _id(variant))
        digest = hashlib.sha256(json.dumps(tape.as_dict(), sort_keys=True).encode()).hexdigest()
        return directory / f"{kind}-{digest}.mp4"

    def state(self, session=None, variant=None):
        with self.library() as lib:
            result = {"sessions": lib.list_sessions(), "takes": [], "variants": [], "project": None,
                      "max_asset_bytes": lib.max_asset_bytes, "job": dict(self.job)}
            if session:
                result["takes"] = lib.list_media(session)
                result["variants"] = [r["variant"] for r in lib.db.execute(
                    "SELECT variant FROM assemblies WHERE session_id=? ORDER BY variant", (session,))]
                if variant:
                    tape = self._tape(lib, session, variant)
                    clips = multi_output_clips(tape)
                    result["project"] = {"revision": tape.revision, "clips": clips, "approved": tape.view.approved,
                                         "can_undo": tape.can_undo, "can_redo": tape.can_redo,
                                         "duration_ms": clips[-1]["output_end_ms"] if clips else 0,
                                         "preview_ready": self._ready(lib, session, variant, tape, "preview"),
                                         "export_ready": self._ready(lib, session, variant, tape, "export")}
            return result

    def _ready(self, lib, session, variant, tape, kind):
        path = self._artifact(lib, session, variant, tape, kind)
        return (kind != "export" or tape.view.approved) and not path.is_symlink() and path.is_file() and path.stat().st_size > 0

    def import_stream(self, session, filename, stream, size):
        # Do not hold the state lock during an upload; polling remains responsive.
        with self.lock:
            if self.job["status"] == "running":
                raise LibraryError("Operazione in corso.")
            self.job = {"status": "running", "kind": "import", "done": 0, "total": 1, "error": None}
        try:
            with self.library() as lib:
                result = lib.import_stream(session, filename, stream, size)
            self.job = {"status": "done", "kind": "import", "done": 1, "total": 1, "error": None}
            return result
        except BaseException:
            self.job = {"status": "error", "kind": "import", "done": 0, "total": 1,
                        "error": "Importazione non riuscita; riprova il file."}
            raise

    def mutate(self, action, body):
        with self.mutation(), self.library() as lib:
            if action == "create":
                self._keys(body, ("session", "title"))
                lib.create_session(body["session"], body["title"])
            elif action == "variant":
                self._keys(body, ("session", "variant"))
                with lib._write():
                    lib._require_session(body["session"])
                    try:
                        lib.db.execute("INSERT INTO assemblies VALUES(?,?,?)", (body["session"], _id(body["variant"]),
                                       json.dumps(ProjectTape(MULTI_SOURCE_MEDIA).as_dict())))
                    except sqlite3.IntegrityError as exc:
                        raise LibraryError("Variante già esistente.") from exc
            elif action in {"command", "import-project"}:
                self._keys(body, ("session", "variant", "revision", "type", "payload") if action == "command" else
                           ("session", "variant", "revision", "document"))
                session, variant = body["session"], body["variant"]
                with lib._write():
                    tape = self._tape(lib, session, variant)
                    if type(body["revision"]) is not int or body["revision"] != tape.revision:
                        raise LibraryError("Versione non aggiornata; ricarica il montaggio.")
                    if action == "import-project":
                        imported = ProjectTape.from_dict(body["document"])
                        if not imported.is_multi_source:
                            raise LibraryError("Importa un progetto multi-sorgente v11.")
                        self._check_sources(lib, session, imported, verify=True, history=True)
                        # Preserve complete history and bump concurrency revision;
                        # an imported approval cannot trigger an export by itself.
                        tape = ProjectTape(imported.media, imported.commands, history_cursor=imported.history_cursor,
                                           revision=max(tape.revision + 1, imported.revision))
                    else:
                        kind, payload = body["type"], body["payload"]
                        if kind in ("history.undo", "history.redo"):
                            self._keys(payload, ())
                            tape = tape.undo() if kind == "history.undo" else tape.redo()
                        elif isinstance(kind, str) and kind in MULTI_TYPES:
                            if kind == "clip.add":
                                self._keys(payload, ("asset_id", "start_ms", "end_ms"))
                                payload = {"clip_id": uuid.uuid4().hex, "source": self._source(lib, session, payload["asset_id"]),
                                           "start_ms": payload["start_ms"], "end_ms": payload["end_ms"]}
                            tape = tape.append(kind, payload)
                        else:
                            raise LibraryError("Comando multi-sorgente non valido.")
                        self._check_sources(lib, session, tape)
                    self._save(lib, session, variant, tape)
            elif action == "clear-proxies":
                self._keys(body, ("confirm",))
                return lib.clear_proxies(confirm=body["confirm"])
            else:
                raise LibraryError("Operazione sconosciuta.")
        return self.state(body.get("session"), body.get("variant"))

    def project(self, session, variant):
        with self.library() as lib:
            return self._tape(lib, session, variant).as_dict()

    def start_job(self, body):
        with self.mutation(), self.library() as lib:
            kind = body.get("kind")
            if kind == "proxy":
                self._keys(body, ("kind", "session", "assets", "profile"))
                assets = body["assets"]
                if (not isinstance(assets, list) or not 1 <= len(assets) <= MAX_BATCH or
                        not isinstance(body["profile"], str) or body["profile"] not in PROXY_PROFILES or
                        any(not isinstance(a,str) for a in assets) or len(set(assets)) != len(assets)):
                    raise LibraryError("Seleziona fino a 32 take e un profilo proxy valido.")
                for asset in assets:
                    lib._asset(body["session"], asset)
                total = len(assets)
            elif kind in {"preview", "export"}:
                self._keys(body, ("kind", "session", "variant", "revision"))
                tape = self._tape(lib, body["session"], body["variant"])
                if type(body["revision"]) is not int or tape.revision != body["revision"]:
                    raise LibraryError("Versione non aggiornata.")
                if not tape.view.clips or (kind == "export" and not tape.view.approved):
                    raise LibraryError("Aggiungi clip e conferma il montaggio prima di esportare.")
                total = 1
            else:
                raise LibraryError("Job non valido.")
            self.job = {"status": "running", "kind": kind, "done": 0, "total": total, "error": None}
            self.worker = threading.Thread(target=self._run_job, args=(dict(body),), daemon=True)
            self.worker.start()
        return dict(self.job)

    def _run_job(self, body):
        kind, session = body["kind"], body["session"]
        try:
            with self.library() as lib:
                if kind == "proxy":
                    for asset in body["assets"]:
                        lib.prepare_proxy(session, asset, body["profile"])
                        self.job = {**self.job, "done": self.job["done"]+1}
                else:
                    variant = body["variant"]
                    # Holds the library writer lease; another Studio/CLI may read,
                    # but may not mutate the source set or project during encoding.
                    with lib._write():
                        tape = self._tape(lib, session, variant)
                        if tape.revision != body["revision"] or (kind == "export" and not tape.view.approved):
                            raise LibraryError("Il montaggio è cambiato; ripeti il render.")
                        paths = self._check_sources(lib, session, tape, verify=True)
                        clips = tape.view.clips
                        segments = tuple(Interval(c["start_ms"], c["end_ms"]) for c in clips)
                        inputs = tuple((paths[c["source"]["sha256"]], c["source"]["has_audio"]) for c in clips)
                        output = self._artifact(lib, session, variant, tape, kind)
                        if output.is_symlink():
                            raise LibraryError("Destinazione non sicura.")
                        duration = sum(s.end_ms-s.start_ms for s in segments)
                        lib._space(duration * 1600 + 8*1024**2)
                        size = (540,960) if kind == "preview" else (1080,1920)
                        with tempfile.TemporaryDirectory(prefix=".render-", dir=output.parent) as tmp:
                            staged = Path(tmp) / "result.mp4"
                            render(inputs[0][0], staged, segments, has_audio=any(a for _, a in inputs),
                                   size=size, clip_sources=inputs)
                            info = probe(staged)
                            if (abs(info.duration_ms-duration) > max(150, len(clips)*50) or
                                    (info.width,info.height) != size or info.has_audio != any(a for _, a in inputs)):
                                raise LibraryError("Render non coerente con durata, risoluzione o audio della timeline.")
                            # Verify originals once more before publishing; failure leaves the prior final unchanged.
                            self._check_sources(lib, session, tape, verify=True)
                            staged.chmod(0o600)
                            staged.replace(output)
                        # Only dispose old derived renders for this exact variant/kind.
                        for old in output.parent.glob(kind+"-*.mp4"):
                            if old != output and re.fullmatch(kind+r"-[0-9a-f]{64}\.mp4", old.name) and not old.is_symlink():
                                old.unlink(missing_ok=True)
                    self.job = {**self.job, "done": 1}
            self.job = {**self.job, "status": "done"}
        except Exception as exc:
            self.job = {**self.job, "status": "error", "error": str(exc)[:180] if isinstance(exc, LibraryError)
                        else "Elaborazione non riuscita; originali e montaggio restano salvati."}

    def media_path(self, session, asset=None, proxy=None, variant=None, kind=None, revision=None):
        with self.library() as lib:
            if kind is not None:
                tape = self._tape(lib, session, variant)
                if revision != str(tape.revision) or not self._ready(lib, session, variant, tape, kind):
                    raise LibraryError("Render non disponibile o superato da una modifica.")
                return self._artifact(lib, session, variant, tape, kind)
            row = lib._asset(session, asset)
            if proxy:
                _digest(proxy)
                item = lib.db.execute("SELECT * FROM derived WHERE asset_id=? AND kind='proxy' AND cache_key=?",
                                      (asset, proxy)).fetchone()
                if item is None:
                    raise LibraryError("Proxy non disponibile.")
                path, size, digest = lib._derived_path(asset, "proxy", proxy), item["size_bytes"], item["sha256"]
            else:
                path, size, digest = lib._original_path(row), row["size_bytes"], asset
            if path.is_symlink() or not path.is_file():
                raise LibraryError("Media non disponibile.")
            if not self.verify_lock.acquire(blocking=False):
                raise LibraryError("Verifica media in corso; riprova.")
            try:
                st = path.stat()
                signature = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, digest)
                if self.verified.get(path) != signature:
                    lib._verify(path, size, digest)
                    self.verified[path] = signature
                    while len(self.verified) > 64:
                        self.verified.popitem(last=False)
                return path
            finally:
                self.verify_lock.release()
