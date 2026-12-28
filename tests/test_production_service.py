"""Exercise both local HTTP routes with the same real draft and grant."""
import shutil
import unittest

from pausio.local_mcp import StudioClient, MCPToolError, call_tool

try:
    import test_montage_compare as fixture
except ModuleNotFoundError:
    from tests import test_montage_compare as fixture


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ProductionParity(unittest.TestCase):
    def setUp(self):
        self.http = fixture.CompareStudioMCP()
        self.http.setUp()
        self.addCleanup(self.http.tearDown)
        self.client = StudioClient(self.http.server.server_port)
        self.http.post("create", {"session": "shoot", "title": "Shoot"})
        self.http.post("variant", {"session": "shoot", "variant": "angle-a"})
        asset = self.http.upload(self.http.a)
        self.http.command(self.http.state()["project"], "clip.add", {
            "asset_id": asset, "clip_id": "1" * 32, "start_ms": 0, "end_ms": 1500})
        body = dict(session="shoot", assets=[asset], text=True, prepare=True,
                    variant="angle-a", edit=True, director="full")
        status, raw = self.http.req("POST", "/api/library/grant-session", body,
                                    {"Origin": "http://" + self.http.host})
        self.assertEqual(status, 200, raw)
        self.scope = call_tool("pausio_list_sessions", {}, self.client)["sessions"][0]["scope"]
        self.revision = self.http.state()["project"]["revision"]

    def mcp(self, tool, data):
        return call_tool("pausio_" + tool, dict(scope=self.scope, variant="angle-a",
                                                revision=self.revision, data=data), self.client)

    def studio(self, action, data):
        return self.http.post("production", dict(session="shoot", variant="angle-a",
                                                 action=action, revision=self.revision, data=data))

    def test_reference_capture_style_version_and_reads(self):
        before = self.http.frozen()
        captured = self.mcp("capture_production_style", {})
        self.assertEqual(captured["style"], self.studio("capture", {})["style"])
        data = {"id": "test-insight", "style": dict(captured["style"], id="test-insight"),
                "version": 0}
        self.mcp("save_production_style", data)
        styles = self.studio("get", {})["styles"]
        self.assertEqual(styles, self.mcp("get_production_style", {})["styles"])
        self.assertTrue(any(row["id"] == "test-insight" for row in styles))
        with self.assertRaises(MCPToolError):
            self.mcp("save_production_style", data)
        self.assertEqual(styles, self.studio("get", {})["styles"])
        self.assertEqual(before, self.http.frozen())

    def test_quality_and_feedback_are_read_only(self):
        before = self.http.frozen()
        quality = self.mcp("check_production_quality", {})
        self.assertEqual(quality["checks"], self.studio("quality", {})["checks"])
        self.assertEqual(quality["listening"], "unknown")
        self.assertFalse(quality["publication_ready_claimed"])
        counts = dict(views=400, completions=150, shares=5, saves=4)
        self.assertEqual(self.mcp("analyze_production_feedback", counts),
                         self.studio("feedback", counts))
        with self.assertRaises(MCPToolError):
            self.mcp("check_production_quality", {"readiness": {"approved": True}})
        self.assertEqual(before, self.http.frozen())

    def test_layers_atomicity_and_stale_plan(self):
        before = self.http.frozen()
        data = {"beats": [{"role": "hook", "at_ms": 0, "zoom": True, "sound": "none"}]}
        commands = self.mcp("plan_production", data)["commands"]
        self.assertEqual(commands, self.studio("plan", data)["commands"])
        zoom = next(cmd for cmd in commands if cmd["type"] == "video.transform.add")
        restricted = {"commands": [zoom], "allowed_layers": ["captions"]}
        with self.assertRaises(MCPToolError):
            self.mcp("apply_production_plan", restricted)
        status, _ = self.http.req("POST", "/api/library/production", dict(
            session="shoot", variant="angle-a", action="apply",
            revision=self.revision, data=restricted))
        self.assertTrue(400 <= status < 500)
        self.assertEqual(before, self.http.frozen())
        allowed = {"commands": [zoom], "allowed_layers": ["zoom"]}
        result = self.mcp("apply_production_plan", allowed)
        self.assertEqual(result["changed_layers"], ["zoom"])
        changed = self.http.frozen()
        self.assertNotEqual(before, changed)
        self.assertGreater(self.http.state()["project"]["revision"], self.revision)
        with self.assertRaises(MCPToolError):
            self.mcp("apply_production_plan", allowed)
        with self.assertRaises(MCPToolError):
            self.mcp("capture_production_style", {})
        self.assertEqual(changed, self.http.frozen())

    def test_explicit_feedback_record_is_local_and_idempotent(self):
        before = self.http.frozen()
        data = dict(views=500, completions=200, record=True)
        self.assertTrue(self.studio("feedback", data)["recorded"])
        self.assertEqual(self.mcp("analyze_production_feedback", data)["samples"], 0)
        self.assertEqual(before, self.http.frozen())
