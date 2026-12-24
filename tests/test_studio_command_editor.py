"""Studio human command batches: dry run ("Verifica") and descriptor parity.

The dry run must validate exactly what ``command-batch`` would apply (same
montage_batch builder and reducer) and never persist, stage or touch history.
"""
from __future__ import annotations

import http.client
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from urllib.parse import quote, urlencode

from pausio import montage_batch, studio_command_editor
from pausio.montage_access import MONTAGE_EDIT_TYPES


class HumanAllowlist(unittest.TestCase):
    def test_human_batch_uses_the_v11_allowlist_without_final_approval(self):
        self.assertEqual(studio_command_editor.HUMAN_BATCH_TYPES, MONTAGE_EDIT_TYPES)
        self.assertNotIn("timeline.approve", studio_command_editor.HUMAN_BATCH_TYPES)

    def test_actor_changes_wording_only(self):
        self.assertEqual(set(montage_batch._MESSAGES["agent"]), set(montage_batch._MESSAGES["human"]))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class StudioCommandDryRun(unittest.TestCase):
    def setUp(self):
        try:
            from test_multisource_studio import fixtures
        except ModuleNotFoundError:
            from tests.test_multisource_studio import fixtures
        from pausio.studio import StudioWorkspace, create_server
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.a, self.b = fixtures(self.root)
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=self.root / "library")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = f"127.0.0.1:{self.server.server_port}"
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        self.ta, self.tb = self.upload(self.a), self.upload(self.b)
        p = self.state()["project"]
        p = self.command(p, "clip.add", {"asset_id": self.ta, "start_ms": 0, "end_ms": 1500})
        self.p = self.command(p, "clip.add", {"asset_id": self.tb, "start_ms": 0, "end_ms": 1400})
        self.clip_a, self.clip_b = (c["clip_id"] for c in self.p["clips"])

    def tearDown(self):
        if self.server.library_studio.worker:
            self.server.library_studio.worker.join(timeout=30)
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.workspace.close(); self.temp.cleanup()

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection(self.host, timeout=20)
        headers = {"X-Pausio-Client": "studio", **(headers or {})}
        if isinstance(body, dict):
            body = json.dumps(body).encode(); headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def post(self, action, body, expected=200, headers=None):
        status, raw = self.req("POST", "/api/library/"+action, body, headers)
        self.assertEqual(status, expected, raw.decode(errors="replace"))
        return json.loads(raw)

    def state(self):
        status, raw = self.req("GET", "/api/library/state?"+urlencode({"session": "shoot", "variant": "angle-a"}))
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def upload(self, path):
        status, raw = self.req("POST", "/api/library/upload", path.read_bytes(), {
            "Content-Type": "application/octet-stream", "X-Pausio-Session": "shoot", "X-Filename": quote(path.name)})
        self.assertEqual(status, 200, raw)
        return json.loads(raw)["asset_id"]

    def command(self, p, kind, payload):
        return self.post("command", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                     "type": kind, "payload": payload})["project"]

    def tape(self):
        return self.server.library_studio.project("shoot", "angle-a")

    def dry(self, commands, revision=None, expected=200):
        return self.post("command-dry-run", {"session": "shoot", "variant": "angle-a",
                                             "revision": self.p["revision"] if revision is None else revision,
                                             "commands": commands}, expected)

    def batch(self, commands, expected=200):
        return self.post("command-batch", {"session": "shoot", "variant": "angle-a", "revision": self.p["revision"],
                                           "commands": commands}, expected)

    def stage_agent_proposal(self):
        from pausio.local_mcp import StudioClient, call_tool
        client = StudioClient(self.server.server_port)
        grant = dict(session="shoot", assets=[self.ta, self.tb], text=False, prepare=False, variant="angle-a", edit=True)
        status, raw = self.req("POST", "/api/library/grant-session", grant, {"Origin": "http://"+self.host})
        self.assertEqual(status, 200, raw)
        scope = call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        call_tool("pausio_stage_montage_edits", {"scope": scope, "variant": "angle-a", "revision": self.p["revision"],
                                                 "commands": [{"type": "clip.audio.gain",
                                                               "payload": {"clip_id": self.clip_a, "gain_db": -6}}]}, client)
        return self.state()["agent_proposal"]

    def test_success_is_side_effect_free_and_matches_apply(self):
        proposal = self.stage_agent_proposal()
        self.assertIsNotNone(proposal)
        commands = [{"type": "clip.audio.gain", "payload": {"clip_id": self.clip_a, "gain_db": -3}},
                    {"type": "clip.trim", "payload": {"clip_id": self.clip_b, "start_ms": 200, "end_ms": 1200}}]
        before_state, before_tape = self.state(), self.tape()
        result = self.dry(commands)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "human")
        self.assertFalse(result["persisted"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["revision"], self.p["revision"])
        self.assertEqual(result["before_duration_ms"], 2900)
        self.assertEqual(result["projected_duration_ms"], 2500)
        self.assertEqual(result["changed_ranges"]["timeline"]["after"], {"start_ms": 0, "end_ms": 2500})
        self.assertEqual(result["word_intersections"]["status"], "partial")  # no caption word timing here
        self.assertEqual(result["missing_assets"]["assets"], [])
        # Nothing persisted, staged or added to history; the agent proposal survives.
        after_state = self.state()
        self.assertEqual(self.tape(), before_tape)
        self.assertEqual(after_state["project"], before_state["project"])
        self.assertEqual(after_state["agent_proposal"], proposal)
        self.assertEqual(after_state["job"], before_state["job"])
        # Applying the same batch through the human command-batch path gives the projection.
        applied = self.batch(commands)["project"]
        self.assertEqual(applied["duration_ms"], result["projected_duration_ms"])
        self.assertEqual(applied["revision"], self.p["revision"] + 2)
        self.assertEqual([c["clip_id"] for c in applied["clips"]], [self.clip_a, self.clip_b])
        self.assertTrue(applied["can_undo"])
        undone = self.command(applied, "history.undo", {})
        self.assertEqual(undone["duration_ms"], 2900)

    def test_failure_reports_same_error_as_apply_and_changes_nothing(self):
        proposal = self.stage_agent_proposal()
        before_state, before_tape = self.state(), self.tape()
        commands = [{"type": "clip.audio.gain", "payload": {"clip_id": self.clip_a, "gain_db": -3}},
                    {"type": "clip.trim", "payload": {"clip_id": self.clip_b, "start_ms": 200, "end_ms": 9000}}]
        result = self.dry(commands)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_collection"], "stopped_at_first_failing_index")
        self.assertEqual([(e["index"], e["type"], e["code"]) for e in result["errors"]],
                         [(1, "clip.trim", "invalid_payload")])
        self.assertIsNone(result["projected_duration_ms"])
        rejected = self.batch(commands, expected=400)
        self.assertEqual(rejected["error"], result["errors"][0]["message"])
        out_of_range = [{"type": "clip.audio.gain", "payload": {"clip_id": self.clip_a, "gain_db": 40}}]
        bad = self.dry(out_of_range)["errors"][0]
        self.assertEqual((bad["index"], bad["code"]), (0, "invalid_payload"))
        self.assertEqual(self.batch(out_of_range, expected=400)["error"], bad["message"])
        # State-independent rejections are all collected; final approval is never batchable.
        static = self.dry([{"type": "timeline.approve", "payload": {}},
                           {"type": "clip.audio.gain", "payload": {"clip_id": self.clip_a, "gain_db": -1}},
                           {"type": "clip.add", "payload": {"asset_id": "f"*64, "start_ms": 0, "end_ms": 500}}])
        self.assertEqual(static["error_collection"], "all_state_independent_checks")
        self.assertEqual([(e["index"], e["code"]) for e in static["errors"]],
                         [(0, "command_not_allowed"), (2, "asset_not_authorized")])
        self.assertNotIn("agente", static["errors"][0]["message"])
        self.batch([{"type": "timeline.approve", "payload": {}}], expected=400)
        self.assertEqual(self.tape(), before_tape)
        after_state = self.state()
        self.assertEqual(after_state["project"], before_state["project"])
        self.assertEqual(after_state["agent_proposal"], proposal)

    def test_stale_revision_shape_and_request_guards(self):
        ok = [{"type": "clip.audio.gain", "payload": {"clip_id": self.clip_a, "gain_db": -3}}]
        self.dry(ok, revision=self.p["revision"] - 1, expected=409)
        self.dry(ok, revision=str(self.p["revision"]), expected=409)
        self.dry([], expected=400)
        self.dry(ok * 25, expected=400)
        self.post("command-dry-run", {"session": "shoot", "variant": "angle-a", "revision": self.p["revision"],
                                      "commands": ok, "extra": 1}, 400)
        self.post("command-dry-run", {"session": "shoot", "variant": "missing", "revision": self.p["revision"],
                                      "commands": ok}, 400)
        body = json.dumps({"session": "shoot", "variant": "angle-a", "revision": self.p["revision"], "commands": ok}).encode()
        for headers in ({"X-Pausio-Client": "", "Content-Type": "application/json"},
                        {"Content-Type": "application/json", "Origin": "http://evil.example"}):
            conn = http.client.HTTPConnection(self.host, timeout=10)
            try:
                conn.request("POST", "/api/library/command-dry-run", body=body, headers=headers)
                response = conn.getresponse(); response.read()
                self.assertGreaterEqual(response.status, 400)
            finally:
                conn.close()
        # Revision moved by a real edit: the old dry run revision is now stale.
        self.p = self.command(self.p, "clip.audio.gain", {"clip_id": self.clip_a, "gain_db": -1})
        self.dry(ok, revision=self.p["revision"] - 1, expected=409)
        self.assertTrue(self.dry(ok)["ok"])

    def test_existing_motion_batch_still_applies(self):
        effect = {"id": "6"*32, "segment_id": self.clip_a, "start_ms": 100, "end_ms": 1400, "kind": "slow_push",
                  "start_scale_pct": 100, "end_scale_pct": 110, "anchor_x_pct": 50, "anchor_y_pct": 40}
        commands = [{"type": "video.transform.add", "payload": {"effect": effect}}]
        self.assertTrue(self.dry(commands)["ok"])
        self.assertEqual(len(self.batch(commands)["project"]["video_fx"]), 1)

    def test_descriptors_served_to_studio_equal_mcp_descriptors(self):
        from pausio.local_mcp import call_tool
        served = self.post("command-descriptors", {})
        mcp, cursor = [], "0"
        while cursor is not None:
            page = call_tool("pausio_get_capabilities", {"cursor": cursor}, None)
            mcp += page["command_descriptors"]
            cursor = page["next_cursor"]
            self.assertEqual(page["protocol_version"], served["protocol_version"])
        self.assertEqual(served["descriptors"], mcp)
        self.assertEqual(served["batch"]["max_commands"], montage_batch.MAX_BATCH_EDITS)
        self.post("command-descriptors", {"x": 1}, 400)
