"""Pausio Studio: local-only HTTP server for Studio v3 and `/capture`.

Serves the compiled Studio v3 app at `/` (alias `/studio`), the `/api/v3/*`
production-tree routes, the take upload and AI Director grant actions under
`/api/library/*`, and the static mobile capture page. No cloud dependency or
shell commands; never expose this HTTP listener beyond loopback.
"""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
import signal
import sqlite3
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from pausio.media import MediaError
from pausio.project_commands import ProjectFormatError
from pausio.studio_library import SessionStudio
from pausio import studio_v3_routes
from pausio.media_library import LibraryError, DEFAULT_MAX_BYTES
from pausio.studio_persistence import StudioSessionStore, default_studio_directory

MAX_JSON_BYTES = 4 * 1024 * 1024
# Local transport budgets. A hosted MCP gateway must enforce independent edge
# authentication, quotas and DDoS controls; Studio remains loopback-only.
MAX_ACTIVE_CONNECTIONS = 24
SOCKET_IDLE_TIMEOUT_S = 15
STUDIO_LISTEN_BACKLOG = 32
LIBRARY_UPLOAD_DEADLINE_S = 3600
# Static pages besides the v3 app (`/`, `/studio`, `/assets/*`).
ASSETS = {
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/capture": ("capture.html", "text/html; charset=utf-8"),
    "/capture.html": ("capture.html", "text/html; charset=utf-8"),
    "/capture.css": ("capture.css", "text/css; charset=utf-8"),
    "/capture.js": ("capture.js", "text/javascript; charset=utf-8"),
}
# Hashed Vite bundles of the v3 app (studio_static/app/assets).
APP_ASSET_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
}
# Pages of the removed editors: redirected to `/` (Studio v3).
REMOVED_PAGES = frozenset({"/index.html", "/library", "/library/", "/workflow", "/workflow/"})
STATIC_DIR = Path(__file__).resolve().parent / "studio_static"


class StudioError(ValueError):
    """A user-recoverable Studio action error."""


class StudioWorkspace:
    """Private Studio data directory, single-process lock and service descriptor.

    The v10 single-source editor that lived here (``/`` before the switch,
    ``/api/state``, ``/api/command``, ``/api/jobs`` …) was removed when Studio
    v3 became the only UI (docs/DECISIONS.md › Switch to v3 at ``/``). Existing
    v10 recovery folders are never touched here: ``pausio migrate-legacy``
    (``legacy_migrate.py``) converts them into v11 projects.
    """

    def __init__(self, *, data_dir: Path | None = None) -> None:
        self.store = StudioSessionStore(data_dir) if data_dir is not None else None
        self._tmp = None if self.store else tempfile.TemporaryDirectory(prefix="pausio-studio-")
        self.directory = self.store.directory if self.store else Path(self._tmp.name)

    def close(self) -> None:
        # Persistent data is deleted only by an explicit user action, never
        # implicitly when the user closes the browser/server.
        if self._tmp is not None:
            self._tmp.cleanup()
        if self.store:
            self.store.close()


class StudioServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = STUDIO_LISTEN_BACKLOG

    def __init__(self, address: tuple[str, int], workspace: StudioWorkspace, library_directory: Path | None = None):
        self.workspace = workspace
        self.library_studio = SessionStudio(library_directory)
        self._client_slots = threading.BoundedSemaphore(MAX_ACTIVE_CONNECTIONS)
        super().__init__(address, StudioHandler)

    def server_close(self):
        self.library_studio.close()
        super().server_close()

    def get_request(self):
        # A stalled request must not hold a worker forever. Normal media
        # uploads are streamed; the timeout applies to each socket operation.
        sock, peer = super().get_request()
        sock.settimeout(SOCKET_IDLE_TIMEOUT_S)
        return sock, peer

    def process_request(self, request, client_address):
        # ThreadingHTTPServer is otherwise unbounded. Reject excess local
        # connections before allocating another request-handler thread.
        if not self._client_slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._client_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._client_slots.release()


