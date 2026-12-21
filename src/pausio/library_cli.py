"""Explicit local-only acquisition and preparation commands."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path

from pausio.library_media import PROXY_PROFILES
from pausio.media import MediaError, probe
from pausio.local_asr import LocalASRError, DEFAULT_ASR_MODEL, ASR_MODELS, LANGUAGES
from pausio.media_library import MediaLibrary, LibraryError, GIB, MAX_BATCH, _id
from pausio.studio import StudioWorkspace, run_studio


def add_library_parser(commands: argparse._SubParsersAction) -> None:
    library = commands.add_parser("library", help="Manage local recording sessions and video proxies")
    library.add_argument("--data-dir", type=Path, help="Dedicated private library directory (0700)")
    library.add_argument("--max-gib", type=int, default=8, help="Per-video import cap, 1–64 GiB (default 8)")
    action = library.add_subparsers(dest="library_action", required=True)
    create = action.add_parser("create", help="Create a named recording session")
    create.add_argument("session")
    create.add_argument("--title")
    action.add_parser("list", help="List recording sessions")
    add = action.add_parser("add", help="Import one or more local video takes (max 32 per call)")
    add.add_argument("session")
    add.add_argument("files", nargs="+", type=Path)
    show = action.add_parser("show", help="List takes and available prepared assets")
    show.add_argument("session")
    prepare = action.add_parser("prepare", help="Generate/reuse original-source proxy files locally")
    prepare.add_argument("session")
    prepare.add_argument("--asset", action="append", help="Full SHA-256; repeat to select multiple takes")
    prepare.add_argument("--profile", choices=tuple(PROXY_PROFILES), default="720p")
    prepare.add_argument("--transcribe", action="store_true", help="Also cache MLX ASR using already-downloaded weights")
    prepare.add_argument("--model", default=DEFAULT_ASR_MODEL, choices=ASR_MODELS)
    prepare.add_argument("--language", default="it", choices=sorted(LANGUAGES))
    path = action.add_parser("path", help="Explicitly return a verified local media path")
    path.add_argument("session")
    path.add_argument("asset")
    keys = path.add_mutually_exclusive_group()
    keys.add_argument("--proxy-key", help="Proxy cache key from show or prepare (omit for original)")
    keys.add_argument("--transcript-key", help="Transcript cache key from show or prepare")
    clear = action.add_parser("clear-proxies", help="Inspect or explicitly clear shared disposable proxy cache")
    clear.add_argument("--confirm", action="store_true", help="Delete proxies for all sessions (not originals or transcripts)")
    launch = action.add_parser("open", help="Open one take in a persistent independent v10 Studio workspace")
    launch.add_argument("session")
    launch.add_argument("asset")
    launch.add_argument("--variant", default="default", help="Independent editing workspace ID")
    launch.add_argument("--transcript-key", help="Explicit cached transcript to attach if no prior transcript exists")
    launch.add_argument("--port", type=int, default=8765)
    launch.add_argument("--no-open", action="store_true")


def _batch(items, operation) -> tuple[dict, int]:
    if not 1 <= len(items) <= MAX_BATCH:
        raise LibraryError(f"Select 1–{MAX_BATCH} items per command.")
    results = []
    failed = 0
    for item in items:
        try:
            results.append({"ok": True, **operation(item)})
        except (ValueError, LocalASRError, MediaError, OSError, sqlite3.Error) as exc:
            failed += 1
            # OS/decoder errors may contain private paths. Do not expose them
            # from library batch diagnostics.
            message = str(exc) if isinstance(exc, (LibraryError, LocalASRError)) else (
                "Media validation/encoding failed." if isinstance(exc, MediaError)
                else "Local filesystem or database operation failed.")
            results.append({"ok": False, "item": item.name if isinstance(item, Path) else item,
                            "error": message})
    return {"results": results, "failed": failed}, 2 if failed else 0


def open_take(library: MediaLibrary, session: str, asset: str, variant: str,
              transcript_key: str | None = None) -> StudioWorkspace:
    """Open the canonical Studio editor, not a second editing implementation."""
    source = library.original(session, asset)
    directory = library.workspace_path(session, asset, _id(variant))
    workspace = StudioWorkspace(data_dir=directory)
    try:
        # Never silently replace an existing edit or repair failed recovery.
        if workspace.recovery_warning:
            raise LibraryError("Workspace recovery warning; inspect the saved project before reopening.")
        if workspace.tape is not None:
            if workspace.media_sha256 != asset:
                raise LibraryError("Workspace contains a different original. Use another variant ID.")
            if transcript_key is not None and workspace.transcript is None:
                transcript = library.transcript(session, asset, transcript_key)
                workspace.store.save(workspace.tape, workspace.source, transcript=transcript)
                workspace.transcript = transcript
            return workspace
        label = next(t["label"] for t in library.list_media(session) if t["asset_id"] == asset)
        # Registry may reuse identically-hashed bytes first imported with a
        # different extension. The staged suffix follows the verified asset.
        candidate, _ = workspace.begin_import(source.name)
        try:
            # Workspace and library share a storage root. A hardlink only
            # creates a second directory entry, not a second copy of the media.
            # Existing Studio writes new files; it never mutates its source.
            os.link(source, candidate)
            info = probe(candidate)
            workspace.finish_import(candidate, label, info, asset)
        except BaseException:
            workspace.abort_import(candidate)
            raise
        if transcript_key is not None:
            transcript = library.transcript(session, asset, transcript_key)
            workspace.store.save(workspace.tape, workspace.source, transcript=transcript)
            workspace.transcript = transcript
        return workspace
    except BaseException:
        workspace.close()
        raise


def run_library(args: argparse.Namespace) -> int:
    if not 1 <= args.max_gib <= 64:
        raise LibraryError("--max-gib must be between 1 and 64.")
    workspace = None
    with MediaLibrary(args.data_dir, max_asset_bytes=args.max_gib * GIB) as library:
        action = args.library_action
        status = 0
        if action == "create":
            result = library.create_session(args.session, args.title)
        elif action == "list":
            result = library.list_sessions()
        elif action == "add":
            result, status = _batch(args.files, lambda file: library.import_video(args.session, file))
        elif action == "show":
            result = library.list_media(args.session)
        elif action == "prepare":
            assets = args.asset if args.asset else [row["asset_id"] for row in library.list_media(args.session)]
            result, status = _batch(assets, lambda asset: library.prepare_proxy(args.session, asset, args.profile))
            if args.transcribe:
                transcripts, asr_status = _batch(assets, lambda asset: library.prepare_transcript(
                    args.session, asset, model=args.model, language=args.language))
                result["transcripts"] = transcripts["results"]
                result["failed"] += transcripts["failed"]
                status = max(status, asr_status)
        elif action == "path":
            if args.proxy_key:
                kind, path = "proxy", library.derived_path(args.session, args.asset, "proxy", args.proxy_key)
            elif args.transcript_key:
                kind, path = "transcript", library.derived_path(args.session, args.asset, "transcript", args.transcript_key)
            else:
                kind, path = "original", library.original(args.session, args.asset)
            result = {"path": str(path), "kind": kind}
        elif action == "clear-proxies":
            result = library.clear_proxies(confirm=args.confirm)
        elif action == "open":
            workspace = open_take(library, args.session, args.asset, args.variant, args.transcript_key)
        else:
            raise LibraryError("Unknown library action.")
    if workspace is not None:
        run_studio(port=args.port, open_browser=not args.no_open, workspace=workspace, library_directory=args.data_dir)
        return 0
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return status
