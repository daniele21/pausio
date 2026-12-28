"""Local MCP bridge tests: no inference API, no unreviewed approval, v3 catalog only.

The v10 single-source tools and the variant-bound montage/workflow tools were
removed at the switch to Studio v3 (Appendix A of docs/PRODUCTION_TREE_PLAN.md);
the bridge refuses them before any Studio request.
"""
from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from pausio.local_mcp import (
    StudioClient, MCPToolError, TOOLS, call_tool, response_for, serve_stdio
)
from pausio.mcp_tool_catalog import (LEGACY_TOOL_DESTINATIONS, PRODUCTION_TOOLS, REMOVED_TOOL_NAMES,
                                     STAYING_TOOL_NAMES, TOOL_ARGUMENT_BRANCHES, capabilities_report)
from pausio.studio import StudioWorkspace, create_server

SCOPE = "1" * 32


class RecordingStudio:
    def __init__(self):
        self.requests = []

    def request(self, method, path, payload=None):
        self.requests.append((method, path, payload))
        return {"sessions": []}


class LocalMCPProtocolTests(unittest.TestCase):
    def setUp(self):
        self.studio = RecordingStudio()

    def test_catalog_is_the_staying_tools_plus_v3(self):
        names = [t["name"] for t in TOOLS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual((len(STAYING_TOOL_NAMES), len(PRODUCTION_TOOLS), len(TOOLS)), (20, 15, 35))
        self.assertEqual(len(LEGACY_TOOL_DESTINATIONS), 69)
        self.assertEqual(set(STAYING_TOOL_NAMES), {n for n, d in LEGACY_TOOL_DESTINATIONS.items() if d == "stays"})
        self.assertTrue(REMOVED_TOOL_NAMES.isdisjoint(names))
        for name in ("pausio_export", "pausio_approve", "pausio_get_project", "pausio_apply_command",
                     "pausio_render_approved_video", "pausio_apply_montage_edits", "pausio_create_variant"):
            self.assertNotIn(name, names)
        for tool in TOOLS:
            with self.subTest(tool=tool["name"]):
                schema = tool["inputSchema"]
                self.assertFalse(schema["additionalProperties"])
                # Every tool with arguments beyond discovery is bound to the project scope.
                if tool["name"] not in ("pausio_list_sessions", "pausio_get_capabilities", "pausio_get_scene_templates"):
                    self.assertIn("scope", schema["required"], tool["name"])
                self.assertFalse({"variant", "revision", "version", "clip_id"} & set(schema["properties"]))

    def test_session_tools_are_closed(self):
        from pausio.mcp_tool_catalog import SESSION_TOOLS
        for tool in SESSION_TOOLS:
            self.assertEqual(tool["annotations"]["readOnlyHint"], "prepare" not in tool["name"])
            with self.assertRaises(MCPToolError):
                call_tool(tool["name"], {"path": "/tmp"}, self.studio)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_list_sessions", {"full_director": True}, self.studio)
        self.assertEqual(self.studio.requests, [])
        self.assertEqual(call_tool("pausio_list_sessions", {}, self.studio), {"sessions": []})
        # The bridge reaches only the one Studio dispatch, never consent actions.
        for path in ("/api/library/grant-session", "/api/library/revoke-session", "/api/state",
                     "/api/command", "/api/jobs", "/api/library/batch-status", "/api/library/read-pack"):
            with self.assertRaises(MCPToolError):
                StudioClient(1).request("POST", path, {})

    def test_removed_tools_are_refused_before_any_studio_request(self):
        for name in sorted(REMOVED_TOOL_NAMES):
            with self.subTest(name=name):
                with self.assertRaisesRegex(MCPToolError, "removed"):
                    call_tool(name, {}, self.studio)
        self.assertEqual(self.studio.requests, [])
        with self.assertRaisesRegex(MCPToolError, "Unknown"):
            call_tool("pausio_unsupported", {}, self.studio)
        with self.assertRaises(ValueError):
            StudioClient(65536)

    def test_project_branches_and_variant_arguments_are_refused(self):
        studio = Mock()
        call_tool("pausio_analyze_montage_pauses", {"scope": SCOPE, "assets": ["a" * 64]}, studio)
        self.assertEqual(studio.request.call_args.args[2],
                         {"operation": "pausio_analyze_montage_pauses", "arguments": {"scope": SCOPE, "assets": ["a" * 64]}})
        for bad in ({"scope": SCOPE, "variant": "a", "revision": 1, "clip_id": "2" * 32},
                    {"scope": SCOPE, "assets": ["a" * 64], "clip_id": "2" * 32},
                    {"scope": SCOPE}):
            with self.subTest(bad=sorted(bad)), self.assertRaises(MCPToolError):
                call_tool("pausio_analyze_montage_pauses", bad, studio)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_take_frame", {"scope": SCOPE, "variant": "a", "revision": 1,
                                                "asset_id": "a" * 64, "at_ms": 0}, studio)
        self.assertEqual(studio.request.call_count, 1)
        for name, branches in TOOL_ARGUMENT_BRANCHES.items():
            with self.subTest(name=name):
                self.assertTrue(all("variant" not in b["properties"] for b in branches.values()))

    def test_scene_template_catalog_includes_hyperframes_recipes(self):
        tools = call_tool("pausio_get_scene_templates", {}, self.studio)
        self.assertEqual(tools["timebase"], "output")
        self.assertEqual([x["id"] for x in tools["templates"]],
                         ["floating_insight", "permission_mock", "code_inspector", "metric_spotlight", "stat_reveal",
                          "permission_dialog", "dashboard_split", "code_highlight", "comparison_card", "process_flow",
                          "takeaway_card"])
        self.assertTrue(tools["recipes"])
        self.assertTrue(tools["hyperframes"])
        self.assertEqual(self.studio.requests, [])
        for invalid in ({"x": 0}, None, []):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_get_scene_templates", invalid, self.studio)

    def test_capability_report_is_truthful(self):
        report = capabilities_report()
        self.assertEqual(report["protocol_version"], "pausio.capabilities/2")
        self.assertEqual(report["tool_count"], len(TOOLS))
        self.assertEqual(report["transport"], "local_stdio_only")
        self.assertFalse(report["feature_flags"]["final_approval"]["available"])
        self.assertIn("video.overlay.add", report["commands"]["types"])
        self.assertNotIn("timeline.approve", report["commands"]["types"])
        profiles = report["commands"]["command_discovery"]["style_profiles"]["profiles"]
        self.assertIn("moltisanti_signature", [p["profile_id"] for p in profiles])
        self.assertIn("dynamic face tracking", report["commands"]["not_supported"])
        self.assertNotIn("legacy", json.dumps(report["feature_flags"]))
        self.assertEqual(set(report["tool_names"]), {t["name"] for t in TOOLS})
        page = call_tool("pausio_get_capabilities", {"command_types": ["caption.retime"]}, self.studio)
        self.assertEqual(page["command_descriptors"][0]["clock"], "source")
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_capabilities", {"command_types": ["timeline.approve"]}, self.studio)
        self.assertEqual(self.studio.requests, [])

    def test_initialize_tool_list_and_notifications(self):
        initialized = response_for({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, self.studio)
        self.assertEqual(initialized["result"]["protocolVersion"], "2025-03-26")
        listing = response_for({"jsonrpc": "2.0", "id": "list", "method": "tools/list"}, self.studio)
        self.assertEqual(len(listing["result"]["tools"]), len(TOOLS))
        self.assertIsNone(response_for({"jsonrpc": "2.0", "method": "notifications/initialized"}, self.studio))

    def test_stdio_jsonrpc_wire_and_notifications(self):
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        inp = io.StringIO("".join(json.dumps(x) + "\n" for x in lines))
        out = io.StringIO()
        serve_stdio(8765, inp, out)
        replies = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([x["id"] for x in replies], [1, 2])
        self.assertIn("tools", replies[1]["result"])

    def test_removed_tool_wire_response_is_an_error(self):
        reply = response_for({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                              "params": {"name": "pausio_get_project", "arguments": {}}}, self.studio)
        self.assertTrue(reply["result"]["isError"])
        self.assertEqual(reply["id"], 8)


class LiveLoopbackMCPTests(unittest.TestCase):
    def test_reads_actual_running_studio_and_studio_refuses_removed_tools(self):
        tmp = tempfile.TemporaryDirectory()
        workspace = StudioWorkspace()
        server = create_server(port=0, workspace=workspace, library_directory=Path(tmp.name) / "library")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            client = StudioClient(server.server_port)
            self.assertEqual(call_tool("pausio_list_sessions", {}, client), {"sessions": []})
            # Studio refuses removed tools too, not only the bridge catalog.
            for name in ("pausio_get_montage", "pausio_apply_montage_edits", "pausio_list_variants",
                         "pausio_get_editorial_workflow", "pausio_prepare_take_proxies"):
                with self.subTest(name=name), self.assertRaises(MCPToolError):
                    client.request("POST", "/api/library/session-tools",
                                   {"operation": name, "arguments": {"scope": SCOPE}})
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)
            workspace.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
