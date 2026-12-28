"""Local HTTP Studio transport, routing and static serving; no browser automation.

Studio v3 is the only editor (served at `/`, alias `/studio`); the v10
single-source editor (`/api/state`, `/api/command`, `/api/jobs` …), `/library`
and workflow v2 (`/workflow`) were removed at the switch to v3.
"""

from __future__ import annotations

import errno
import json
import re
from http.server import BaseHTTPRequestHandler
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import call, patch, sentinel, Mock

from pausio.studio import (STATIC_DIR, StudioWorkspace, StudioHandler, StudioServer,
                           MAX_ACTIVE_CONNECTIONS, SOCKET_IDLE_TIMEOUT_S,
                           STUDIO_LISTEN_BACKLOG, create_server, run_studio)

APP_BUILT = (STATIC_DIR / "app" / "studio.html").is_file()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class StudioHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace,
                                    library_directory=Path(self.tmp.name) / "library")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:" + str(self.server.server_port)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace.close()
        self.tmp.cleanup()

    def request(self, method, path, data=None, headers=None):
        args = dict(method=method, headers=headers or {})
        if data is not None:
            args["data"] = data
        req = urllib.request.Request(self.base + path, **args)
        try:
            with self.opener.open(req, timeout=20) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read()

    def post(self, endpoint, body, origin=True):
        return self.request(
            "POST", endpoint, json.dumps(body).encode("utf-8"),
            {"Content-Type": "application/json", "X-Pausio-Client": "studio",
             **({"Origin": self.base} if origin else {})},
        )

    def projects(self, host=None):
        headers = {"X-Pausio-Client": "studio", **({"Host": host} if host else {})}
        return self.request("GET", "/api/v3/projects", headers=headers)

    @unittest.skipUnless(APP_BUILT, "studio_web not built")
    def test_v3_app_is_served_at_root_and_studio_alias(self):
        for path in ("/", "/studio", "/studio/", "/?project=demo&step=takes"):
            with self.subTest(path=path):
                status, headers, content = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertIn(b'<div id="root"></div>', content)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
                self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        html = self.request("GET", "/")[2].decode()
        bundles = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
        self.assertTrue(any(b.endswith(".js") for b in bundles), html)
        self.assertNotIn("/workflow/", html)
        for bundle in bundles:
            with self.subTest(bundle=bundle):
                status, headers, _ = self.request("GET", bundle)
                self.assertEqual(status, 200)
                self.assertTrue(headers["Content-Type"].startswith(
                    "text/javascript" if bundle.endswith(".js") else "text/css"))

    def test_app_assets_reject_traversal_unknown_types_and_missing_files(self):
        for path in ("/assets/../studio.html", "/assets/%2e%2e/studio.html", "/assets/secret.py",
                     "/assets/missing.js", "/assets/", "/assets/a/b.js"):
            with self.subTest(path=path):
                status, _, _ = self.request("GET", path)
                self.assertIn(status, (403, 404))

    def test_removed_editors_redirect_to_v3_and_their_apis_are_gone(self):
        for path in ("/index.html", "/library", "/library/", "/workflow", "/workflow/",
                     "/workflow/?session=shoot&variant=draft-a", "/workflow/assets/workflow-x.js"):
            with self.subTest(path=path):
                status, headers, _ = self.request("GET", path)
                self.assertEqual((status, headers["Location"]), (308, "/"))
        for path in ("/app.js", "/library.js", "/styles.css", "/api/state", "/api/media", "/api/export",
                     "/api/preview", "/api/waveform", "/api/project/export", "/api/library/state",
                     "/api/library/media?session=a&asset=b"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 404)
        for path in ("/api/media", "/api/preview", "/api/library/media"):
            with self.subTest(head=path):
                self.assertEqual(self.request("HEAD", path)[0], 404)
        for path in ("/api/command", "/api/jobs", "/api/approve", "/api/import", "/api/observation/consent",
                     "/api/captions/generate", "/api/editorial/suggest", "/api/visual-fx/suggest"):
            with self.subTest(post=path):
                status, _, body = self.post(path, {})
                self.assertEqual(status, 404, body)
        for action in ("job", "workflow-state", "workflow-analysis", "editorial-plan", "editorial-step",
                       "proposal-apply", "command", "command-batch", "command-dry-run", "variant",
                       "duplicate-variant", "share-pack", "read-pack", "batch-status", "evidence",
                       "montage-readiness", "apply-agent-proposal", "import-project"):
            with self.subTest(library=action):
                status, _, body = self.post("/api/library/" + action, {})
                self.assertEqual(status, 404, body)
                self.assertIn("non trovato", json.loads(body)["error"])

    def test_grant_session_accepts_only_the_project_grant(self):
        legacy = {"session": "s", "assets": [], "text": True, "prepare": True, "variant": "v", "edit": True}
        for body in (legacy, {"session": "s", "assets": [], "text": False, "prepare": False}):
            with self.subTest(body=sorted(body)):
                status, _, payload = self.post("/api/library/grant-session", body)
                self.assertEqual(status, 400)
                self.assertIn("progetto", json.loads(payload)["error"])

    def test_browser_favicon_request_is_not_a_spurious_404(self):
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                status, headers, body = self.request(method, "/favicon.ico")
                self.assertEqual(status, 204)
                self.assertEqual(body, b"")
                self.assertEqual(headers["Content-Length"], "0")
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertEqual(self.request("GET", "/favicon.svg")[0], 200)
        self.assertEqual(self.request("GET", "/unknown-resource")[0], 404)

    def test_http_client_disconnects_are_silent_but_other_failures_propagate(self):
        for exception in (
            ConnectionResetError(54, "Connection reset by peer"),
            ConnectionAbortedError(53, "Software caused connection abort"),
            BrokenPipeError(32, "Broken pipe"),
            TimeoutError("read idle socket timeout"),
        ):
            with self.subTest(exception=type(exception).__name__):
                handler = object.__new__(StudioHandler)
                handler.close_connection = False
                with patch.object(
                    BaseHTTPRequestHandler, "handle_one_request", side_effect=exception
                ):
                    handler.handle_one_request()
                self.assertTrue(handler.close_connection)

        # Do not blanket-catch arbitrary exceptions, e.g. an application bug.
        handler = object.__new__(StudioHandler)
        with patch.object(
            BaseHTTPRequestHandler, "handle_one_request",
            side_effect=RuntimeError("application failure")
        ):
            with self.assertRaisesRegex(RuntimeError, "application failure"):
                handler.handle_one_request()

    def test_log_message_handles_missing_path_on_early_timeout(self):
        handler = object.__new__(StudioHandler)
        with patch.object(BaseHTTPRequestHandler, "log_message") as parent_log:
            handler.log_message("Request timed out: %r", TimeoutError("timed out"))
        parent_log.assert_called_once()

        handler.path = "/api/v3/tree"
        with patch.object(BaseHTTPRequestHandler, "log_message") as parent_log:
            handler.log_message('"%s" %s %s', "GET /api/v3/tree HTTP/1.1", "200", "-")
        parent_log.assert_not_called()

    def test_dns_rebinding_host_is_rejected_for_read_head_and_write(self):
        """Host must be checked for GET too: Origin-only checks cannot protect reads."""
        cases = [
            ("GET", "/api/v3/projects", None, {"Host": "attacker.example", "X-Pausio-Client": "studio"}),
            ("GET", "/", None, {"Host": "attacker.example"}),
            ("GET", "/capture", None, {"Host": "attacker.example"}),
            ("HEAD", "/api/v3/media", None, {"Host": "attacker.example"}),
            ("POST", "/api/library/grant-session", b'{"project":true}',
             {"Host": "attacker.example", "Content-Type": "application/json",
              "X-Pausio-Client": "studio"}),
            ("GET", "/api/v3/projects", None, {"Host": "127.0.0.1:1", "X-Pausio-Client": "studio"}),
        ]
        for method, path, data, headers in cases:
            with self.subTest(method=method, path=path, host=headers["Host"]):
                status, _, body = self.request(method, path, data, headers)
                self.assertEqual(status, 403, body[:300])
                if method != "HEAD":
                    self.assertIn("Host non autorizzato", body.decode("utf-8"))

    def test_localhost_alias_allowed_but_foreign_origin_rejected(self):
        status, _, payload = self.projects(host=f"localhost:{self.server.server_port}")
        self.assertEqual(status, 200, payload[:100])
        status, _, payload = self.request(
            "POST", "/api/library/revoke-session", b"{}",
            {"Host": f"localhost:{self.server.server_port}",
             "Content-Type": "application/json", "X-Pausio-Client": "studio",
             "Origin": self.base},
        )
        self.assertEqual(status, 400)
        self.assertIn("Origine", json.loads(payload)["error"])
        # The alternate localhost origin reaches normal validation; it must
        # not be rejected as a foreign origin.
        status, _, payload = self.request(
            "POST", "/api/library/revoke-session", b"{}",
            {"Host": f"localhost:{self.server.server_port}",
             "Content-Type": "application/json", "X-Pausio-Client": "studio",
             "Origin": f"http://localhost:{self.server.server_port}"},
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(json.loads(payload), {"active": False})

    def test_transport_has_bounded_connections_and_socket_timeout(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.server.request_queue_size, STUDIO_LISTEN_BACKLOG)
        self.assertGreater(MAX_ACTIVE_CONNECTIONS, 1)
        self.assertLessEqual(MAX_ACTIVE_CONNECTIONS, 32)
        self.assertGreater(SOCKET_IDLE_TIMEOUT_S, 0)
        # All occupied slots -> refuse an extra local client, no thread spawned.
        slots = self.server._client_slots
        for _ in range(MAX_ACTIVE_CONNECTIONS):
            self.assertTrue(slots.acquire(blocking=False))
        try:
            saturated = Mock()
            self.server.process_request(saturated, ("127.0.0.1", 9999))
            saturated.close.assert_called_once_with()
        finally:
            for _ in range(MAX_ACTIVE_CONNECTIONS):
                slots.release()
        self.assertTrue(slots.acquire(blocking=False))
        slots.release()
        # The transport sets a timeout on each accepted socket; no sleep test.
        fake_sock = Mock()
        with patch.object(StudioServer.__mro__[1], "get_request",
                          return_value=(fake_sock, ("127.0.0.1", 19999))):
            accepted, _ = self.server.get_request()
        self.assertIs(accepted, fake_sock)
        fake_sock.settimeout.assert_called_once_with(SOCKET_IDLE_TIMEOUT_S)

    def test_cross_origin_and_missing_client_token_are_rejected(self):
        status, _, data = self.request(
            "POST", "/api/library/revoke-session", b"{}", {"Content-Type": "application/json"}
        )
        self.assertEqual(status, 400)
        self.assertIn("autorizzata", json.loads(data)["error"])
        status, _, data = self.request(
            "POST", "/api/library/revoke-session", b"{}",
            {"Content-Type": "application/json", "X-Pausio-Client": "studio",
             "Origin": "https://other.example"},
        )
        self.assertEqual(status, 400)
        self.assertIn("Origine", json.loads(data)["error"])
        # Consent actions need the exact Studio Origin, not just the client header.
        status, _, data = self.post("/api/library/revoke-session", {}, origin=False)
        self.assertEqual(status, 400)
        self.assertIn("Studio", json.loads(data)["error"])


class StudioPortSelectionTests(unittest.TestCase):
    def test_real_occupied_port_is_skipped_without_touching_listener(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            starting_port = occupied.getsockname()[1]
            if starting_port == 65535:
                self.skipTest("OS picked the last TCP port")
            workspace = StudioWorkspace()
            server = None
            try:
                server = create_server(port=starting_port, workspace=workspace)
                self.assertGreater(server.server_port, starting_port)
                self.assertEqual(server.server_address[0], "127.0.0.1")
                # The original listener is still bound: Pausio never stops it.
                self.assertEqual(occupied.getsockname()[1], starting_port)
            finally:
                if server is not None:
                    server.server_close()
                workspace.close()

    def test_falls_forward_one_port_per_address_in_use(self):
        with patch("pausio.studio.StudioServer") as factory:
            factory.side_effect = [
                OSError(errno.EADDRINUSE, "port occupied"),
                OSError(errno.EADDRINUSE, "port occupied"),
                sentinel.server,
            ]
            result = create_server(port=8765, workspace=sentinel.workspace)
            self.assertIs(result, sentinel.server)
            self.assertEqual(factory.call_args_list, [
                call(("127.0.0.1", 8765), sentinel.workspace),
                call(("127.0.0.1", 8766), sentinel.workspace),
                call(("127.0.0.1", 8767), sentinel.workspace),
            ])

    def test_port_zero_and_other_socket_failures_are_not_retried(self):
        with patch("pausio.studio.StudioServer", return_value=sentinel.server) as factory:
            self.assertIs(create_server(port=0, workspace=sentinel.workspace),
                          sentinel.server)
            factory.assert_called_once_with(("127.0.0.1", 0), sentinel.workspace)
        with patch("pausio.studio.StudioServer",
                   side_effect=OSError(errno.EACCES, "permission denied")) as factory:
            with self.assertRaises(OSError) as caught:
                create_server(port=8765, workspace=sentinel.workspace)
            self.assertEqual(caught.exception.errno, errno.EACCES)
            self.assertEqual(factory.call_count, 1)

    def test_last_port_does_not_wrap_around(self):
        with patch("pausio.studio.StudioServer",
                   side_effect=OSError(errno.EADDRINUSE, "occupied")) as factory:
            with self.assertRaises(OSError) as caught:
                create_server(port=65535, workspace=sentinel.workspace)
            self.assertEqual(caught.exception.errno, errno.EADDRINUSE)
            factory.assert_called_once_with(("127.0.0.1", 65535), sentinel.workspace)

    def test_startup_opens_url_of_actual_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            starting_port = occupied.getsockname()[1]
            if starting_port == 65535:
                self.skipTest("OS picked the last TCP port")
            with tempfile.TemporaryDirectory() as directory:
                from io import StringIO
                from contextlib import redirect_stdout
                with (patch("pausio.studio.webbrowser.open") as open_browser,
                      patch("pausio.studio._serve_until_stop")):
                    output = StringIO()
                    with redirect_stdout(output):
                        run_studio(port=starting_port, data_dir=Path(directory))
                    printed = output.getvalue()
                    self.assertIn("Porta " + str(starting_port) + " già occupata", printed)
                    open_browser.assert_called_once()
                    # `pausio studio` opens `/` (Studio v3) of the actual port.
                    self.assertIn(open_browser.call_args.args[0], printed)
                    self.assertRegex(open_browser.call_args.args[0], r"^http://127\.0\.0\.1:\d+$")
                    self.assertNotEqual(
                        open_browser.call_args.args[0],
                        f"http://127.0.0.1:{starting_port}"
                    )

    def test_workspace_holds_the_single_process_lock_without_touching_v10_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "project.pausio.json").write_text("{}")
            first = StudioWorkspace(data_dir=root)
            try:
                with self.assertRaises(Exception):
                    StudioWorkspace(data_dir=root)
            finally:
                first.close()
            # v10 recovery files are left for `pausio migrate-legacy`.
            self.assertEqual((root / "project.pausio.json").read_text(), "{}")
            StudioWorkspace(data_dir=root).close()


class StudioStaticCodeTests(unittest.TestCase):
    def test_only_v3_app_and_capture_are_packaged(self):
        names = sorted(p.name for p in STATIC_DIR.iterdir())
        self.assertEqual(names, ["app", "capture.css", "capture.html", "capture.js", "favicon.svg"])
        packaged = Path(__file__).resolve().parents[1] / "pyproject.toml"
        data = packaged.read_text(encoding="utf-8")
        self.assertIn('"studio_static/app/*.html", "studio_static/app/assets/*"', data)
        self.assertNotIn("studio_static/workflow", data)

    @unittest.skipUnless(shutil.which("node"), "Node unavailable for JS syntax check")
    def test_capture_js_is_syntactically_valid(self):
        command = subprocess.run(
            ["node", "--check", str(STATIC_DIR / "capture.js")],
            capture_output=True, text=True,
        )
        self.assertEqual(command.returncode, 0, command.stderr)


if __name__ == "__main__":
    unittest.main()
