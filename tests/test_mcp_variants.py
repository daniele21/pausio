"""Variant list/create/duplicate: shared service, live Studio HTTP and MCP parity."""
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

from pausio.local_mcp import MCPToolError, StudioClient, call_tool
from pausio.media_library import LibraryError
from pausio.montage_variants import copy_tape
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape
from pausio.studio import StudioWorkspace, create_server


def _clip(asset, ident, start=0, end=500):
    return {"clip_id": ident * 32, "source": {"sha256": asset, "filename": "t.mp4", "duration_ms": 4000,
                                              "has_audio": True}, "start_ms": start, "end_ms": end}


class CopyTapeTests(unittest.TestCase):
    def setUp(self):
        a = "a" * 64
        tape = (ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", _clip(a, "1"))
                .append("timeline.approve", {}).append("clip.add", _clip(a, "2", 500, 900)))
        self.tape = tape.undo()  # cursor after approve; clip 2 is the redo tail

    def test_full_keeps_redo_tail_and_drops_approval(self):
        self.assertTrue(self.tape.view.approved)
        copy = copy_tape(self.tape, "full")
        self.assertFalse(copy.view.approved)
        self.assertEqual([c["type"] for c in copy.commands], ["clip.add", "clip.add"])
        self.assertEqual(copy.history_cursor, 1)
        self.assertEqual(copy.view.clips, self.tape.view.clips)
        self.assertTrue(copy.can_redo)

    def test_active_drops_redo_tail(self):
        copy = copy_tape(self.tape, "active")
        self.assertEqual(len(copy.commands), 1)
        self.assertFalse(copy.can_redo)
        self.assertEqual(copy.view.clips, self.tape.view.clips)

    def test_unknown_history_mode(self):
        with self.assertRaises(LibraryError):
            copy_tape(self.tape, "everything")


def _make_video(path: Path, seconds: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s=240x320:r=24:d={seconds}",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", str(seconds), "-c:v", "libx264",
                    "-threads", "1", "-c:a", "aac", "-shortest", str(path)], check=True, timeout=30)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required")
class VariantParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        take = root / "take.mp4"
        _make_video(take, 4)
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=root / "library")
        self.service = self.server.library_studio
        self.service.mutate("create", {"session": "shoot", "title": "Variants"})
        self.service.mutate("variant", {"session": "shoot", "variant": "draft-a"})
        with take.open("rb") as f:
            self.asset = self.service.import_stream("shoot", take.name, f, take.stat().st_size)["asset_id"]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.client = StudioClient(self.port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace.close()
        self.tmp.cleanup()

    def _post(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", path, body=json.dumps(body).encode(), headers={
            "Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json",
            "X-Pausio-Client": "studio", "Origin": f"http://127.0.0.1:{self.port}"})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, json.loads(raw)

    def _grant(self, director=True):
        body = {"session": "shoot", "assets": [self.asset], "text": True, "prepare": True,
                "variant": "draft-a", "edit": True, **({"director": "full"} if director else {})}
        status, raw = self._post("/api/library/grant-session", body)
        self.assertEqual(status, 200, raw)
        return call_tool("pausio_list_sessions", {}, self.client)["sessions"][0]["scope"]

    def _tool(self, name, **args):
        return call_tool(name, args, self.client)

    def _apply(self, scope, variant, start, end):
        revision = self._tool("pausio_get_montage", scope=scope, variant=variant)["revision"]
        return self._tool("pausio_apply_montage_edits", scope=scope, variant=variant, revision=revision,
                          commands=[{"type": "clip.add", "payload": {"asset_id": self.asset,
                                                                     "start_ms": start, "end_ms": end}}])

    def test_duplicate_edit_copy_and_switch_back(self):
        scope = self._grant()
        self._apply(scope, "draft-a", 0, 2000)
        listed = self._tool("pausio_list_variants", scope=scope)
        self.assertEqual(listed["active_variant"], "draft-a")
        self.assertEqual([(v["variant"], v["editable"], v["clips"]) for v in listed["variants"]],
                         [("draft-a", True, 1)])

        copy = self._tool("pausio_duplicate_variant", scope=scope, source_variant="draft-a",
                          variant="draft-a-clean", history="active")
        self.assertEqual((copy["clips"], copy["approved"], copy["copied"]["history"]), (1, False, "active"))
        self.assertIn("renders", copy["not_copied"])

        # The grant follows the copy; editing it leaves the source intact.
        self._apply(scope, "draft-a-clean", 2000, 3000)
        a = self._tool("pausio_get_montage", scope=scope, variant="draft-a")
        clean = self._tool("pausio_get_montage", scope=scope, variant="draft-a-clean")
        self.assertEqual((len(a["clips"]), len(clean["clips"])), (1, 2))
        rows = {v["variant"]: v for v in self._tool("pausio_list_variants", scope=scope)["variants"]}
        self.assertTrue(rows["draft-a-clean"]["created_by_agent"])
        self.assertFalse(rows["draft-a"]["created_by_agent"])
        self.assertFalse(rows["draft-a"]["active"])  # last get_montage was on the copy
        self.assertTrue(rows["draft-a-clean"]["active"])

        empty = self._tool("pausio_create_variant", scope=scope, variant="from-scratch")
        self.assertEqual((empty["clips"], empty["revision"]), (0, 0))
        self._apply(scope, "from-scratch", 0, 500)
        summary = call_tool("pausio_list_sessions", {}, self.client)["sessions"][0]
        self.assertEqual(summary["variants"], ["draft-a", "draft-a-clean", "from-scratch"])

    @patch("pausio.montage_variants.WRITES_PER_MINUTE", 50)
    def test_negative_cases(self):
        scope = self._grant()
        self._tool("pausio_create_variant", scope=scope, variant="b")
        for bad in ("b", "Bad Name", "../x", "x" * 65):
            with self.assertRaises(MCPToolError, msg=bad):
                self._tool("pausio_create_variant", scope=scope, variant=bad)
        with self.assertRaises(MCPToolError):
            self._tool("pausio_duplicate_variant", scope=scope, source_variant="missing", variant="c")
        with self.assertRaises(MCPToolError):
            self._tool("pausio_duplicate_variant", scope=scope, source_variant="draft-a", variant="c",
                       history="all")
        with self.assertRaises(MCPToolError):
            self._tool("pausio_duplicate_variant", scope=scope, source_variant="draft-a", variant="c",
                       unknown=True)
        with self.assertRaises(MCPToolError):
            self._tool("pausio_list_variants", scope="0" * 32)
        # A montage created by the human in Studio inside the same granted project
        # is also covered by full AI Director (while unapproved).
        self.service.mutate("variant", {"session": "shoot", "variant": "human"})
        rows = {v["variant"]: v for v in self._tool("pausio_list_variants", scope=scope)["variants"]}
        self.assertTrue(rows["human"]["editable"])
        self.assertFalse(rows["human"]["created_by_agent"])
        self._apply(scope, "human", 0, 500)
        # Approving one draft protects it (editable=False) without revoking other drafts.
        self.service.mutate("command", {"session": "shoot", "variant": "human", "revision": 1,
                                        "type": "timeline.approve", "payload": {}})
        rows = {v["variant"]: v for v in self._tool("pausio_list_variants", scope=scope)["variants"]}
        self.assertFalse(rows["human"]["editable"])
        self.assertTrue(rows["draft-a"]["editable"])
        with self.assertRaises(MCPToolError):
            self._apply(scope, "human", 500, 1000)
        # Duplicating an approved draft creates an unapproved editable copy.
        self._tool("pausio_duplicate_variant", scope=scope, source_variant="human", variant="human-copy")
        self._apply(scope, "human-copy", 500, 1000)

    def test_editorial_notebook_and_brand_copy_options(self):
        from pausio import editorial_workflow_store
        scope = self._grant()
        self._tool("pausio_get_editorial_plan", scope=scope, variant="draft-a")  # creates editorial_v1
        with self.service.library() as lib, lib._write():
            editorial_workflow_store.ensure_tables(lib.db)
            lib.db.execute("INSERT INTO editorial_v1 VALUES('shoot','draft-a',1,'{}')")
            lib.db.execute("INSERT INTO editorial_brand_v2 VALUES('shoot','draft-a','ibrida_avorio')")
        both = self._tool("pausio_duplicate_variant", scope=scope, source_variant="draft-a", variant="with-notes")
        self.assertEqual(both["copied"], {"history": "full", "editorial_notebook_entries": 1, "brand": True})
        bare = self._tool("pausio_duplicate_variant", scope=scope, source_variant="draft-a", variant="bare",
                          editorial_notebook=False, brand=False)
        self.assertEqual(bare["copied"], {"history": "full", "editorial_notebook_entries": 0, "brand": False})
        with self.service.library() as lib:
            rows = lib.db.execute("SELECT variant FROM editorial_brand_v2 ORDER BY variant").fetchall()
        self.assertEqual([r[0] for r in rows], ["draft-a", "with-notes"])

    def test_write_rate_limit(self):
        scope = self._grant()
        for i in range(6):
            self._tool("pausio_create_variant", scope=scope, variant=f"v{i}")
        with self.assertRaises(MCPToolError):
            self._tool("pausio_create_variant", scope=scope, variant="v6")

    def test_restricted_grant_can_list_but_not_create(self):
        scope = self._grant(director=False)
        self.assertEqual(len(self._tool("pausio_list_variants", scope=scope)["variants"]), 1)
        for name, args in (("pausio_create_variant", {"variant": "x"}),
                           ("pausio_duplicate_variant", {"source_variant": "draft-a", "variant": "x"})):
            with self.assertRaises(MCPToolError):
                self._tool(name, scope=scope, **args)

    def test_new_grant_covers_existing_project_drafts_and_resets_agent_flags(self):
        scope = self._grant()
        self._tool("pausio_create_variant", scope=scope, variant="old-copy")
        scope = self._grant()
        rows = {v["variant"]: v for v in self._tool("pausio_list_variants", scope=scope)["variants"]}
        self.assertTrue(rows["old-copy"]["editable"])
        self.assertFalse(rows["old-copy"]["created_by_agent"])
        self._apply(scope, "old-copy", 0, 500)

    def test_studio_duplicate_matches_service(self):
        scope = self._grant()
        self._apply(scope, "draft-a", 0, 1500)
        status, state = self._post("/api/library/duplicate-variant", {
            "session": "shoot", "source": "draft-a", "variant": "studio-copy", "history": "full",
            "editorial_notebook": True, "brand": True})
        self.assertEqual(status, 200, state)
        self.assertIn("studio-copy", state["variants"])
        status, err = self._post("/api/library/duplicate-variant", {
            "session": "shoot", "source": "draft-a", "variant": "studio-copy", "history": "full",
            "editorial_notebook": True, "brand": True})
        self.assertNotEqual(status, 200)
        status, _ = self._post("/api/library/duplicate-variant", {"session": "shoot", "source": "draft-a",
                                                                   "variant": "x"})
        self.assertNotEqual(status, 200)
        rows = {v["variant"]: v for v in self._tool("pausio_list_variants", scope=scope)["variants"]}
        self.assertEqual(rows["studio-copy"]["clips"], rows["draft-a"]["clips"])
        self.assertTrue(rows["studio-copy"]["editable"])
        self.assertFalse(rows["studio-copy"]["created_by_agent"])


if __name__ == "__main__":
    unittest.main()
