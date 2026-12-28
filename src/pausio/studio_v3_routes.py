"""Single registration point for the v3 HTTP routes (`/api/v3/*`, `/studio`).

Frozen M0 wiring (docs/PRODUCTION_TREE_API.md §2). ``studio.py`` delegates
every ``/api/v3/`` request here; route handlers call
``production_tree_service`` so HTTP and MCP share one implementation. Tracks
add behaviour in the service, never new ad-hoc branches in ``studio.py``.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import production_tree_service as service
from .media_library import LibraryError
from .production_contract import ProductionError

MAX_QUERY_CHARS = 400

# (method, path after /api/v3/) -> service function name.
ROUTES: dict[tuple[str, str], str] = {
    ("GET", "projects"): "list_projects",
    ("POST", "projects"): "create_project",
    ("GET", "tree"): "get_tree",
    ("GET", "node"): "get_node",
    ("POST", "brief"): "save_brief",
    ("POST", "propose"): "propose",
    ("POST", "derive"): "derive",
    ("POST", "status"): "set_status",
    ("POST", "undo"): "undo",
    ("POST", "compare"): "compare",
    ("POST", "render"): "render",
    ("GET", "queue"): "get_queue",
    ("POST", "queue/cancel"): "cancel_render",
    ("POST", "evidence"): "get_evidence",
    ("POST", "readiness"): "get_readiness",
    ("GET", "requests"): "list_requests",
    ("POST", "requests"): "create_request",
    ("POST", "requests/cancel"): "cancel_request",
    ("POST", "finals/approve"): "approve_finals",
    ("POST", "finals/export"): "export_finals",
    ("POST", "settings"): "save_settings",
    ("POST", "takes/prepare"): "prepare_takes",
}
# Human approval must come from the Studio page itself: an Origin header is
# mandatory (not merely "matching when present").
REQUIRE_ORIGIN = frozenset({"approve_finals", "create_request", "cancel_request", "undo", "create_project",
                            "save_settings"})
INT_QUERY_ARGS = frozenset({"since_version"})
LIST_QUERY_ARGS = frozenset({"sections"})


def _error(handler: Any, exc: ProductionError) -> None:
    handler._json(exc.http_status, exc.to_dict())


def _query_args(handler: Any) -> dict:
    raw = urlsplit(handler.path).query
    if len(raw) > MAX_QUERY_CHARS:
        raise ProductionError("invalid_argument", "Query troppo lunga.")
    if not raw:
        return {}
    try:
        query = parse_qs(raw, strict_parsing=True)
    except ValueError as exc:
        raise ProductionError("invalid_argument", "Query non valida.") from exc
    if any(len(v) != 1 for v in query.values()):
        raise ProductionError("invalid_argument", "Parametri duplicati nella query.")
    args: dict[str, Any] = {}
    for key, (value,) in query.items():
        if key in INT_QUERY_ARGS:
            if not value.isdigit() or len(value) > 12:
                raise ProductionError("invalid_argument", f"{key} deve essere un intero.")
            args[key] = int(value)
        elif key in LIST_QUERY_ARGS:
            args[key] = [part for part in value.split(",") if part]
        else:
            args[key] = value
    return args


def _same_origin_get(handler: Any) -> bool:
    host = "http://" + handler.headers["Host"]
    return (handler.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")
            and handler.headers.get("Origin") in (None, host))


def handle(handler: Any, method: str, path: str, *, headers_only: bool = False) -> None:
    """Dispatch one `/api/v3/...` request. POST CSRF checks already ran."""
    action = path.removeprefix("/api/v3/")
    studio = handler.server.library_studio
    try:
        if method == "GET" and not _same_origin_get(handler):
            raise ProductionError("forbidden", "Origine non autorizzata.")
        if method == "GET" and action == "media":
            _media(handler, studio, headers_only)
            return
        if headers_only:
            raise ProductionError("invalid_argument", "HEAD supportato solo per i media.")
        name = ROUTES.get((method, action))
        if name is None:
            raise ProductionError("not_found", "Endpoint v3 non trovato.")
        if name in REQUIRE_ORIGIN and handler.headers.get("Origin") != "http://" + handler.headers["Host"]:
            raise ProductionError("forbidden", "Questa azione va eseguita dalla pagina di Studio.")
        if method == "GET":
            if handler.headers.get("X-Pausio-Client") != "studio":
                raise ProductionError("forbidden", "Client Studio richiesto.")
            args = _query_args(handler)
        else:
            args = handler._read_json()
        result = getattr(service, name)(studio, args)
        handler._json(200, result)
    except ProductionError as exc:
        _error(handler, exc)
    except LibraryError as exc:
        _error(handler, ProductionError("validation", str(exc)[:300]))
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError):
        _error(handler, ProductionError("internal", "Errore interno. Controlla il terminale di Pausio."))


def _media(handler: Any, studio: Any, headers_only: bool) -> None:
    args = _query_args(handler)
    target, mime, download_name = service.media_target(studio, args)
    target = Path(target)
    if target.is_symlink() or not target.is_file():
        raise ProductionError("not_found", "Media non disponibile: rigenera l'anteprima.")
    handler._stream_media(target, target.stat().st_size, headers_only,
                          exported=download_name is not None,
                          audio_mime=mime if mime.startswith("audio/") else None)


def serve_page(handler: Any, static_dir: Path) -> None:
    """Serve the compiled v3 single-page app at `/studio`."""
    workflow_dir = (static_dir / "workflow").resolve()
    target = workflow_dir / "studio.html"
    if target.is_symlink() or not target.is_file() or not str(target).startswith(str(workflow_dir) + os.sep):
        handler._failed(404, "Studio v3 non compilato. Esegui `npm run build` in studio_web.")
        return
    try:
        handler._send_bytes(200, target.read_bytes(), "text/html; charset=utf-8")
    except OSError:
        handler._failed(500, "Pagina Studio non disponibile.")
