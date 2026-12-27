"""Pinned Moltisanti WAV catalogue. Only the operator can select the Drive mirror."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import stat
import tempfile
import wave
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from .media_library import LibraryError, _private_directory, _sync_directory

DRIVE_ENV = "PAUSIO_DRIVE_VIDEO_ASSETS"
CATALOG = {
    a["id"]: a
    for a in json.loads(
        Path(__file__).with_name("moltisanti_sounds.json").read_text(encoding="utf-8")
    )["assets"]
}
MAX_WAV = 18 * 1024**2


def relative_path(item):
    effects = "Libreria effetti sonori"
    key = item["id"]
    if item["role"] == "music":
        parts = ("Libreria musicale", "WAV")
    elif key.startswith("R"):
        parts = (effects, "Riser", "Dry" if key.endswith("-D") else "With Impact")
    elif key.startswith("U"):
        parts = (effects, "UI & Motion Sound Effects", key_category(key))
    else:
        parts = (effects, "WAV")
    return (*parts, item["filename"])


def key_category(key):
    return "Minimal" if key.endswith("-M") else "Expressive"


def lookup(key):
    if not isinstance(key, str) or key not in CATALOG:
        raise LibraryError("Suono sconosciuto.")
    return CATALOG[key]


def cache_dir(lib):
    return _private_directory(lib.root / "brand-sounds-v1")


def filename(item):
    return item["sha256"] + ".wav"


def verified(root, parts, item):
    # No user-supplied path components. Open relative to pinned directories,
    # including the final file, without following links or blocking on FIFOs.
    with ExitStack() as stack:
        directory = None
        for part in (root, *parts[:-1]):
            directory = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
            )
            stack.callback(os.close, directory)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or not 44 < info.st_size <= MAX_WAV
                or info.st_size != item["size_bytes"]
            ):
                raise LibraryError("File audio non valido.")
            data = stream.read(MAX_WAV + 1)
    if len(data) != info.st_size or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise LibraryError("Integrità WAV non valida.")
    with wave.open(io.BytesIO(data)) as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (48000, 2, 2):
            raise LibraryError("Formato audio non valido.")
        # Match the renderer, which accepts only complete milliseconds.
        if wav.getnframes() // 48 != item["duration_ms"]:
            raise LibraryError("Durata WAV incoerente con il catalogo.")
    return data


def cached(lib, item):
    try:
        return verified(cache_dir(lib), (filename(item),), item)
    except OSError:
        raise LibraryError("Suono non disponibile. Sincronizza il Brand Kit.") from None


def sync(lib, progress=None):
    source = Path(os.environ.get(DRIVE_ENV, ""))
    if not source.is_absolute() or not source.is_dir() or source.is_symlink():
        raise LibraryError(
            "Configura PAUSIO_DRIVE_VIDEO_ASSETS sulla cartella locale 05 — Video Assets."
        )
    folder = cache_dir(lib)
    report = {"added": [], "unchanged": [], "failed": {}}
    for index, (key, item) in enumerate(CATALOG.items()):
        if progress is not None:
            progress(index)
        try:
            cached(lib, item)
        except LibraryError:
            pass
        else:
            report["unchanged"].append(key)
            continue
        try:
            data = verified(source, relative_path(item), item)
            lib._space(len(data))
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
                try:
                    temp.write(data)
                    temp.flush()
                    os.fsync(temp.fileno())
                    temp.close()
                    os.replace(temp.name, folder / filename(item))
                    _sync_directory(folder)
                finally:
                    Path(temp.name).unlink(missing_ok=True)
            report["added"].append(key)
        except FileNotFoundError:
            report["failed"][key] = "missing"
        except (OSError, LibraryError, wave.Error, EOFError):
            report["failed"][key] = "invalid_or_unavailable"
    return report


def shared_row(item):
    return {
        "brand_sound_id": item["id"],
        "sha256": item["sha256"],
        "filename": filename(item),
        "label": item["id"] + " · " + item["name"],
        "role": item["role"],
        "size_bytes": item["size_bytes"],
        "duration_ms": item["duration_ms"],
        "height": None,
        "width": None,
        "provenance": "created_for_user",
        "suffix": ".wav",
    }


@lru_cache(maxsize=256)
def _verified_entry(folder, key, digest, stamp):
    """Memoize only a boolean by file identity. Playback/render always verify again."""
    try:
        item = lookup(key)
        if item["sha256"] != digest:
            return False
        verified(folder, (filename(item),), item)
        return True
    except (LibraryError, OSError, wave.Error, EOFError):
        return False


def shared_catalog(lib):
    # Only the pinned manifest grants access. Never scan arbitrary media or
    # infer availability from an unverified caller-provided filename.
    folder = lib.root / "brand-sounds-v1"
    if not folder.is_dir() or folder.is_symlink():
        return {}
    result = {}
    for item in CATALOG.values():
        try:
            info = (folder / filename(item)).lstat()
        except OSError:
            continue
        stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if (
            stat.S_ISREG(info.st_mode)
            and info.st_size == item["size_bytes"]
            and _verified_entry(folder, item["id"], item["sha256"], stamp)
        ):
            result[item["sha256"]] = shared_row(item)
    return result


def inventory(lib):
    available = shared_catalog(lib)
    rows = []
    for item in CATALOG.values():
        row = {k: v for k, v in item.items() if k not in ("sha256", "filename")}
        row["cached"] = item["sha256"] in available
        if row["cached"]:
            row.update(asset_id=item["sha256"], asset_filename=filename(item))
        rows.append(row)
    return rows


class SoundSync:
    """One bounded job per Studio, independent of render and session DB locks."""

    def __init__(self):
        self.state = {"status": "idle"}
        self.worker = None

    def start(self, studio, scope):
        import threading

        if self.state["status"] == "running":
            return
        if not Path(os.environ.get(DRIVE_ENV, "")).is_absolute():
            raise LibraryError("Configura PAUSIO_DRIVE_VIDEO_ASSETS prima di sincronizzare.")
        self.state = {"status": "running", "done": 0}
        self.worker = threading.Thread(
            target=self._run, args=(studio, scope), name="pausio-sound-sync", daemon=True
        )
        try:
            self.worker.start()
        except RuntimeError as exc:
            self.state = {"status": "failed"}
            raise LibraryError("Avvio sincronizzazione non riuscito.") from exc

    def _run(self, studio, scope):
        def progress(done):
            with studio.lock:
                if studio.closed or (scope is not None and studio.access.scope != scope):
                    raise LibraryError("Sincronizzazione interrotta.")
                self.state = {"status": "running", "done": done}

        try:
            with studio.library() as lib:
                result = sync(lib, progress)
            final = {"status": "done", **result}
        except (LibraryError, OSError, sqlite3.Error):
            # Never include a path, OS error or cloud-provider details in the response.
            final = {"status": "failed"}
        with studio.lock:
            self.state = final
