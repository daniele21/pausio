"""Decoding of bounded agent asset uploads (pausio_import_montage_asset).

New bytes then travel through Studio's existing validated composition-asset
importer; no arbitrary URL, local path, FFmpeg expression or subprocess.
"""
from __future__ import annotations

import base64
import binascii
import re

MAX_AGENT_BYTES = 512 * 1024
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
_AUDIO_SUFFIXES = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
_NAME = re.compile(r"^[^/\\\x00-\x1f\x7f]{1,160}$")
_RIGHTS = frozenset({"created_for_user", "user_supplied", "licensed_by_user"})


class AssetToolError(ValueError):
    """Untrusted MCP asset request is rejected before touching Studio."""


def decode_media(arguments: dict, kind: str) -> tuple[bytes, str]:
    """Transport-size cap below the MCP stdio line budget (~1MB)."""
    name = arguments["filename"]
    if (type(name) is not str or not _NAME.fullmatch(name) or
        not name.lower().endswith(_IMAGE_SUFFIXES if kind == "image" else (".mp4",".mov") if kind == "video" else _AUDIO_SUFFIXES)):
        raise AssetToolError("Invalid media filename or extension")
    if type(arguments["origin"]) is not str or arguments["origin"] not in _RIGHTS:
        raise AssetToolError("Declare generated, user-owned or licensed asset provenance")
    raw = arguments["data_base64"]
    if type(raw) is not str or not 4 <= len(raw) <= 4*((MAX_AGENT_BYTES+2)//3):
        raise AssetToolError("Media payload is empty or exceeds the 512 KiB MCP limit")
    try:
        payload = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise AssetToolError("Invalid base64 media payload") from exc
    if not payload or len(payload)>MAX_AGENT_BYTES:
        raise AssetToolError("Media bytes exceed the 512 KiB MCP limit")
    return payload, name


