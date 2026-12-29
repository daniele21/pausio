"""Local MCP bridge tests: no inference API, no unreviewed export."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from pausio.local_mcp import (
    StudioClient, MCPToolError, TOOLS, call_tool, response_for, serve_stdio
)
from pausio.studio import StudioWorkspace, create_server
from pausio.media import probe


class FakeStudio:
    def __init__(self):
        self.requests = []

    def request(self, method, path, payload=None):
        self.requests.append((method, path, payload))
        if path == "/api/editorial/suggest":
            return {"engine": "pausio-editorial-v1",
                    "preset": payload["preset"],
                    "base_revision": payload["revision"], "candidates": []}
        if path == "/api/visual-fx/suggest":
            return {"engine": "pausio.visualfx.cut-phrase-v1", "preset": payload["preset"],
                    "base_revision": payload["revision"], "candidates": [],
                    "media_sha256": "a" * 64}
        if path == "/api/command":
            return {"project_revision": 5, "last_command": "caption.correct",
                    "approved": False, "preview_ready": False}
        if path == "/api/jobs":
            return {"job": {"status": "running", "kind": payload["kind"]},
                    "preview_ready": False}
        return {"project_revision": 4, "media_id": "test",
                "approved": getattr(self, "approved", False),
                "export_ready": False, "preview_range_ready": False,
                "file": "take.mp4", "recovery_warning": "/Users/private/path",
                "secret_local_key": "must-never-be-visible",
                "transcript": {"segments": [{"text": "ciao"}]},
                "job": {"status": "idle"}, "preview_ready": False}


class LocalMCPProtocolTests(unittest.TestCase):
    def test_pause_preset_optional(self):
        from unittest.mock import Mock
        studio = Mock()
        args = dict(scope="1"*32, variant="a", revision=1, clip_id="2"*32)
        for extra in ({}, {"preset":"balanced"}, {"preset":"dynamic"}):
            call_tool("pausio_analyze_montage_pauses", {**args, **extra}, studio)
            self.assertEqual(studio.request.call_args.args[2]["arguments"], {**args, **extra})
        with self.assertRaises(MCPToolError):
            call_tool("pausio_analyze_montage_pauses", {**args, "path":"x"}, studio)

    def test_session_tools_are_closed(self):
        from pausio.mcp_tool_catalog import SESSION_TOOLS
        for tool in SESSION_TOOLS:
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
            self.assertEqual(tool["annotations"]["readOnlyHint"], "prepare" not in tool["name"])
            with self.assertRaises(MCPToolError):
                call_tool(tool["name"], {"path":"/tmp"}, FakeStudio())
        self.assertEqual(call_tool("pausio_get_capabilities",{},FakeStudio())["feature_flags"]["director_until_revoked"],
                         {"available": True, "requires": ["human_in_studio"]})
        self.assertEqual(call_tool("pausio_get_capabilities",{},FakeStudio())["feature_flags"]["full_director"],
                         {"available": True, "requires": ["human_in_studio"]})
        with self.assertRaises(MCPToolError):
            call_tool("pausio_list_sessions", {"full_director": True}, FakeStudio())
        with self.assertRaises(MCPToolError):
            call_tool("pausio_list_sessions", {"director_until_revoked": True}, FakeStudio())
        for action in ("grant-session", "revoke-session"):
            with self.assertRaises(MCPToolError):
                StudioClient(1).request("POST", "/api/library/"+action, {})

    def test_scoped_batch_status(self):
        studio=FakeStudio()
        self.assertIn("pausio_get_batch_status",{t["name"] for t in TOOLS})
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_batch_status",{"session":"other"},studio)
        self.assertEqual(studio.requests,[])
        self.assertEqual(call_tool("pausio_get_batch_status",{},studio),{})
        self.assertEqual(studio.requests,[("POST","/api/library/batch-status",{})])

    def setUp(self):
        self.studio = FakeStudio()

    def test_initialize_and_tool_list(self):
        initialized = response_for({"jsonrpc": "2.0", "id": 1,
                                    "method": "initialize", "params": {}}, self.studio)
        self.assertEqual(initialized["result"]["protocolVersion"], "2025-03-26")
        listing = response_for({"jsonrpc": "2.0", "id": "list",
                                "method": "tools/list"}, self.studio)
        tools = {t["name"] for t in listing["result"]["tools"]}
        self.assertIn("pausio_get_project", tools)
        self.assertIn("pausio_render_preview", tools)
        self.assertIn("pausio_get_capabilities", tools)
        self.assertIn("pausio_get_scene_templates", tools)
        self.assertIn("pausio_suggest_editorial", tools)
        self.assertIn("pausio_preview_range", tools)
        self.assertIn("pausio_render_approved_video", tools)
        self.assertNotIn("pausio_export", tools)
        self.assertNotIn("pausio_approve", tools)
        self.assertEqual(len(tools), len(TOOLS))
        self.assertIsNone(response_for({"jsonrpc": "2.0",
                                        "method": "notifications/initialized"}, self.studio))

    def test_read_project_omits_transcript_until_requested(self):
        project = call_tool("pausio_get_project", {}, self.studio)
        self.assertNotIn("transcript", project)
        self.assertNotIn("secret_local_key", project)
        self.assertNotIn("recovery_warning", project)
        self.assertEqual(project["project_revision"], 4)
        transcript = call_tool("pausio_get_transcript", {}, self.studio)
        self.assertEqual(transcript["transcript"]["segments"][0]["text"], "ciao")

    def test_scene_template_catalog_and_typed_agent_command(self):
        tools=call_tool("pausio_get_scene_templates",{},self.studio)
        self.assertEqual(tools["timebase"],"output")
        self.assertEqual([x["id"] for x in tools["templates"]],
                         ["floating_insight","permission_mock","code_inspector","metric_spotlight","stat_reveal","permission_dialog","dashboard_split","code_highlight","comparison_card","process_flow","takeaway_card",
                          "avorio_title_v1", "avorio_action_v1", "avorio_code_v1",
                          "avorio_rules_v1", "avorio_check_v1"])
        self.assertEqual(self.studio.requests,[])
        for kind in ("scene.template.add","scene.template.update",
                     "scene.template.remove"):
            request={"revision":4,"type":kind,"payload":{"scene":{}}}
            result=call_tool("pausio_apply_command",request,self.studio)
            self.assertFalse(result["approved"])
            self.assertEqual(self.studio.requests[-1],
                             ("POST","/api/command",request))
        for invalid in ({"x":0},None,[]):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_get_scene_templates",invalid,self.studio)

    def test_typed_edit_revision_passthrough_and_preview(self):
        request = {"revision": 4, "type": "caption.correct",
                   "payload": {"caption_id": "a" * 32, "text": "Corretto"}}
        changed = call_tool("pausio_apply_command", request, self.studio)
        self.assertEqual(changed["project_revision"], 5)
        self.assertFalse(changed["approved"])
        self.assertEqual(self.studio.requests[-1],
                         ("POST", "/api/command", request))
        preview = call_tool("pausio_render_preview", {}, self.studio)
        self.assertEqual(preview["job"]["kind"], "preview")
        self.assertEqual(self.studio.requests[-1][1], "/api/jobs")

    def test_visual_fx_proposals_are_read_only_and_edits_are_allowlisted(self):
        response=call_tool("pausio_suggest_visual_fx",
                           {"revision":4,"preset":"naturale"},self.studio)
        self.assertEqual(response["candidates"],[])
        self.assertEqual(self.studio.requests[-1],(
            "POST","/api/visual-fx/suggest",{"revision":4,"preset":"naturale"}))
        for candidate in ({"revision":4,"preset":"drop_tables"},
                          {"revision":True,"preset":"naturale"},
                          {"revision":4,"preset":"naturale","url":"http://evil.test"}):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_suggest_visual_fx",candidate,self.studio)
        for kind in ("graphic.overlay.add","graphic.overlay.update",
                     "graphic.overlay.remove","image.overlay.update",
                     "image.overlay.remove","audio.mixer.configure",
                     "audio.clip.mix","caption.retime","caption.clear",
                     "segment.insert","segment.remove","timeline.keep_all",
                     "video.transform.add","video.transform.update",
                     "video.transform.remove", "video.transition.add",
                     "video.transition.update", "video.transition.remove"):
            request={"revision":4,"type":kind,"payload":{}}
            changed=call_tool("pausio_apply_command",request,self.studio)
            self.assertEqual(changed["project_revision"],5)
            self.assertEqual(self.studio.requests[-1],("POST","/api/command",request))
        self.assertNotIn("pausio_export", {t["name"] for t in TOOLS})

    def test_agent_cannot_approve_export_or_exfiltrate_via_tools(self):
        for operation in ("timeline.approve", "history.undo", "audio.add",
                          "image.overlay.add",
                          "project.import", "video.export"):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_apply_command",
                          {"revision": 4, "type": operation, "payload": {}}, self.studio)
        for bad in (None, [], {"oops": True}):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_get_project", bad, self.studio)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_unsupported", {}, self.studio)
        with self.assertRaises(ValueError):
            StudioClient(65536)

    def test_capability_report_is_truthful_and_no_implicit_asset_import(self):
        inventory = call_tool("pausio_get_capabilities", {}, self.studio)
        profiles = inventory["multi_take"]["command_discovery"]["style_profiles"]["profiles"]
        self.assertIn("moltisanti_signature", [p["profile_id"] for p in profiles])
        self.assertEqual(inventory["transport"], "local_stdio_only")
        self.assertIn("graphic.overlay.add", inventory["allowed_edit_commands"])
        self.assertIn("image.overlay.update", inventory["allowed_edit_commands"])
        self.assertNotIn("timeline.approve", inventory["allowed_edit_commands"])
        self.assertNotIn("audio.add", inventory["allowed_edit_commands"])
        self.assertIn("video B-roll files in the legacy v10 editor (supported in v11)", inventory["unsupported"])
        self.assertNotIn("video.overlay.add", inventory["allowed_edit_commands"])
        self.assertIn("video.overlay.add", inventory["multi_take"]["commands"])
        self.assertIn("pausio_import_montage_asset", inventory["multi_take"]["tools"])
        self.assertIn("pausio_analyze_montage_face", inventory["multi_take"]["tools"])
        for tool in ("pausio_apply_montage_edits", "pausio_get_take_frame", "pausio_get_take_audio"):
            self.assertIn(tool, inventory["multi_take"]["tools"])
        self.assertNotIn("timeline.approve", inventory["multi_take"]["commands"])
        self.assertIn("dynamic face tracking", inventory["multi_take"]["not_supported"])
        self.assertEqual(self.studio.requests, [])

    def test_editorial_preview_range_and_offline_transcription(self):
        item=call_tool("pausio_suggest_editorial", {
            "revision":4, "preset":"clean_tech"}, self.studio)
        self.assertEqual(item["preset"], "clean_tech")
        self.assertEqual(self.studio.requests[-1], ("POST", "/api/editorial/suggest",
            {"revision":4, "preset":"clean_tech"}))
        for settings in ({"revision":True,"preset":"educational"},
                         {"revision":4,"preset":"nonexistent"},
                         {"revision":4,"preset":"educational","url":"unsafe"}):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_suggest_editorial", settings, self.studio)
        clip=call_tool("pausio_preview_range", {
            "range_start_ms":500, "range_duration_ms":2500}, self.studio)
        self.assertEqual(clip["job"]["kind"], "preview_range")
        self.assertEqual(self.studio.requests[-1], ("POST", "/api/jobs", {
            "kind":"preview_range","range_start_ms":500,"range_duration_ms":2500}))
        for bad in ({"range_start_ms": True,"range_duration_ms":500},
                    {"range_start_ms":-1,"range_duration_ms":500},
                    {"range_start_ms":0,"range_duration_ms":10001},
                    {"range_start_ms":0,"range_duration_ms":500,"extra":0}):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_preview_range",bad,self.studio)
        call_tool("pausio_start_transcription", {}, self.studio)
        self.assertEqual(self.studio.requests[-1],
                         ("POST", "/api/jobs", {"kind": "transcribe"}))

    def test_final_render_requires_prior_manual_approval(self):
        with self.assertRaisesRegex(MCPToolError, "Conferma"):
            call_tool("pausio_render_approved_video", {}, self.studio)
        self.assertEqual(self.studio.requests[-1][1],"/api/state")
        self.studio.approved=True
        reply=call_tool("pausio_render_approved_video", {}, self.studio)
        self.assertEqual(reply["job"]["kind"],"render")
        self.assertEqual(self.studio.requests[-1],
                         ("POST", "/api/jobs", {"kind": "render"}))
        self.assertIn("Mac",reply["message"])

    def test_stdio_jsonrpc_wire_and_notifications(self):
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        inp = io.StringIO("".join(json.dumps(x) + "\n" for x in lines))
        out = io.StringIO()
        # Avoid a network round trip: the above only tests MCP handshakes.
        serve_stdio(8765, inp, out)
        replies = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(len(replies), 2)
        self.assertEqual([x["id"] for x in replies], [1, 2])
        self.assertIn("tools", replies[1]["result"])

    def test_tool_call_wire_response(self):
        reply = response_for({
            "jsonrpc": "2.0", "id": 8, "method": "tools/call",
            "params": {"name": "pausio_get_project", "arguments": {}}
        }, self.studio)
        self.assertFalse(reply["result"]["isError"])
        self.assertNotIn("transcript", reply["result"]["structuredContent"])
        self.assertEqual(reply["id"], 8)


class LiveLoopbackMCPTests(unittest.TestCase):
    def test_reads_actual_running_studio_not_a_mock(self):
        workspace = StudioWorkspace()
        server = create_server(port=0, workspace=workspace)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            client = StudioClient(server.server_port)
            actual = call_tool("pausio_get_project", {}, client)
            self.assertIn("project_revision", actual)
            self.assertIsNone(actual["file"])
            status = call_tool("pausio_get_job_status", {}, client)
            self.assertEqual(status["job"]["status"], "idle")
            with self.assertRaisesRegex(MCPToolError, "Conferma"):
                call_tool("pausio_render_approved_video", {}, client)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)
            workspace.close()


    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "FFmpeg/FFprobe not installed")
    def test_local_mcp_edits_real_studio_previews_and_renders_only_after_approval(self):
        """Synthetic full path: MCP -> actual Studio reducer -> actual FFmpeg."""
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "speech-test.mp4"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=160x288:r=15:d=1.7",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1.7",
                "-shortest", "-c:v", "mpeg4", "-c:a", "aac", str(source)
            ], timeout=45, check=True)
            workspace = StudioWorkspace()
            server = create_server(port=0, workspace=workspace)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                candidate, label = workspace.begin_import("speech-test.mp4")
                shutil.copyfile(source, candidate)
                workspace.finish_import(candidate, label, probe(candidate))
                client = StudioClient(server.server_port)

                capabilities = call_tool("pausio_get_capabilities", {}, client)
                self.assertIn("graphic.overlay.add", capabilities["allowed_edit_commands"])
                call_tool("pausio_start_pause_analysis", {}, client)

                def completed(kind):
                    for _ in range(300):
                        status = call_tool("pausio_get_job_status", {}, client)
                        job = status["job"]
                        if job["kind"] == kind and job["status"] in {"failed","completed"}:
                            self.assertEqual(job["status"], "completed",job["error"])
                            return status
                        time.sleep(0.1)
                    self.fail("Timed out waiting for Pausio MCP job "+kind)

                completed("analyze")
                project = call_tool("pausio_get_project", {}, client)
                self.assertTrue(project["plan"])
                revised = call_tool("pausio_apply_command", {
                    "revision": project["project_revision"],
                    "type": "timeline.keep_all", "payload": {}
                }, client)
                self.assertGreater(revised["project_revision"], project["project_revision"])
                self.assertFalse(revised["approved"])
                with self.assertRaises(MCPToolError):
                    call_tool("pausio_render_approved_video", {}, client)

                clip = call_tool("pausio_preview_range", {
                    "range_start_ms":0, "range_duration_ms":700
                }, client)
                self.assertEqual(clip["job"]["kind"], "preview_range")
                self.assertTrue(completed("preview_range")["preview_range_ready"])
                self.assertTrue((workspace.directory / "preview-range.mp4").is_file())

                # Represents the human's explicit UI confirmation, not an MCP tool.
                state = workspace.snapshot()
                workspace.command({"revision":state["project_revision"],
                                   "type":"timeline.approve","payload":{}})
                render = call_tool("pausio_render_approved_video", {}, client)
                self.assertEqual(render["job"]["kind"], "render")
                self.assertTrue(completed("render")["export_ready"])
                final = workspace.directory / "export.mp4"
                self.assertTrue(final.is_file())
                self.assertTrue(probe(final).duration_ms > 500)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)
                workspace.close()


class ProductionToolContract(unittest.TestCase):
    def test_scoped_transport_and_annotations(self):
        from pausio.montage_access import PRODUCTION_OPS
        catalog = {tool["name"]: tool for tool in TOOLS}
        studio = FakeStudio()
        for name, action in PRODUCTION_OPS.items():
            with self.subTest(name=name):
                self.assertEqual(catalog[name]["annotations"]["readOnlyHint"],
                                 action not in ("save", "apply", "feedback"))
                args = dict(scope="a" * 32, revision=3, variant="base", data={})
                call_tool(name, args, studio)
                self.assertEqual(studio.requests[-1], (
                    "POST", "/api/library/session-tools", {"operation": name, "arguments": args}))
                with self.assertRaises(MCPToolError):
                    call_tool(name, dict(args, approve=True), studio)
                with self.assertRaises(MCPToolError):
                    call_tool(name, {k: v for k, v in args.items() if k != "revision"}, studio)

    def test_no_production_access_on_restricted_or_cross_variant_grants(self):
        from types import SimpleNamespace
        from pausio.media_library import LibraryError
        from pausio.montage_access import MontageAccess, PRODUCTION_OPS
        access = SimpleNamespace(full_director=False, edit=True, text=True,
                                 scope="a" * 32, variant="base")
        montage = MontageAccess()
        for name in PRODUCTION_OPS:
            with self.subTest(name=name):
                args = dict(scope=access.scope, revision=1, variant="base", data={})
                access.full_director = False
                with self.assertRaises(LibraryError):
                    montage.handle(access, None, name, args)
                access.full_director = True
                for other in ({"variant": "other"}, {"scope": "b" * 32}):
                    with self.assertRaises(LibraryError):
                        montage.handle(access, None, name, dict(args, **other))


class DirectorProductionContract(unittest.TestCase):
    def test_planning_and_edit_discovery(self):
        from pausio.mcp_tool_catalog import capabilities_report
        from pausio.montage_access import MONTAGE_OPERATIONS, MONTAGE_EDIT_TYPES, MAX_BATCH_EDITS
        schemas = {t["name"]: t["inputSchema"] for t in TOOLS}
        self.assertEqual(len(schemas), len(TOOLS))
        choices = schemas["pausio_select_editorial_alternative"]["properties"]["alternative_ids"]
        self.assertEqual(choices["maxItems"], 4)
        self.assertTrue(choices["uniqueItems"])
        audio_choices = schemas["pausio_select_editorial_alternative"]["properties"]["audio_choices"]
        self.assertEqual(audio_choices["maxItems"], 4)
        self.assertEqual(audio_choices["items"]["required"], ["analysis_id", "alternative_id"])
        self.assertIn("content_alternative_id", schemas["pausio_save_editorial_analysis"]["properties"])
        # Explicit catalog size: 43 at the social-production baseline, +1 D2 validate, +1 D3 readiness,
        # +1 D4 draft comparison (no snapshot tool: drafts come from the existing history),
        # +1 SP-06 experiment log write (its reads ride on compare's experiment_log),
        # +6 sequential editorial workflow v2 tools, +3 variant list/create/duplicate.
        brand = schemas["pausio_apply_editorial_brand"]
        self.assertNotIn("outro", brand["required"])
        self.assertEqual(brand["properties"]["outro"]["enum"], ["A", "B", "off"])
        self.assertIn("ibrida_avorio", schemas["pausio_apply_editorial_brand"]["properties"]["profile_id"]["enum"])
        description = next(t["description"] for t in TOOLS if t["name"] == "pausio_apply_montage_edits")
        self.assertIn("graphic.overlay.add", description)
        self.assertIn("caption.emphasis.set", description)
        for name in ("sync_sound_library", "save_sound_profile"):
            self.assertFalse(next(t for t in TOOLS if t["name"] == "pausio_"+name)["annotations"]["readOnlyHint"])
        self.assertEqual(len(schemas["pausio_audition_brand_sound"]["properties"]["sound_id"]["enum"]), 75)
        self.assertIn("version", schemas["pausio_plan_sound_direction"]["required"])
        mix = schemas["pausio_save_sound_profile"]["properties"]["settings"]["properties"]["smart_mix"]
        self.assertEqual(mix["properties"]["mode"]["enum"], ["inherit","on","off"])
        qa = next(t for t in TOOLS if t["name"] == "pausio_check_sound_quality")
        self.assertTrue(qa["annotations"]["readOnlyHint"])
        self.assertEqual(set(qa["inputSchema"]["required"]), {"scope","variant","revision","version"})
        self.assertIn("quality", schemas["pausio_save_sound_profile"]["properties"]["settings"]["properties"])
        self.assertIn("video_choices", schemas["pausio_select_editorial_alternative"]["properties"])
        self.assertIn("pausio_branch_editorial_choices", schemas)
        self.assertFalse(next(t for t in TOOLS if t["name"] == "pausio_branch_editorial_choices")["annotations"]["readOnlyHint"])
        self.assertEqual(len(TOOLS), 76)
        review = schemas["pausio_save_editorial_analysis"]["properties"]
        self.assertEqual(review["alternatives"]["maxItems"], 4)
        self.assertFalse(review["restore_cut"]["additionalProperties"])
        self.assertEqual(set(review["restore_cut"]["required"]), {"analysis_id", "alternative_id", "cut_id"})
        trial = next(t["inputSchema"] for t in TOOLS if t["name"] == "pausio_generate_editorial_trials")
        self.assertEqual(set(trial["required"]), {"scope","variant","revision","version"})
        self.assertEqual(trial["properties"]["mode"]["enum"], ["auto","semantic","rhythm"])
        self.assertIn("silero", trial["properties"]["vad"]["enum"])
        record = schemas["pausio_record_montage_experiment"]
        self.assertSetEqual(set(record["required"]), {"scope", "variant", "revision", "variable", "verdict"})
        self.assertSetEqual(set(record["properties"]), {"scope", "variant", "revision", "baseline", "candidate",
                                                        "variable", "verdict", "note"})
        self.assertFalse(record["additionalProperties"])
        self.assertEqual(record["properties"]["verdict"]["enum"], ["kept", "reverted", "undecided"])
        self.assertEqual(record["properties"]["note"]["maxLength"], 280)
        self.assertNotIn("anyOf", json.dumps(record))
        self.assertFalse(next(t for t in TOOLS if t["name"] == "pausio_record_montage_experiment")["annotations"]["readOnlyHint"])
        compare = schemas["pausio_compare_montage_drafts"]
        self.assertSetEqual(set(compare["required"]), {"scope", "variant", "revision"})
        self.assertSetEqual(set(compare["properties"]), {"scope", "variant", "revision", "baseline", "candidate"})
        self.assertFalse(compare["additionalProperties"])
        self.assertEqual(compare["properties"]["baseline"]["type"], "object")  # portable: omit for default
        self.assertNotIn("anyOf", json.dumps(compare))
        self.assertTrue(next(t for t in TOOLS if t["name"] == "pausio_compare_montage_drafts")["annotations"]["readOnlyHint"])
        readiness = schemas["pausio_get_montage_readiness"]
        self.assertSetEqual(set(readiness["required"]), {"scope", "variant", "revision"})
        self.assertFalse(readiness["additionalProperties"])
        tool = next(t for t in TOOLS if t["name"] == "pausio_get_montage_readiness")
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        report = capabilities_report()["multi_take"]
        self.assertSetEqual(set(report["tools"]), set(MONTAGE_OPERATIONS))
        self.assertSetEqual(set(report["commands"]), set(MONTAGE_EDIT_TYPES))
        self.assertNotIn("timeline.approve", report["commands"])
        self.assertTrue(next(t for t in TOOLS if t["name"] == "pausio_validate_montage_edits")["annotations"]["readOnlyHint"])
        for action in ("stage", "apply", "validate"):
            batch = schemas[f"pausio_{action}_montage_edits"]
            # validate accepts exactly one of commands or (SP-04) recipe; stage/apply require commands.
            required = {"scope", "variant", "revision"} | ({"commands"} if action != "validate" else set())
            self.assertTrue(required <= set(batch["required"]))
            if action == "validate":
                self.assertIn("recipe", batch["properties"])
            commands = batch["properties"]["commands"]
            self.assertEqual(commands["maxItems"], MAX_BATCH_EDITS)
            types = commands["items"]["properties"]["type"]["enum"]
            self.assertSetEqual(set(types), set(MONTAGE_EDIT_TYPES))
        vad = schemas["pausio_analyze_montage_pauses"]
        self.assertNotIn("clip_id", vad["required"])
        self.assertTrue({"clip_id", "assets", "engine", "level", "preset"} <= vad["properties"].keys())
        self.assertIn("compare", vad["properties"]["preset"]["enum"])

    def test_d1_capabilities_version_lookup_and_pause_branches(self):
        from unittest.mock import Mock
        from pausio.montage_access import MONTAGE_EDIT_TYPES
        report = call_tool("pausio_get_capabilities", {}, FakeStudio())
        self.assertEqual(report["protocol_version"], "pausio.capabilities/2")
        self.assertEqual(report["tool_count"], len(TOOLS))
        self.assertEqual({row["type"] for row in report["multi_take"]["command_discovery"]["index"]}, set(MONTAGE_EDIT_TYPES))
        page = call_tool("pausio_get_capabilities", {"command_types": ["caption.retime"]}, FakeStudio())
        self.assertEqual(page["command_descriptors"][0]["clock"], "source")
        audio_desc = call_tool("pausio_get_capabilities",
                               {"command_types": ["audio.master.configure", "audio.mixer.configure", "audio.add"]},
                               FakeStudio())["command_descriptors"]
        by_type = {d["type"]: d for d in audio_desc}
        self.assertIn("medium", by_type["audio.master.configure"]["payload"]["properties"]["denoise"]["enum"])
        self.assertEqual(by_type["audio.master.configure"]["payload"]["properties"]["voice_profile"]["enum"],
                         ["off", "clean", "broadcast"])
        self.assertIn("voiceover", by_type["audio.mixer.configure"]["payload"]["properties"]["buses"]["properties"])
        self.assertIn("voiceover", by_type["audio.add"]["payload"]["properties"]["clip"]["properties"]["bus"]["enum"])
        import_tool = next(t for t in TOOLS if t["name"] == "pausio_import_montage_asset")
        self.assertIn("voiceover", import_tool["inputSchema"]["properties"]["role"]["enum"])
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_capabilities", {"command_types": ["timeline.approve"]}, FakeStudio())
        base = dict(scope="1"*32, variant="a", revision=1)
        studio = Mock()
        call_tool("pausio_analyze_montage_pauses", {**base, "assets": ["a"*64]}, studio)
        self.assertEqual(studio.request.call_count, 1)
        for bad in ({**base, "assets": ["a"*64], "clip_id": "2"*32}, base):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_analyze_montage_pauses", bad, studio)
        self.assertEqual(studio.request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
