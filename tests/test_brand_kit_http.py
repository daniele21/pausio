"""Project brand kits over Studio HTTP (kept for the v3 «Risorse › Brand kit»).

Ported from the removed workflow v2 parity suite: built-in profiles are
read-only, custom profiles are validated (WCAG contrast) and the same list
is what pausio_get_brand_kit reads.
"""
from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from pausio import editorial_workflow_service as wf_service
from pausio.studio import StudioWorkspace, create_server


class BrandKitHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace,
                                    library_directory=Path(self.tmp.name) / "library")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace.close()
        self.tmp.cleanup()

    def _http(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", path, body=json.dumps(body).encode(), headers={
            "Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json",
            "X-Pausio-Client": "studio", "Origin": f"http://127.0.0.1:{self.port}"})
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        return response.status, raw

    def test_custom_brand_kit_crud(self):
        status, raw = self._http("/api/library/brand-profiles", {})
        self.assertEqual(status, 200, raw)
        meta = json.loads(raw)
        self.assertEqual(len(meta["profiles"]), 6)
        self.assertIn("Inter", meta["fonts"])
        tokens = json.loads(json.dumps(meta["profiles"][0]["tokens"]))
        # Built-in profiles cannot be overwritten.
        status, _ = self._http("/api/library/brand-profile-save", {
            "profile_id": "clean_tech", "label": "Hijack", "intent": "", "tokens": tokens})
        self.assertNotEqual(status, 200)
        # Unreadable contrast (white text on a white box) is refused.
        bad = json.loads(json.dumps(tokens))
        bad["caption"]["treatment"] = "box"
        bad["palette"]["text"] = "#FFFFFF"
        bad["palette"]["background"] = "#FFFFFF"
        status, _ = self._http("/api/library/brand-profile-save", {
            "label": "Illeggibile", "intent": "", "base_profile_id": "clean_tech", "tokens": bad})
        self.assertNotEqual(status, 200)
        clean = next(p for p in meta["profiles"] if p["profile_id"] == "clean_tech")
        custom = json.loads(json.dumps(clean["tokens"]))
        custom["palette"]["accent"] = "#FFCD65"
        custom["caption"]["font_size"] = 68
        status, raw = self._http("/api/library/brand-profile-save", {
            "label": "Il Mio Brand", "intent": "Test custom", "base_profile_id": "clean_tech", "tokens": custom})
        self.assertEqual(status, 200, raw)
        saved = json.loads(raw)["profile"]
        self.assertTrue(saved["custom"])
        self.assertEqual(len(json.loads(raw)["profiles"]), 7)
        # The Director's brand kit reads the same list.
        listed = wf_service.list_brand_profiles(self.server.library_studio, {})
        self.assertIn(saved["profile_id"], {p["profile_id"] for p in listed["profiles"]})
        status, _ = self._http("/api/library/brand-profile-delete", {"profile_id": "clean_tech"})
        self.assertNotEqual(status, 200)
        status, raw = self._http("/api/library/brand-profile-delete", {"profile_id": saved["profile_id"]})
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(json.loads(raw)["profiles"]), 6)


if __name__ == "__main__":
    unittest.main()