class StudioHandler(BaseHTTPRequestHandler):
    server: StudioServer
    protocol_version = "HTTP/1.1"

    def handle_one_request(self) -> None:
        """Close idle/aborted browser connections without a server traceback.

        Browsers may cancel or reset an HTTP/1.1 keep-alive socket while Studio
        is waiting for its next request or writing a response. These are
        transport-level disconnects, not application errors; all other
        exceptions still propagate for diagnosis.
        """
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError):
            self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:
        # Do not print full video paths, transcript text or other private content.
        # `path` is absent when a socket times out before the request line is parsed.
        if getattr(self, "path", "").startswith("/api/"):
            return
        super().log_message(format, *args)

    def _headers(self, code: int, size: int, mime: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self'; script-src 'self'; "
            "style-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )

    def _send_bytes(self, code: int, data: bytes, mime: str) -> None:
        self._headers(code, len(data), mime)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code: int, value: object) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self._send_bytes(code, data, "application/json; charset=utf-8")

    def _failed(self, code: int, message: str) -> None:
        self._json(code, {"error": message})

    def _check_local_host(self) -> bool:
        # Host-based validation prevents a malicious Internet domain from
        # DNS-rebinding into local Studio and reading /api/state or /api/media.
        # Neither Origin nor a custom client header protects GET requests.
        port = self.server.server_port
        supplied = self.headers.get("Host", "")
        if supplied not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            self.close_connection = True
            if self.command == "HEAD":
                # HTTP HEAD responses cannot have a message body.
                self._headers(403, 0, "application/json; charset=utf-8")
                self.end_headers()
            else:
                self._failed(403, "Host non autorizzato.")
            return False
        return True

    def _check_post_security(self) -> None:
        if self.headers.get("X-Pausio-Client") != "studio":
            raise StudioError("Richiesta non autorizzata.")
        origin = self.headers.get("Origin")
        # The allowed Host has already been checked. Match that exact origin;
        # localhost and 127.0.0.1 must not silently become cross-origin.
        valid = "http://" + self.headers["Host"]
        if origin is not None and origin != valid:
            raise StudioError("Origine non autorizzata.")
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip()
        if content_type not in {"application/json", "application/octet-stream"}:
            raise StudioError("Formato della richiesta non supportato.")

    def _content_length(self, maximum: int) -> int:
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError as exc:
            raise StudioError("Content-Length richiesto.") from exc
        if not 0 < size <= maximum:
            raise StudioError("File o richiesta vuota oppure troppo grande.")
        return size

    def _read_json(self) -> dict:
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise StudioError("È richiesto JSON.")
        raw = self.rfile.read(self._content_length(MAX_JSON_BYTES))
        try:
            result = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StudioError("JSON non valido.") from exc
        if not isinstance(result, dict):
            raise StudioError("È richiesto un oggetto JSON.")
        return result

    def do_POST(self) -> None:
        if not self._check_local_host():
            return
        try:
            self._check_post_security()
            path = urlsplit(self.path).path
            if path.startswith("/api/v3/"):
                studio_v3_routes.handle(self, "POST", path)
                return
            if path.startswith("/api/library/"):
                self._library_post(path.removeprefix("/api/library/"))
                return
            self._failed(404, "Endpoint non trovato.")
        except (StudioError, MediaError) as exc:
            self._failed(409 if "in corso" in str(exc) or "Versione" in str(exc) else 400, str(exc))
        except Exception:
            self._failed(500, "Errore interno. Controlla il terminale di Pausio.")

    def _library_post(self, action: str) -> None:
        """The library actions Studio v3, `/capture` and the MCP bridge still use.

        Upload of takes (and of composition assets, kept for the v3 «Inserti»
        editor), clearing shared proxies, the project brand kits, the
        project-scoped AI Director grant and the MCP ``session-tools``
        dispatch. Every other ``/api/library/*`` action belonged to the
        removed `/library` and workflow v2 editors.
        """
        service = self.server.library_studio
        try:
            if action in ("upload", "composition-upload"):
                if self.headers.get("Content-Type") != "application/octet-stream":
                    raise LibraryError("Upload video non valido.")
                if action == "composition-upload" and self.headers.get("Origin") != "http://" + self.headers["Host"]:
                    raise LibraryError("Importa gli asset direttamente da Studio.")
                size = self._content_length(DEFAULT_MAX_BYTES if action == "upload" else 32 * 1024**2)
                deadline = time.monotonic() + LIBRARY_UPLOAD_DEADLINE_S
                # read1 returns after at most one underlying socket read; a
                # slow streaming client cannot reset the wall-time budget.
                def read_chunk(amount):
                    if time.monotonic() >= deadline:
                        raise LibraryError("Tempo massimo di importazione superato.")
                    return self.rfile.read1(amount)
                from types import SimpleNamespace
                result = service.import_stream(self.headers.get("X-Pausio-Session", ""),
                                               unquote(self.headers.get("X-Filename", "")), SimpleNamespace(read=read_chunk), size,
                                               role=self.headers.get("X-Pausio-Role", "") if action == "composition-upload" else None)
            elif action in ("grant-session", "revoke-session", "session-tools"):
                body = self._read_json()
                with service.lock:
                    if action == "session-tools":
                        result = service.access.handle(service, body)
                    elif self.headers.get("Origin") != "http://" + self.headers["Host"]:
                        raise LibraryError("Consenso richiesto direttamente da Studio.")
                    elif action == "grant-session":
                        # Studio v3 grants only the project-scoped AI Director
                        # (every take); variant-bound grants left with /library.
                        if not isinstance(body, dict) or "project" not in body:
                            raise LibraryError("Studio concede solo l'accesso AI Director di progetto.")
                        result = service.access.grant(service, body)
                    else:
                        service._keys(body, ())
                        result = service.access.revoke()
                if action == "session-tools":
                    from .sound_quality_service import QualityRequest
                    if isinstance(result, QualityRequest):
                        result = result.run(service, service.access)
            elif action == "clear-proxies":
                result = service.mutate(action, self._read_json())
            elif action in ("brand-profiles", "brand-profile-save", "brand-profile-delete"):
                # Project brand kits (read by pausio_get_brand_kit and look
                # proposals); kept for the v3 «Risorse › Brand kit» screen.
                from pausio import editorial_workflow_service as wf_service
                handler = {"brand-profiles": wf_service.list_brand_profiles,
                           "brand-profile-save": wf_service.save_brand_profile,
                           "brand-profile-delete": wf_service.delete_brand_profile}[action]
                result = handler(service, self._read_json())
            else:
                self._failed(404, "Endpoint libreria non trovato.")
                return
            self._json(200, result)
        except (LibraryError, ProjectFormatError, StudioError) as exc:
            self._failed(409 if "in corso" in str(exc) or "Versione" in str(exc) or "busy" in str(exc) else 400, str(exc))
        except (MediaError, OSError, sqlite3.Error, TypeError, ValueError):
            self._failed(400, "Operazione libreria non riuscita; riprova o verifica il file.")

    def _redirect_home(self) -> None:
        # Removed editors (v10 `/index.html`, `/library`, workflow v2
        # `/workflow`) now land on Studio v3. Old query strings (session,
        # variant) have no v3 meaning and are dropped.
        self.send_response(308)
        self.send_header("Location", "/")
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _app_asset(self, path: str) -> None:
        asset_name = path.removeprefix("/assets/")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", asset_name):
            self._failed(404, "Asset non trovato.")
            return
        mime = APP_ASSET_TYPES.get(Path(asset_name).suffix.lower(), "")
        if not mime:
            self._failed(404, "Tipo asset non consentito.")
            return
        assets_dir = (STATIC_DIR / "app" / "assets").resolve()
        target = (assets_dir / asset_name).resolve()
        if not str(target).startswith(str(assets_dir) + os.sep):
            self._failed(403, "Percorso asset non consentito.")
            return
        if target.is_symlink() or not target.is_file():
            self._failed(404, "Studio non compilato. Esegui la build di studio_web.")
            return
        try:
            self._send_bytes(200, target.read_bytes(), mime)
        except OSError:
            self._failed(500, "Asset Studio non disponibile.")

    def do_GET(self) -> None:
        if not self._check_local_host():
            return
        path = urlsplit(self.path).path
        if path == "/favicon.ico":
            # Browsers request this even without a declared icon. A deliberately
            # empty response avoids a misleading 404 without adding new assets.
            self._headers(204, 0, "image/x-icon")
            self.end_headers()
            return
        if path in ("/", "/studio", "/studio/"):
            studio_v3_routes.serve_page(self, STATIC_DIR)
            return
        if path in ASSETS:
            file_name, mime = ASSETS[path]
            try:
                self._send_bytes(200, (STATIC_DIR / file_name).read_bytes(), mime)
            except OSError:
                self._failed(500, "Asset UI non disponibile.")
            return
        if path.startswith("/assets/"):
            self._app_asset(path)
            return
        if path.startswith("/api/v3/"):
            studio_v3_routes.handle(self, "GET", path)
            return
        if path in REMOVED_PAGES or path.startswith("/workflow/"):
            self._redirect_home()
            return
        self._failed(404, "Risorsa non trovata.")

    def do_HEAD(self) -> None:
        if not self._check_local_host():
            return
        path = urlsplit(self.path).path
        if path == "/favicon.ico":
            self._headers(204, 0, "image/x-icon")
            self.end_headers()
            return
        if path == "/api/v3/media":
            studio_v3_routes.handle(self, "GET", path, headers_only=True)
        else:
            self._failed(404, "Risorsa non trovata.")

    def _stream_media(self, path: Path, total: int, headers_only: bool, *, exported=False,
                      audio_mime=None, preview=False, preview_range=False) -> None:
        if total <= 0:
            self._failed(404, "Video vuoto.")
            return
        begin, end = 0, total - 1
        requested = self.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested.strip())
            if not match or not any(match.groups()):
                self._range_error(total)
                return
            raw_start, raw_end = match.groups()
            if raw_start:
                begin = int(raw_start)
                end = int(raw_end) if raw_end else total - 1
            else:
                length = int(raw_end)
                if length <= 0:
                    self._range_error(total)
                    return
                begin = max(0, total - length)
            if begin >= total or end < begin:
                self._range_error(total)
                return
            end = min(end, total - 1)
        size = end - begin + 1
        mime = audio_mime or ("video/mp4" if preview or preview_range or exported or path.suffix.lower() in {".mp4", ".m4v", ".mov"} else "video/webm")
        self._headers(206 if requested else 200, size, mime)
        self.send_header("Accept-Ranges", "bytes")
        if requested:
            self.send_header("Content-Range", f"bytes {begin}-{end}/{total}")
        if exported:
            self.send_header("Content-Disposition", 'attachment; filename="pausio-final.mp4"')
        self.end_headers()
        if not headers_only:
            try:
                with path.open("rb") as source:
                    source.seek(begin)
                    remaining = size
                    while remaining:
                        chunk = source.read(min(1024 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _range_error(self, total: int) -> None:
        self._headers(416, 0, "text/plain")
        self.send_header("Content-Range", f"bytes */{total}")
        self.end_headers()


def create_server(*, port: int = 8765, workspace: StudioWorkspace | None = None,
                  library_directory: Path | None = None) -> StudioServer:
    """Bind directly to the first free loopback TCP port at or above `port`.

    Bind itself is the availability check: a separate probe followed by bind
    would have a race. Port 0 deliberately retains its ephemeral-port meaning
    for tests. Only EADDRINUSE permits retry; permission and other socket errors
    must be surfaced rather than hidden.
    """
    if not 0 <= port <= 65535:
        raise ValueError("port must be 0..65535")
    active_workspace = workspace if workspace is not None else StudioWorkspace()
    candidates = (0,) if port == 0 else range(port, 65536)
    for candidate in candidates:
        try:
            if library_directory is None:
                return StudioServer(("127.0.0.1", candidate), active_workspace)
            return StudioServer(("127.0.0.1", candidate), active_workspace, library_directory=library_directory)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
    raise OSError(
        errno.EADDRINUSE, f"Nessuna porta disponibile tra {port} e 65535."
    )


def _serve_until_stop(server: StudioServer, stop_requested) -> None:
    # Signals must not raise asynchronously inside Thread.start(): the request
    # worker may already own the semaphore slot, causing a double release.
    # A bounded accept loop lets the current dispatch finish before stopping.
    server.timeout = 0.2
    while not stop_requested():
        server.handle_request()


def run_studio(
    *, port: int = 8765, open_browser: bool = True, data_dir: Path | None = None,
    workspace: StudioWorkspace | None = None, library_directory: Path | None = None,
    dev: bool = False,
) -> None:
    if workspace is not None and data_dir is not None:
        raise ValueError("Provide either an existing workspace or a data directory.")
    vite_cmd: list[str] | None = None
    studio_web_dir: Path | None = None
    if dev:
        npm = shutil.which("npm")
        studio_web_dir = Path(__file__).resolve().parents[2] / "studio_web"
        if not npm or not (studio_web_dir / "node_modules").is_dir():
            raise RuntimeError(
                "Modalità --dev richiede npm e studio_web/node_modules (esegui `cd studio_web && npm install`)."
            )
        vite_cmd = [npm, "run", "dev"]
    workspace = workspace if workspace is not None else StudioWorkspace(data_dir=data_dir or default_studio_directory())
    try:
        server = create_server(port=port, workspace=workspace, library_directory=library_directory)
    except BaseException:
        workspace.close()
        raise
    url = f"http://127.0.0.1:{server.server_port}"
    dev_url = "http://127.0.0.1:5173/studio.html"
    if port != 0 and server.server_port != port:
        print(
            f"Porta {port} già occupata: avvio sulla prima porta libera "
            f"({server.server_port})."
        )
    print(
        f"Pausio Studio • {url}\n"
        + (f"Studio dev (HMR) • {dev_url}\n" if dev else "")
        + f"Dati locali di Studio in: {workspace.directory}"
    )
    from pausio.service_discovery import publish

    descriptor = None
    stopping = False
    previous_handlers = {}
    vite_proc = None

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    try:
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[sig] = signal.signal(sig, request_stop)
        descriptor = publish(workspace.directory, server.server_port)
        if vite_cmd is not None and studio_web_dir is not None:
            import subprocess
            vite_env = {**os.environ, "PAUSIO_STUDIO_PORT": str(server.server_port)}
            vite_proc = subprocess.Popen(vite_cmd, cwd=studio_web_dir, env=vite_env)
        if open_browser and not stopping:
            webbrowser.open(dev_url if dev else url)
        if previous_handlers:
            _serve_until_stop(server, lambda: stopping)
        else:
            # Embedded use in a non-main thread cannot install signal handlers.
            server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        if vite_proc is not None and vite_proc.poll() is None:
            vite_proc.terminate()
            try:
                vite_proc.wait(timeout=3)
            except Exception:
                vite_proc.kill()
        try:
            try:
                if descriptor is not None:
                    descriptor.unlink(missing_ok=True)
            finally:
                try:
                    server.server_close()
                finally:
                    server.workspace.close()
        finally:
            for sig, handler in previous_handlers.items():
                signal.signal(sig, handler)

