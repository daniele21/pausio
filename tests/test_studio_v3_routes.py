"""HTTP wiring, security gates and error shape of the v3 routes (M0 scaffold)."""
from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from pausio import production_tree_service as service
from pausio import studio_v3_routes as routes
from pausio.production_contract import ERROR_CODES, ProductionError
from pausio.studio import STATIC_DIR, StudioWorkspace, create_server


class V3RouteTable(unittest.TestCase):
    def test_every_route_targets_a_service_function(self):
        for (method, path), name in routes.ROUTES.items():
            with self.subTest(path=path):
                self.assertIn(method, ("GET", "POST"))
                self.assertTrue(callable(getattr(service, name)))

    def test_every_service_function_has_an_owner_module(self):
        from importlib import import_module
        for name, owner in service.OWNERS.items():
            with self.subTest(name=name):
                self.assertTrue(callable(getattr(import_module(f"pausio.{owner}"), name)))

    def test_human_only_functions_require_an_origin_header(self):
        self.assertTrue(service.HUMAN_ONLY <= routes.REQUIRE_ORIGIN)
        for name in service.HUMAN_ONLY:
            with self.subTest(name=name), self.assertRaises(ProductionError) as ctx:
                getattr(service, name)(None, {}, access=object())
            self.assertEqual(ctx.exception.code, "forbidden")


class V3RoutesHttp(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace,
                                    library_directory=Path(self.tmp.name) / "library")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace.close()
        self.tmp.cleanup()

    def _http(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("X-Pausio-Client", "studio")
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, raw

    def _json(self, method, path, body=None, headers=None):
        status, raw = self._http(method, path, body, headers)
        payload = json.loads(raw)
        if status >= 400:
            self.assertIn(payload.get("code"), ERROR_CODES, payload)
            self.assertIsInstance(payload.get("error"), str)
        return status, payload

    def test_pending_service_returns_structured_501(self):
        from unittest.mock import patch
        from pausio import production_tree_ops
        from pausio.production_contract import not_implemented

        def pending(studio, args, access=None):
            raise not_implemented("get_tree")
        with patch.object(production_tree_ops, "get_tree", pending):
            status, body = self._json("GET", "/api/v3/tree?session=demo", headers={"X-Pausio-Client": "studio"})
        self.assertEqual((status, body["code"]), (501, "not_implemented"))

    def test_unknown_project_is_a_structured_client_error(self):
        status, body = self._json("GET", "/api/v3/tree?session=demo", headers={"X-Pausio-Client": "studio"})
        self.assertIn(status, (400, 404))
        status, body = self._json("POST", "/api/v3/propose", {"session": "demo"}, {"Origin": self.origin})
        self.assertIn(status, (400, 404))

    def test_get_requires_studio_client_and_same_origin(self):
        status, body = self._json("GET", "/api/v3/tree?session=demo")
        self.assertEqual((status, body["code"]), (403, "forbidden"))
        status, body = self._json("GET", "/api/v3/tree?session=demo",
                                  headers={"X-Pausio-Client": "studio", "Origin": "http://evil.example"})
        self.assertEqual((status, body["code"]), (403, "forbidden"))
        status, body = self._json("GET", "/api/v3/tree?session=demo",
                                  headers={"X-Pausio-Client": "studio", "Sec-Fetch-Site": "cross-site"})
        self.assertEqual((status, body["code"]), (403, "forbidden"))

    def test_unknown_route_and_bad_queries(self):
        hdr = {"X-Pausio-Client": "studio"}
        self.assertEqual(self._json("GET", "/api/v3/nope", headers=hdr)[1]["code"], "not_found")
        self.assertEqual(self._json("POST", "/api/v3/tree", {"session": "x"}, {"Origin": self.origin})[1]["code"], "not_found")
        self.assertEqual(self._json("GET", "/api/v3/tree?session=a&session=b", headers=hdr)[1]["code"], "invalid_argument")
        self.assertEqual(self._json("GET", "/api/v3/tree?since_version=abc", headers=hdr)[1]["code"], "invalid_argument")
        self.assertEqual(self._json("GET", "/api/v3/tree?session=" + "x" * 500, headers=hdr)[1]["code"], "invalid_argument")

    def test_human_actions_require_an_explicit_studio_origin(self):
        body = {"session": "demo", "items": []}
        status, payload = self._json("POST", "/api/v3/finals/approve", body)
        self.assertEqual((status, payload["code"]), (403, "forbidden"))
        status, payload = self._json("POST", "/api/v3/finals/approve", body, {"Origin": self.origin})
        # Past the Origin gate the request reaches approve_finals (track B), which rejects the empty list.
        self.assertEqual((status, payload["code"]), (400, "invalid_argument"))
        status, _ = self._http("POST", "/api/v3/finals/approve", body,
                               {"Origin": "http://localhost.evil:1"})
        self.assertGreaterEqual(status, 400)

    def test_post_without_csrf_header_is_rejected_before_dispatch(self):
        status, _ = self._http("POST", "/api/v3/propose", {"session": "x"},
                               {"X-Pausio-Client": "other", "Origin": self.origin})
        self.assertEqual(status, 400)
        for path in ("/api/v3/settings", "/api/v3/takes/prepare"):
            status, _ = self._http("POST", path, {"session": "x"}, {"X-Pausio-Client": "other", "Origin": self.origin})
            self.assertEqual(status, 400, path)

    def test_settings_need_the_exact_studio_origin(self):
        body = {"session": "demo", "expected_tree_version": 0, "settings": {"auto_requests": False}}
        # A foreign Origin is refused by the Studio CSRF layer before dispatch.
        for headers in ({"Origin": "http://evil.example"}, {"Origin": "null"}):
            status, _ = self._http("POST", "/api/v3/settings", body, headers)
            self.assertIn(status, (400, 403), headers)
        # No Origin at all: the v3 gate refuses this human-only write.
        status, payload = self._json("POST", "/api/v3/settings", body)
        self.assertEqual((status, payload["code"]), (403, "forbidden"))
        status, payload = self._json("POST", "/api/v3/settings", body, {"Origin": self.origin})
        self.assertEqual((status, payload["code"]), (404, "not_found"))   # past the gate: unknown project

    def test_take_preparation_route_and_ownership(self):
        self.assertEqual(routes.ROUTES[("POST", "takes/prepare")], "prepare_takes")
        self.assertEqual(routes.ROUTES[("POST", "settings")], "save_settings")
        self.assertNotIn("prepare_takes", service.HUMAN_ONLY)
        self.assertIn("save_settings", service.HUMAN_ONLY)
        self.assertEqual(service.OWNERS["prepare_takes"], "production_tree_ops")
        status, payload = self._json("POST", "/api/v3/takes/prepare", {"session": "demo"}, {"Origin": self.origin})
        self.assertEqual((status, payload["code"]), (404, "not_found"))
        status, payload = self._json("POST", "/api/v3/takes/prepare", {"session": "demo", "kinds": ["x"]},
                                     {"Origin": self.origin})
        self.assertEqual((status, payload["code"]), (400, "invalid_argument"))

    def test_studio_page_is_served_only_when_built(self):
        built = (STATIC_DIR / "app" / "studio.html").is_file()
        for path in ("/", "/studio", "/studio/"):
            with self.subTest(path=path):
                status, raw = self._http("GET", path)
                if built:
                    self.assertEqual(status, 200)
                    self.assertIn(b"<div id=\"root\"", raw)
                else:
                    self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
