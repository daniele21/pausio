"""Private, content-addressed recording sessions; with private session and montage persistence.

Local CLI and Studio. SQLite metadata transactions serialize writes; media is published
atomically before the reference commits. Interrupted operations can leave an
unreferenced verified original, never a dangling committed reference. No storage
reclamation of originals is automatic.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from pausio.library_media import (VIDEO_EXTENSIONS, PROXY_PROFILES, PROXY_VERSION,
                                  inspect_library_video, generate_proxy, proxy_budget, ffmpeg_identity)
from pausio.media import MediaError
from pausio.audio_qc import measure_audio, QC_VERSION, MAX_QC_BYTES, MAX_DURATION_MS
from pausio.local_asr import (DEFAULT_ASR_MODEL, validate_asr_settings, _check_local_runtime,
                              _local_model_directory, transcribe_video_local)
from pausio.studio_persistence import (default_studio_directory, sha256_file, _session_transcript,
                                        MAX_TRANSCRIPT_BYTES)

GIB = 1024**3
DEFAULT_MAX_BYTES = 8 * GIB
MAX_ASSET_BYTES = 64 * GIB
DISK_RESERVE_BYTES = 256 * 1024**2
CHUNK_BYTES = 1024**2
SCHEMA_VERSION = 3
MAX_BATCH = 32
ASR_CACHE_VERSION = 1
MAX_ASR_DURATION_MS = 30 * 60 * 1000
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_HASH = re.compile(r"[0-9a-f]{64}")
_STAGE = re.compile(r"\.stage-[a-zA-Z0-9_-]+\.(?:mp4|mov|m4v|mkv|webm|json)")


class LibraryError(ValueError):
    """Actionable local-library failure; no edit or source modified."""


def default_library_directory() -> Path:
    return default_studio_directory().parent / "media-library"


def _id(value: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise LibraryError("Use an ID of 1–64 lowercase letters, digits, underscores or hyphens.")
    return value


def _digest(value: str) -> str:
    if not isinstance(value, str) or not _HASH.fullmatch(value):
        raise LibraryError("Use the complete 64-character asset SHA-256.")
    return value


def _label(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or any(ord(c) < 32 for c in value):
        raise LibraryError("Invalid asset/session label (1–160 printable characters).")
    return value


def _private_directory(path: Path) -> Path:
    if path.is_symlink():
        raise LibraryError("Library directories must not be symlinks.")
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise LibraryError("Invalid library directory.")
    # Do NOT chmod an existing arbitrary user directory.
    if os.name == "posix" and (path.stat().st_mode & 0o077):
        raise LibraryError("Use a dedicated private directory (permissions 0700).")
    return path


def _sync_directory(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _same_file(before: os.stat_result, after: os.stat_result) -> bool:
    return (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) == (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)


def _key(settings: dict) -> str:
    return hashlib.sha256(json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class MediaLibrary:
    """Single local private registry. Only one costly writer per library."""

    def __init__(self, directory: Path | None = None, *, max_asset_bytes: int = DEFAULT_MAX_BYTES):
        if type(max_asset_bytes) is not int or not 0 < max_asset_bytes <= MAX_ASSET_BYTES:
            raise LibraryError("Invalid per-asset size cap (maximum 64 GiB).")
        self.root = _private_directory((directory or default_library_directory()).expanduser().absolute())
        self.originals = _private_directory(self.root / "originals")
        self.cache = _private_directory(self.root / "derived")
        self.workspaces = _private_directory(self.root / "workspaces")
        self.max_asset_bytes = max_asset_bytes
        db = self.root / "library.sqlite3"
        if db.is_symlink() or (db.exists() and not db.is_file()):
            raise LibraryError("Invalid library database.")
        if not db.exists():
            try:
                fd = os.open(db, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
            except FileExistsError:
                pass
        if os.name == "posix" and db.stat().st_mode & 0o077:
            raise LibraryError("Library database is not private.")
        self.db = sqlite3.connect(db, timeout=1.0, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA synchronous=FULL")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            with self._write():
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 1, 2, SCHEMA_VERSION):
                    raise LibraryError("Unsupported library schema; refusing to alter it.")
                if version == 0:
                    for command in (
                        "CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)",
                        "CREATE TABLE assets (sha256 TEXT PRIMARY KEY, suffix TEXT NOT NULL, size_bytes INTEGER NOT NULL, metadata TEXT NOT NULL, provenance TEXT NOT NULL DEFAULT 'user_supplied')",
                        "CREATE TABLE takes (session_id TEXT REFERENCES sessions(id), asset_id TEXT REFERENCES assets(sha256), label TEXT NOT NULL, PRIMARY KEY(session_id,asset_id))",
                        "CREATE TABLE derived (asset_id TEXT REFERENCES assets(sha256), kind TEXT NOT NULL, cache_key TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, metadata TEXT NOT NULL, PRIMARY KEY(asset_id,kind,cache_key))",
                    ):
                        self.db.execute(command)
                if version in (0, 1):
                    self.db.execute("CREATE TABLE assemblies (session_id TEXT REFERENCES sessions(id), variant TEXT NOT NULL, document TEXT NOT NULL, PRIMARY KEY(session_id,variant))")
                if version in (0, 1, 2):
                    self.db.execute("CREATE TABLE composition_assets (session_id TEXT REFERENCES sessions(id), sha256 TEXT, filename TEXT NOT NULL, label TEXT NOT NULL, role TEXT NOT NULL, size_bytes INTEGER NOT NULL, duration_ms INTEGER, width INTEGER, height INTEGER, provenance TEXT NOT NULL, suffix TEXT NOT NULL, PRIMARY KEY(session_id,sha256))")
                    self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        except BaseException:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> MediaLibrary:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def _write(self):
        try:
            self.db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise LibraryError("Library busy or unavailable; retry after the current operation.") from exc
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def _require_session(self, session_id: str) -> sqlite3.Row:
        row = self.db.execute("SELECT * FROM sessions WHERE id=?", (_id(session_id),)).fetchone()
        if row is None:
            raise LibraryError("Recording session not found.")
        return row

    def create_session(self, session_id: str, title: str | None = None) -> dict:
        with self._write():
            try:
                self.db.execute("INSERT INTO sessions(id,title) VALUES(?,?)", (_id(session_id), _label(title or session_id)))
            except sqlite3.IntegrityError as exc:
                raise LibraryError("Recording session already exists.") from exc
        return dict(self._require_session(session_id))

    def list_sessions(self) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            "SELECT s.*, COUNT(t.asset_id) AS take_count FROM sessions s LEFT JOIN takes t ON t.session_id=s.id GROUP BY s.id ORDER BY s.created_at,s.id")]

    def _original_path(self, row: sqlite3.Row) -> Path:
        suffix = row["suffix"]
        if suffix not in VIDEO_EXTENSIONS:
            raise LibraryError("Invalid stored media extension.")
        return self.originals / (_digest(row["sha256"]) + suffix)

    def _asset(self, session_id: str, asset_id: str) -> sqlite3.Row:
        self._require_session(session_id)
        row = self.db.execute("SELECT a.*, t.label FROM assets a JOIN takes t ON a.sha256=t.asset_id WHERE t.session_id=? AND a.sha256=?",
                              (session_id, _digest(asset_id))).fetchone()
        if row is None:
            raise LibraryError("Asset not part of this recording session.")
        return row

    def _verify(self, path: Path, size: int, digest: str) -> Path:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size or sha256_file(path) != digest:
            raise LibraryError("Stored asset missing or changed; original hash verification failed.")
        return path

    def original(self, session_id: str, asset_id: str) -> Path:
        row = self._asset(session_id, asset_id)
        return self._verify(self._original_path(row), row["size_bytes"], asset_id)

    def _space(self, required: int) -> None:
        if shutil.disk_usage(self.root).free < required + DISK_RESERVE_BYTES:
            raise LibraryError("Not enough free disk space; retain a 256 MiB safety reserve.")

    def _purge_staging(self, folder: Path) -> None:
        # Called only under the SQLite exclusive writer transaction. Never
        # garbage-collect original assets or arbitrary files when recovering.
        for path in folder.iterdir():
            if _STAGE.fullmatch(path.name) and not path.is_symlink() and path.is_file():
                path.unlink()

    def import_video(self, session_id: str, source: Path) -> dict:
        source = source.expanduser().absolute()
        if source.is_symlink() or source.suffix.lower() not in VIDEO_EXTENSIONS:
            raise LibraryError("Select a regular local video (not a symlink).")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(source, flags), "rb") as incoming:
            before = os.fstat(incoming.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise LibraryError("Non-regular video file.")
            def unchanged():
                if incoming.read(1) or not _same_file(before, os.fstat(incoming.fileno())):
                    raise LibraryError("Source changed during import.")
            return self.import_stream(session_id, source.name, incoming, before.st_size, after_read=unchanged)

    def import_stream(self, session_id: str, filename: str, incoming, size: int, *, after_read=None) -> dict:
        """Direct browser/CLI streaming ingestion, one staging copy; trust declared length only as a cap."""
        label = _label(filename)
        suffix = Path(label).suffix.lower()
        if "/" in label or "\\" in label or suffix not in VIDEO_EXTENSIONS:
            raise LibraryError("Only supported video basenames are allowed.")
        if type(size) is not int or not 0 < size <= self.max_asset_bytes:
            raise LibraryError("Empty or oversized video.")
        with self._write():
            self._require_session(session_id)
            self._purge_staging(self.originals)
            self._space(size)
            fd, name = tempfile.mkstemp(prefix=".stage-", suffix=suffix, dir=self.originals)
            staged = Path(name)
            try:
                digest = hashlib.sha256()
                remaining = size
                with os.fdopen(fd, "wb") as target:
                    while remaining:
                        chunk = incoming.read(min(CHUNK_BYTES, remaining))
                        if not chunk or len(chunk) > remaining:
                            raise LibraryError("Video upload interrupted or invalid length.")
                        target.write(chunk)
                        digest.update(chunk)
                        remaining -= len(chunk)
                    if after_read is not None:
                        after_read()
                    target.flush()
                    os.fsync(target.fileno())
                sha = digest.hexdigest()
                known = self.db.execute("SELECT * FROM assets WHERE sha256=?", (sha,)).fetchone()
                reused = known is not None
                if known is not None:
                    self._verify(self._original_path(known), size, sha)
                else:
                    metadata = inspect_library_video(staged)
                    final = self.originals / (sha + suffix)
                    if final.exists() or final.is_symlink():
                        self._verify(final, size, sha)
                    else:
                        os.link(staged, final)
                    _sync_directory(self.originals)
                    self.db.execute("INSERT INTO assets(sha256,suffix,size_bytes,metadata) VALUES(?,?,?,?)",
                                    (sha, suffix, size, json.dumps(metadata)))
                self.db.execute("INSERT OR IGNORE INTO takes(session_id,asset_id,label) VALUES(?,?,?)",
                                (session_id, sha, label))
                return {"asset_id": sha, "label": label, "size_bytes": size, "reused": reused}
            finally:
                staged.unlink(missing_ok=True)

    def _derived_path(self, asset_id: str, kind: str, cache_key: str) -> Path:
        suffix = {"proxy": ".mp4", "transcript": ".json", "audio-qc": ".json", "face-track": ".json"}.get(kind)
        if suffix is None:
            raise LibraryError("Unknown derived asset type.")
        return self.cache / f"{_digest(asset_id)}-{_digest(cache_key)}{suffix}"

    def list_media(self, session_id: str) -> list[dict]:
        self._require_session(session_id)
        rows = self.db.execute("SELECT a.*, t.label FROM assets a JOIN takes t ON a.sha256=t.asset_id WHERE t.session_id=? ORDER BY t.rowid", (session_id,))
        result = []
        for row in rows:
            sha = row["sha256"]
            records = []
            for item in self.db.execute("SELECT * FROM derived WHERE asset_id=? ORDER BY kind,cache_key", (sha,)):
                path = self._derived_path(sha, item["kind"], item["cache_key"])
                records.append({"kind": item["kind"], "cache_key": item["cache_key"],
                                "size_bytes": item["size_bytes"], "metadata": json.loads(item["metadata"]),
                                "present": path.is_file() and not path.is_symlink() and path.stat().st_size == item["size_bytes"]})
            path = self._original_path(row)
            result.append({"asset_id": sha, "label": row["label"], "size_bytes": row["size_bytes"],
                           "provenance": row["provenance"], "metadata": json.loads(row["metadata"]),
                           "present": path.is_file() and not path.is_symlink() and path.stat().st_size == row["size_bytes"],
                           "derived": records})
        return result

    def prepare_proxy(self, session_id: str, asset_id: str, profile: str = "720p") -> dict:
        if profile not in PROXY_PROFILES:
            raise LibraryError("Unknown proxy profile.")
        with self._write():
            row = self._asset(session_id, asset_id)
            source = self._verify(self._original_path(row), row["size_bytes"], asset_id)
            settings = {"profile": profile, "version": PROXY_VERSION, "encoder": ffmpeg_identity()}
            cache_key = _key(settings)
            target = self._derived_path(asset_id, "proxy", cache_key)
            existing = self.db.execute("SELECT * FROM derived WHERE asset_id=? AND kind='proxy' AND cache_key=?",
                                       (asset_id, cache_key)).fetchone()
            if existing is not None:
                try:
                    self._verify(target, existing["size_bytes"], existing["sha256"])
                    return {"asset_id": asset_id, "cache_key": cache_key, "reused": True,
                            "size_bytes": existing["size_bytes"], "metadata": json.loads(existing["metadata"])}
                except LibraryError:
                    # Only disposable derived content is regenerated. The source
                    # must pass its own verification, above, on every operation.
                    pass
            if target.is_symlink():
                raise LibraryError("Proxy cache destination must not be a symlink.")
            self._purge_staging(self.cache)
            original_metadata = json.loads(row["metadata"])
            self._space(proxy_budget(original_metadata["duration_ms"], profile))
            fd, name = tempfile.mkstemp(prefix=".stage-", suffix=".mp4", dir=self.cache)
            os.close(fd)
            staged = Path(name)
            try:
                info = generate_proxy(source, staged, original_metadata, profile)
                self._verify(source, row["size_bytes"], asset_id)
                size = staged.stat().st_size
                sha = sha256_file(staged)
                with staged.open("rb") as file:
                    os.fsync(file.fileno())
                metadata = {**settings, **info, "purpose": "browsing_only"}
                staged.replace(target)
                _sync_directory(self.cache)
                self.db.execute("INSERT OR REPLACE INTO derived VALUES(?,?,?,?,?,?)",
                                (asset_id, "proxy", cache_key, size, sha, json.dumps(metadata)))
                return {"asset_id": asset_id, "cache_key": cache_key, "reused": False,
                        "size_bytes": size, "metadata": metadata}
            finally:
                staged.unlink(missing_ok=True)

    def prepare_transcript(self, session_id: str, asset_id: str, *, model: str = DEFAULT_ASR_MODEL,
                           language: str = "it") -> dict:
        # Cached weights only. Capture the precise local snapshot identity,
        # not its private absolute path. No inference or download on cache hit.
        options = validate_asr_settings({"model": model, "language": language, "allow_model_download": False})
        with self._write():
            row = self._asset(session_id, asset_id)
            source = self._verify(self._original_path(row), row["size_bytes"], asset_id)
            original_metadata = json.loads(row["metadata"])
            if not original_metadata["has_audio"] or original_metadata["duration_ms"] > MAX_ASR_DURATION_MS:
                raise LibraryError("Library ASR requires audio and a take of at most 30 minutes.")
            _check_local_runtime()
            snapshot = _local_model_directory(options["model"], allow_download=False)
            try:
                engine_version = importlib.metadata.version("mlx-whisper")
            except importlib.metadata.PackageNotFoundError:
                engine_version = "unknown"
            settings = {"model": model, "language": language, "version": ASR_CACHE_VERSION,
                        "snapshot": snapshot.name, "engine_version": engine_version}
            cache_key = _key(settings)
            target = self._derived_path(asset_id, "transcript", cache_key)
            existing = self.db.execute("SELECT * FROM derived WHERE asset_id=? AND kind='transcript' AND cache_key=?",
                                       (asset_id, cache_key)).fetchone()
            if existing is not None:
                try:
                    self._verify(target, existing["size_bytes"], existing["sha256"])
                    return {"asset_id": asset_id, "cache_key": cache_key, "reused": True,
                            "size_bytes": existing["size_bytes"], "metadata": json.loads(existing["metadata"])}
                except LibraryError:
                    pass
            if target.is_symlink():
                raise LibraryError("Transcript cache destination must not be a symlink.")
            self._purge_staging(self.cache)
            self._space(MAX_TRANSCRIPT_BYTES)
            if shutil.disk_usage(tempfile.gettempdir()).free < original_metadata["duration_ms"] * 32 + DISK_RESERVE_BYTES:
                raise LibraryError("Not enough temporary disk space for local ASR.")
            # Give the existing ASR adapter the exact local snapshot. Normalize
            # its public model label again, preventing path leakage in JSON.
            result = transcribe_video_local(source, model=str(snapshot.resolve()), language=language)
            result["model"] = model
            transcript = _session_transcript(result, media={"duration_ms": original_metadata["duration_ms"]})
            raw = json.dumps(transcript, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(raw) > MAX_TRANSCRIPT_BYTES:
                raise LibraryError("Trascrizione oltre il limite di 4 MiB.")
            self._verify(source, row["size_bytes"], asset_id)
            fd, name = tempfile.mkstemp(prefix=".stage-", suffix=".json", dir=self.cache)
            staged = Path(name)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(raw)
                    file.flush()
                    os.fsync(file.fileno())
                metadata = {**settings, "segment_count": len(transcript["segments"]),
                            "word_timestamps_available": transcript["word_timestamps_available"]}
                staged.replace(target)
                _sync_directory(self.cache)
                self.db.execute("INSERT OR REPLACE INTO derived VALUES(?,?,?,?,?,?)",
                                (asset_id, "transcript", cache_key, len(raw), hashlib.sha256(raw).hexdigest(),
                                 json.dumps(metadata)))
                return {"asset_id": asset_id, "cache_key": cache_key, "reused": False,
                        "size_bytes": len(raw), "metadata": metadata}
            finally:
                staged.unlink(missing_ok=True)

    def prepare_audio_qc(self, session_id: str, asset_id: str) -> dict:
        with self._write():
            row = self._asset(session_id, asset_id)
            source = self._verify(self._original_path(row), row["size_bytes"], asset_id)
            meta = json.loads(row["metadata"])
            if not meta["has_audio"] or meta["duration_ms"] > MAX_DURATION_MS:
                raise LibraryError("Analisi audio: serve audio e una durata massima di 30 minuti.")
            settings = {"version": QC_VERSION, "encoder": ffmpeg_identity(), "kind": "audio-qc"}
            key = _key(settings)
            target = self._derived_path(asset_id, "audio-qc", key)
            existing = self.db.execute("SELECT * FROM derived WHERE asset_id=? AND kind='audio-qc' AND cache_key=?",
                                       (asset_id, key)).fetchone()
            if existing is not None:
                try:
                    self._verify(target, existing["size_bytes"], existing["sha256"])
                    return {"asset_id": asset_id, "cache_key": key, "reused": True,
                            "metadata": json.loads(existing["metadata"])}
                except LibraryError:
                    pass
            if target.is_symlink():
                raise LibraryError("Destinazione analisi non sicura.")
            self._purge_staging(self.cache)
            self._space(MAX_QC_BYTES)
            result = measure_audio(source, meta["duration_ms"])
            raw = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
            if len(raw) > MAX_QC_BYTES:
                raise LibraryError("Analisi audio oltre il limite.")
            self._verify(source, row["size_bytes"], asset_id)
            fd, name = tempfile.mkstemp(prefix=".stage-", suffix=".json", dir=self.cache)
            staged = Path(name)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(raw)
                    file.flush()
                    os.fsync(file.fileno())
                metadata = {**settings, **{k: v for k, v in result.items() if k != "quiet_intervals"}}
                staged.replace(target)
                _sync_directory(self.cache)
                self.db.execute("INSERT OR REPLACE INTO derived VALUES(?,?,?,?,?,?)",
                                (asset_id, "audio-qc", key, len(raw), hashlib.sha256(raw).hexdigest(),
                                 json.dumps(metadata)))
                return {"asset_id": asset_id, "cache_key": key, "reused": False, "metadata": metadata}
            finally:
                staged.unlink(missing_ok=True)

    def prepare_face_track(self, session_id: str, asset_id: str) -> dict:
        """W2-C optional local face boxes over source time (no images, no identity)."""
        from pausio import face_track
        with self._write():
            row = self._asset(session_id, asset_id)
            source = self._verify(self._original_path(row), row["size_bytes"], asset_id)
            meta = json.loads(row["metadata"])
            if meta["duration_ms"] > face_track.MAX_DURATION_MS:
                raise LibraryError("Rilevamento volto: durata massima 30 minuti.")
            try:
                detector, detector_id = face_track.opencv_detector()
            except face_track.FaceTrackUnavailable as exc:
                raise LibraryError(str(exc)) from None
            settings = {"version": face_track.VERSION, "kind": "face-track", "method": face_track.METHOD,
                        "detector": detector_id, "encoder": ffmpeg_identity(),
                        "interval_ms": face_track.sample_interval(meta["duration_ms"])}
            key = _key(settings)
            target = self._derived_path(asset_id, "face-track", key)
            existing = self.db.execute("SELECT * FROM derived WHERE asset_id=? AND kind='face-track' AND cache_key=?",
                                       (asset_id, key)).fetchone()
            if existing is not None:
                try:
                    self._verify(target, existing["size_bytes"], existing["sha256"])
                    return {"asset_id": asset_id, "cache_key": key, "reused": True,
                            "metadata": json.loads(existing["metadata"])}
                except LibraryError:
                    pass
            if target.is_symlink():
                raise LibraryError("Destinazione analisi non sicura.")
            self._purge_staging(self.cache)
            self._space(face_track.MAX_TRACK_BYTES)
            width = meta.get("display_width") or meta.get("width")
            height = meta.get("display_height") or meta.get("height")
            try:
                doc = face_track.detect_track(source, duration_ms=meta["duration_ms"], display_w=width,
                                              display_h=height, library_input=True, detector=detector,
                                              detector_id=detector_id)
            except face_track.FaceTrackUnavailable as exc:
                raise LibraryError(str(exc)) from None
            raw = json.dumps(doc, allow_nan=False, separators=(",", ":")).encode()
            if len(raw) > face_track.MAX_TRACK_BYTES:
                raise LibraryError("Traccia volto oltre il limite.")
            self._verify(source, row["size_bytes"], asset_id)
            fd, name = tempfile.mkstemp(prefix=".stage-", suffix=".json", dir=self.cache)
            staged = Path(name)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(raw)
                    file.flush()
                    os.fsync(file.fileno())
                # Listing metadata: settings + coverage summary only (never per-sample boxes).
                metadata = {**settings, "sample_interval_ms": doc["sample_interval_ms"], "summary": doc["summary"]}
                staged.replace(target)
                _sync_directory(self.cache)
                self.db.execute("INSERT OR REPLACE INTO derived VALUES(?,?,?,?,?,?)",
                                (asset_id, "face-track", key, len(raw), hashlib.sha256(raw).hexdigest(),
                                 json.dumps(metadata)))
                return {"asset_id": asset_id, "cache_key": key, "reused": False, "metadata": metadata}
            finally:
                staged.unlink(missing_ok=True)

    def face_track(self, session_id: str, asset_id: str, cache_key: str) -> dict:
        from pausio import face_track
        path = self.derived_path(session_id, asset_id, "face-track", cache_key)
        if path.stat().st_size > face_track.MAX_TRACK_BYTES:
            raise LibraryError("Traccia volto oltre il limite.")
        try:
            return face_track.validate_track(json.loads(path.read_text(encoding="utf-8")))
        except ValueError as exc:
            raise LibraryError(str(exc)) from None

    def audio_qc(self, session_id: str, asset_id: str, cache_key: str) -> dict:
        path = self.derived_path(session_id, asset_id, "audio-qc", cache_key)
        if path.stat().st_size > MAX_QC_BYTES:
            raise LibraryError("Analisi audio oltre il limite.")
        return json.loads(path.read_text(encoding="utf-8"))

    def transcript(self, session_id: str, asset_id: str, cache_key: str) -> dict:
        row = self._asset(session_id, asset_id)
        path = self.derived_path(session_id, asset_id, "transcript", cache_key)
        if path.stat().st_size > MAX_TRANSCRIPT_BYTES:
            raise LibraryError("Transcript exceeds the private size limit.")
        return _session_transcript(json.loads(path.read_text(encoding="utf-8")),
                                   media={"duration_ms": json.loads(row["metadata"])["duration_ms"]})

    def derived_path(self, session_id: str, asset_id: str, kind: str, cache_key: str) -> Path:
        self._asset(session_id, asset_id)
        _digest(cache_key)
        row = self.db.execute("SELECT * FROM derived WHERE asset_id=? AND kind=? AND cache_key=?",
                              (asset_id, kind, cache_key)).fetchone()
        if row is None:
            raise LibraryError("Derived asset not found.")
        return self._verify(self._derived_path(asset_id, kind, cache_key), row["size_bytes"], row["sha256"])

    def clear_proxies(self, *, confirm: bool = False) -> dict:
        """Explicit library-wide, shared-cache cleanup; never deletes originals/ASR."""
        if type(confirm) is not bool:
            raise LibraryError("Cache cleanup requires explicit confirmation.")
        with self._write():
            rows = list(self.db.execute("SELECT * FROM derived WHERE kind='proxy'"))
            total = 0
            for row in rows:
                path = self._derived_path(row["asset_id"], "proxy", row["cache_key"])
                if path.is_symlink() or (path.exists() and not path.is_file()):
                    raise LibraryError("Unsafe proxy cache entry; no cleanup performed.")
                if path.exists():
                    total += path.stat().st_size
            if confirm:
                for row in rows:
                    self._derived_path(row["asset_id"], "proxy", row["cache_key"]).unlink(missing_ok=True)
                _sync_directory(self.cache)
                self.db.execute("DELETE FROM derived WHERE kind='proxy'")
            return {"proxy_count": len(rows), "bytes": total, "cleared": confirm}

    def workspace_path(self, session_id: str, asset_id: str, variant: str) -> Path:
        self._asset(session_id, asset_id)
        return _private_directory(_private_directory(_private_directory(self.workspaces / _id(session_id)) / _digest(asset_id)) / _id(variant))
