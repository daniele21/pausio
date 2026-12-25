"""Private, versioned local service descriptor; no media, secrets or URLs."""
from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path

NAME = "service.json"
MAX_DESCRIPTOR_BYTES = 1024


def publish(directory: Path, port: int) -> Path:
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid service port")
    destination = directory / NAME
    fd, name = tempfile.mkstemp(prefix=".service-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(json.dumps({"version": 1, "pid": os.getpid(), "port": port}).encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, destination)
    finally:
        Path(name).unlink(missing_ok=True)
    return destination


def discover(directory: Path) -> int:
    """Resolve only an owner-private regular file and a live local process."""
    path = directory / NAME
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_DESCRIPTOR_BYTES:
            raise ValueError("Invalid service descriptor")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError("Invalid service descriptor permissions")
        raw = stream.read(MAX_DESCRIPTOR_BYTES + 1)
    if len(raw) > MAX_DESCRIPTOR_BYTES:
        raise ValueError("Invalid service descriptor")
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {"version", "pid", "port"}
            or any(type(data[key]) is not int for key in data)
            or data["version"] != 1 or not 1 <= data["pid"] <= 2**31 - 1
            or not 1 <= data["port"] <= 65535):
        raise ValueError("Invalid service descriptor")
    if os.name == "posix":
        os.kill(data["pid"], 0)
    return data["port"]
