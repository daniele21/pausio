"""Private, bounded, session-owned audio and still-image assets, addressed by hash."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile

from . import sound_library
from .media_library import LibraryError, _digest, _label, _private_directory, _sync_directory
from .media import probe_audio, probe_image, probe_broll
from .video_overlays import VIDEO_EXTENSIONS, MAX_VIDEO_BYTES
from .image_overlays import IMAGE_EXTENSIONS, MAX_IMAGE_BYTES

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
MAX_AUDIO_BYTES = 64 * 1024**2
ROLES = {"music", "riser", "sfx", "voiceover", "image", "video"}



def catalog(lib, session):
    lib._require_session(session)
    rows = [dict(row) for row in lib.db.execute(
        "SELECT sha256, filename, label, role, size_bytes, duration_ms, width, height, provenance "
        "FROM composition_assets WHERE session_id=? ORDER BY label,sha256", (session,))]
    local = {r["sha256"] for r in rows}
    return rows + [r for sha,r in sound_library.shared_catalog(lib).items() if sha not in local]


def get(lib, session, sha):
    lib._require_session(session)
    row = lib.db.execute("SELECT * FROM composition_assets WHERE session_id=? AND sha256=?",
                         (session, _digest(sha))).fetchone()
    if row is None:
        item = next((r for r in sound_library.CATALOG.values() if r["sha256"] == sha), None)
        if item is None:
            raise LibraryError("Asset di composizione non importato in questa sessione.")
        return sound_library.shared_row(item)
    return dict(row)


def location(lib, session, row):
    lib._require_session(session)
    if row["filename"] != _digest(row["sha256"]) + row["suffix"] or row["suffix"] not in AUDIO_EXTENSIONS | IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
        raise LibraryError("Asset registry identity invalid.")
    if "brand_sound_id" in row:
        item = sound_library.lookup(row["brand_sound_id"])
        if item["sha256"] != row["sha256"]:
            raise LibraryError("Identità del suono non valida.")
        return sound_library.cache_dir(lib) / row["filename"]
    folder = _private_directory(_private_directory(lib.root / "composition") / session)
    return folder / row["filename"]


def path(lib, session, row):
    return lib._verify(location(lib, session, row), row["size_bytes"], row["sha256"])


def ingest(lib, session, filename, stream, size, role, *, provenance="user_supplied"):
    if provenance not in {"user_supplied", "created_for_user", "licensed_by_user"}:
        raise LibraryError("Dichiara i diritti di utilizzo dell’asset.")
    label = _label(filename)
    suffix = Path(label).suffix.lower()
    if not isinstance(role, str) or role not in ROLES or "/" in label or "\\" in label:
        raise LibraryError("Nome o ruolo asset non valido.")
    image = role == "image"
    video = role == "video"
    if suffix not in (IMAGE_EXTENSIONS if image else VIDEO_EXTENSIONS if video else AUDIO_EXTENSIONS):
        raise LibraryError("Formato non compatibile con il ruolo.")
    if type(size) is not int or not 0 < size <= (MAX_IMAGE_BYTES if image else MAX_VIDEO_BYTES if video else MAX_AUDIO_BYTES):
        raise LibraryError("Asset vuoto o troppo grande.")
    with lib._write():
        lib._require_session(session)
        lib._space(size)
        folder = _private_directory(_private_directory(lib.root / "composition") / session)
        fd, name = tempfile.mkstemp(prefix=".stage-", suffix=suffix, dir=folder)
        staged = Path(name)
        try:
            digest = hashlib.sha256()
            remaining = size
            with os.fdopen(fd, "wb") as target:
                while remaining:
                    chunk = stream.read(min(1024**2, remaining))
                    if not chunk or len(chunk) > remaining:
                        raise LibraryError("Importazione asset interrotta.")
                    target.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
                target.flush()
                os.fsync(target.fileno())
            sha = digest.hexdigest()
            known = lib.db.execute("SELECT * FROM composition_assets WHERE session_id=? AND sha256=?", (session, sha)).fetchone()
            if known:
                path(lib, session, dict(known))
                if known["role"] != role:
                    raise LibraryError("Asset già presente con un ruolo diverso.")
                return dict(known)
            shared = sound_library.shared_catalog(lib).get(sha)
            if shared and shared["role"] == role:
                path(lib,session,shared)
                return shared
            if video:
                info = probe_broll(staged)
                width, height, duration = info.width, info.height, info.duration_ms
            else:
                width, height = probe_image(staged, restricted=True) if image else (None, None)
                duration = None if image else probe_audio(staged, restricted=True)
            basename = sha + suffix
            final = folder / basename
            if final.exists() or final.is_symlink():
                lib._verify(final, size, sha)
            else:
                os.link(staged, final)
            _sync_directory(folder)
            lib.db.execute("INSERT INTO composition_assets VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (session, sha, basename, label, role, size, duration, width, height, provenance, suffix))
            return get(lib, session, sha)
        finally:
            staged.unlink(missing_ok=True)
