"""Project-scoped AI Director grant (v3, track D) on a live loopback Studio.

Real HTTP `grant-session`/`revoke-session`/`session-tools`, real media library
with synthetic takes and the real MCP bridge (`local_mcp.StudioClient`). The
v3 service is still stubbed by other tracks, so tree reads are monkeypatched
in-process (the server thread shares this interpreter).
"""
from __future__ import annotations

import http.client
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pausio import production_tree_service as service
from pausio.local_mcp import MCPToolError, ProductionToolError, StudioClient, call_tool
from pausio.studio import StudioWorkspace, create_server
from pausio.studio_library import SessionStudio


def _make_video(path: Path, seconds: int, tone: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y",
                    "-f", "lavfi", "-i", f"color=black:s=240x320:r=24:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency={tone}:duration={seconds}",
                    "-t", str(seconds), "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-shortest", str(path)],
                   check=True, timeout=60)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/FFprobe not installed")
class ProjectGrantLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.TemporaryDirectory()
        cls.files = []
        for index, tone in enumerate((440, 660, 880)):
            path = Path(cls.media.name) / f"take-{index}.mp4"
            _make_video(path, 3, tone)
            cls.files.append(path)

    @classmethod
    def tearDownClass(cls):
        cls.media.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.library_dir = Path(self.tmp.name) / "library"
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=self.library_dir)
        self.service = self.server.library_studio
        self.service.mutate("create", {"session": "shoot", "title": "Progetto"})
        self.service.mutate("create", {"session": "other", "title": "Altro"})
        self.service.mutate("variant", {"session": "shoot", "variant": "draft-a"})
        self.takes = [self._import("shoot", path) for path in self.files[:2]]
        self.foreign = self._import("other", self.files[2])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        self.client = StudioClient(self.port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace.close()
        self.tmp.cleanup()

    def _import(self, session, path):
        with path.open("rb") as handle:
            return self.service.import_stream(session, path.name, handle, path.stat().st_size)["asset_id"]

    def _post(self, path, body, origin=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        headers = {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json", "X-Pausio-Client": "studio"}
        if origin is True:
            headers["Origin"] = self.origin
        elif origin:
            headers["Origin"] = origin
        conn.request("POST", path, body=json.dumps(body).encode(), headers=headers)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        return response.status, json.loads(raw)

    def body(self, **overrides):
        body = {"session": "shoot", "assets": list(self.takes), "text": True, "prepare": True,
                "director": "full", "project": True}
        body.update(overrides)
        return {k: v for k, v in body.items() if v is not ...}

    def grant(self, **overrides):
        status, result = self._post("/api/library/grant-session", self.body(**overrides))
        self.assertEqual(status, 200, result)
        return result

    def sessions(self):
        return call_tool("pausio_list_sessions", {}, self.client)["sessions"]

    def v3(self, name, **args):
        return call_tool(name, args, self.client)

    def test_grant_requires_the_exact_studio_origin(self):
        for origin in (False, "http://evil.example", f"http://localhost:{self.port}", "null"):
            with self.subTest(origin=origin):
                status, result = self._post("/api/library/grant-session", self.body(), origin=origin)
                self.assertIn(status, (400, 403))
                self.assertIn(result["error"], ("Consenso richiesto direttamente da Studio.", "Origine non autorizzata."))
        self.assertEqual(self.sessions(), [])
        summary = self.grant()
        self.assertTrue(summary["active"] and summary["project"] and summary["full_director"])
        self.assertEqual((summary["session"], summary["count"], summary["seconds"]), ("shoot", 2, None))
        self.assertTrue(summary["until_revoked"])
        self.assertIsNone(summary["last_seen_at"])
        self.assertNotIn("variant", summary)
        # Like the full variant grant, bounded AI imports and the session
        # composition catalog are part of the one explicit start (track D2).
        self.assertIs(summary["asset_upload"], True)
        self.assertEqual(summary["composition_count"], 0)
        self.assertNotIn("edit", summary)

    def test_grant_covers_every_take_or_nothing(self):
        bad = [
            {"assets": self.takes[:1]},                        # partial
            {"assets": [self.takes[0], self.takes[0]]},       # duplicate
            {"assets": [*self.takes, self.foreign]},          # take of another project
            {"assets": [self.takes[0], self.foreign]},
            {"assets": [*self.takes, "f" * 64]},              # unknown
            {"assets": []},
            {"assets": "all"},
            {"session": "nope"},
            {"session": "other", "assets": list(self.takes)},
        ]
        for overrides in bad:
            with self.subTest(overrides=str(overrides)[:60]):
                status, _ = self._post("/api/library/grant-session", self.body(**overrides))
                self.assertEqual(status, 400)
        self.assertEqual(self.sessions(), [])
        reversed_order = self.grant(assets=list(reversed(self.takes)))
        self.assertEqual(reversed_order["count"], 2)

    def test_project_grant_refuses_variant_and_separate_permission_flags(self):
        bad = [
            {"variant": "draft-a"}, {"edit": True}, {"composition": True}, {"asset_upload": True},
            {"director_until_revoked": True}, {"project": False}, {"project": 1}, {"project": "true"},
            {"director": {"frames": True, "audio": True}}, {"director": ...}, {"text": False}, {"prepare": False},
            {"text": ...}, {"session": ...}, {"extra": 1},
        ]
        for overrides in bad:
            with self.subTest(overrides=str(overrides)[:60]):
                status, _ = self._post("/api/library/grant-session", self.body(**overrides))
                self.assertEqual(status, 400)
        self.assertEqual(self.sessions(), [])

    def test_list_sessions_reports_the_project_scope_and_no_mcp_path_can_grant(self):
        self.grant()
        (session,) = self.sessions()
        self.assertEqual((session["project"], session["session"], session["director"]),
                         (True, "shoot", {"frames": True, "audio": True}))
        self.assertRegex(session["scope"], "^[0-9a-f]{32}$")
        for action in ("grant-session", "revoke-session"):
            with self.assertRaises(MCPToolError):
                self.client.request("POST", "/api/library/" + action, self.body())
        with self.assertRaises(MCPToolError):
            call_tool("pausio_list_sessions", {"project": True}, self.client)
        # session-tools cannot be used to mint or widen a grant either.
        status, _ = self._post("/api/library/session-tools",
                               {"operation": "grant-session", "arguments": self.body()}, origin=False)
        self.assertEqual(status, 400)
        self.assertEqual(self.sessions()[0]["scope"], session["scope"])

    def test_v3_calls_reach_the_service_with_the_session(self):
        self.grant()
        scope = self.sessions()[0]["scope"]
        seen = []

        def get_tree(studio, args, access=None):
            seen.append((studio, args, access))
            return {"schema_version": 3, "session": args["session"], "tree_version": 1,
                    "director": {"active": True, "last_seen_at": access.last_seen_at, "open_requests": 0}}
        with patch.object(service, "get_tree", get_tree):
            tree = self.v3("pausio_get_overview", scope=scope, since_version=0)
        studio, args, access = seen[0]
        self.assertIs(studio, self.service)
        self.assertIs(access, self.service.access)
        self.assertEqual(args, {"session": "shoot", "since_version": 0})
        self.assertIsInstance(tree["director"]["last_seen_at"], int)
        self.assertEqual(self.service.state("shoot", None)["mcp_access"]["last_seen_at"],
                         tree["director"]["last_seen_at"])

    def test_revoke_and_replacement_invalidate_the_scope(self):
        self.grant()
        old = self.sessions()[0]["scope"]
        status, result = self._post("/api/library/revoke-session", {})
        self.assertEqual((status, result), (200, {"active": False}))
        self.assertEqual(self.sessions(), [])
        with self.assertRaises(ProductionToolError) as ctx:
            self.v3("pausio_get_job", scope=old)
        self.assertEqual(ctx.exception.payload["code"], "forbidden")
        self.grant()
        new = self.sessions()[0]["scope"]
        self.assertNotEqual(new, old)
        with self.assertRaises(ProductionToolError) as ctx:
            self.v3("pausio_get_job", scope=old)
        self.assertEqual(ctx.exception.payload["code"], "forbidden")
        # Studio shutdown revokes; nothing is persisted for a restarted process.
        self.service.close()
        self.assertEqual(self.service.access.summary(), {"active": False})
        restarted = SessionStudio(self.library_dir)
        self.assertEqual(restarted.access.summary(), {"active": False})
        restarted.close()

    def test_legacy_variant_director_grant_cannot_call_v3_tools(self):
        legacy = {"session": "shoot", "assets": [self.takes[0]], "text": True, "prepare": True,
                  "variant": "draft-a", "edit": True, "director": "full"}
        status, result = self._post("/api/library/grant-session", legacy)
        self.assertEqual(status, 200, result)
        self.assertFalse(result["project"])
        scope = self.sessions()[0]["scope"]
        with patch.object(service, "get_tree") as get_tree:
            with self.assertRaises(ProductionToolError) as ctx:
                self.v3("pausio_get_overview", scope=scope)
        get_tree.assert_not_called()
        self.assertEqual(ctx.exception.payload["code"], "forbidden")
        self.assertIsNone(self.service.access.last_seen_at)
        # The legacy variant tools still work exactly as before.
        montage = call_tool("pausio_get_montage", {"scope": scope, "variant": "draft-a"}, self.client)
        self.assertEqual(montage["variant"], "draft-a")
        self.assertIsInstance(self.service.access.last_seen_at, int)

    def test_project_grant_covers_take_tools_but_not_variant_montage_tools(self):
        self.grant()
        scope = self.sessions()[0]["scope"]
        takes = call_tool("pausio_list_takes", {"scope": scope}, self.client)["takes"]
        self.assertEqual({t["asset_id"] for t in takes}, set(self.takes))
        evidence = call_tool("pausio_get_take_evidence", {"scope": scope, "asset_id": self.takes[1],
                                                          "include_transcript": True}, self.client)
        self.assertEqual(evidence["asset_id"], self.takes[1])
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_take_evidence", {"scope": scope, "asset_id": self.foreign,
                                                   "include_transcript": False}, self.client)
        with self.assertRaisesRegex(MCPToolError, "variante"):
            call_tool("pausio_get_montage", {"scope": scope, "variant": "draft-a"}, self.client)
        # Legacy montage writes are not part of the project grant (reads stay).
        for name, args in (("pausio_create_variant", {"variant": "agent-made"}),
                           ("pausio_duplicate_variant", {"source_variant": "draft-a", "variant": "agent-copy"})):
            with self.assertRaisesRegex(MCPToolError, "pausio_propose"):
                call_tool(name, {"scope": scope, **args}, self.client)
        listed = call_tool("pausio_list_variants", {"scope": scope}, self.client)
        self.assertEqual([v["variant"] for v in listed["variants"]], ["draft-a"])
        self.assertFalse(listed["variants"][0]["editable"])

    def test_approving_a_legacy_variant_does_not_end_the_project_grant(self):
        revision = self.service.state("shoot", "draft-a")["project"]["revision"]
        self.service.mutate("command", {"session": "shoot", "variant": "draft-a", "revision": revision,
                                        "type": "clip.add", "payload": {"asset_id": self.takes[0],
                                                                        "start_ms": 0, "end_ms": 1000}})
        self.grant()
        scope = self.sessions()[0]["scope"]
        revision = self.service.state("shoot", "draft-a")["project"]["revision"]
        self.service.mutate("command", {"session": "shoot", "variant": "draft-a", "revision": revision,
                                        "type": "timeline.approve", "payload": {}})
        self.assertEqual(self.sessions()[0]["scope"], scope)
        # Legacy behaviour is unchanged: approval still ends a variant-bound Director grant.
        self.service.mutate("variant", {"session": "shoot", "variant": "draft-b"})
        status, _ = self._post("/api/library/grant-session", {
            "session": "shoot", "assets": [self.takes[0]], "text": True, "prepare": True,
            "variant": "draft-b", "edit": True, "director": "full"})
        self.assertEqual(status, 200)
        revision = self.service.state("shoot", "draft-b")["project"]["revision"]
        self.service.mutate("command", {"session": "shoot", "variant": "draft-b", "revision": revision,
                                        "type": "clip.add", "payload": {"asset_id": self.takes[0],
                                                                        "start_ms": 0, "end_ms": 1000}})
        self.service.mutate("command", {"session": "shoot", "variant": "draft-b", "revision": revision + 1,
                                        "type": "timeline.approve", "payload": {}})
        self.assertEqual(self.sessions(), [])

    def test_take_added_after_the_grant_is_not_silently_covered(self):
        self.grant()
        scope = self.sessions()[0]["scope"]
        late = self._import("shoot", self.files[2])
        proposal = {"title": "t", "summary": "s", "rationale": "r", "tradeoffs": "t",
                    "clips": [{"asset_id": late, "start_ms": 0, "end_ms": 900, "reason": "x"}]}
        with patch.object(service, "propose") as propose:
            with self.assertRaises(ProductionToolError) as ctx:
                self.v3("pausio_propose", scope=scope, stage="story", parent_id=None, proposals=[proposal])
        propose.assert_not_called()
        self.assertEqual(ctx.exception.payload["code"], "forbidden")
        status, _ = self._post("/api/library/grant-session", self.body())
        self.assertEqual(status, 400)  # no longer every take
        self.grant(assets=[*self.takes, late])


if __name__ == "__main__":
    unittest.main()
