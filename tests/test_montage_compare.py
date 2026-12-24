"""D4 draft comparison: pure history references and real Studio/MCP parity."""
from __future__ import annotations

import http.client
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode, quote

from pausio import montage_compare as mc
from pausio.media_library import LibraryError
from pausio.project_commands import ProjectTape, MULTI_SOURCE_MEDIA, multi_output_clips

SECRET = "Parola segreta privata"
A = {"sha256": "a"*64, "filename": "a.mp4", "duration_ms": 10000, "has_audio": True}
B = {**A, "sha256": "b"*64, "filename": "b.mp4"}


def clip(source, ident, start, end):
    return {"clip_id": ident*32, "source": source, "start_ms": start, "end_ms": end}


def tape(*clips):
    p = ProjectTape(MULTI_SOURCE_MEDIA)
    for row in clips:
        p = p.append("clip.add", row)
    return p


class HistoryReferences(unittest.TestCase):
    def test_chain_is_prefix_stable_and_tail_sensitive(self):
        p = tape(clip(A, "1", 0, 1000), clip(B, "2", 0, 500))
        digests = mc.chain(p)
        self.assertEqual(len(digests), 3)
        self.assertEqual(mc.chain(p.undo()), digests)  # undo keeps every reference valid
        forked = p.undo().append("clip.add", clip(A, "3", 0, 200))
        self.assertEqual(mc.chain(forked)[:2], digests[:2])
        self.assertNotEqual(mc.chain(forked)[2], digests[2])  # truncated tail is stale

    def test_resolve_rejects_stale_missing_and_malformed_references(self):
        p = tape(clip(A, "1", 0, 1000), clip(B, "2", 0, 500))
        digests = mc.chain(p)
        index, side = mc.resolve(p, digests, {"history_index": 1, "digest": digests[1]}, 0, "x")
        self.assertEqual((index, side.history_cursor, len(side.view.clips)), (1, 1, 1))
        self.assertIs(mc.resolve(p, digests, None, p.history_cursor, "x")[1], p)
        for bad in ({"history_index": 1, "digest": digests[2]}, {"history_index": 9, "digest": digests[1]},
                    {"history_index": "1", "digest": digests[1]}, {"history_index": 1}, [1, digests[1]]):
            with self.assertRaises(LibraryError):
                mc.resolve(p, digests, bad, 0, "x")
        with self.assertRaises(LibraryError):
            mc.resolve(ProjectTape(MULTI_SOURCE_MEDIA), mc.chain(ProjectTape(MULTI_SOURCE_MEDIA)), None, -1, "x")

    def test_history_points_are_bounded_and_label_redo_tail(self):
        p = tape(*[clip(A, format(i, "x"), 0, 100 + i) for i in range(1, 15)])
        for _ in range(3):
            p = p.undo()
        points = mc.history_points(p)
        self.assertEqual((points["cursor"], points["length"]), (11, 14))
        self.assertEqual([r["position"] for r in points["points"][-4:]], ["active", "redo_tail", "redo_tail", "redo_tail"])
        self.assertEqual(points["points"][0]["command_type"], None)
        long = tape(clip(A, "1", 0, 1000))
        for i in range(mc.HISTORY_POINTS + 5):
            long = long.append("clip.trim", {"clip_id": "1"*32, "start_ms": 0, "end_ms": 200 + i})
        listed = mc.history_points(long)
        self.assertEqual(len(listed["points"]), mc.HISTORY_POINTS)
        self.assertEqual(listed["omitted_older"], len(long.commands) + 1 - mc.HISTORY_POINTS)

    def test_clip_delta_and_matched_frames(self):
        from pausio.project_commands import multi_output_clips
        before = multi_output_clips(tape(clip(A, "1", 0, 1000), clip(B, "2", 0, 500)))
        after = multi_output_clips(tape(clip(B, "2", 0, 500), clip(A, "1", 200, 1000), clip(A, "3", 5000, 6000)))
        delta = mc._clip_delta(before, after)
        self.assertEqual(delta["added"]["clip_ids"], ["3"*32])
        self.assertEqual(delta["changed"]["clip_ids"], ["1"*32])
        self.assertEqual(delta["moved"]["clip_ids"], ["2"*32])
        self.assertEqual(delta["removed"]["count"], 0)
        frames = mc._matched_frames(before, after, fetchable={"baseline": False, "candidate": True})
        self.assertFalse(frames["pixels_included"])
        self.assertEqual(frames["shared_source_ms"], 500 + 800)
        rows = {(m["asset_id"], m["source_ms"]): m for m in frames["matches"]}
        self.assertEqual(rows[("b"*64, 250)]["baseline_output_ms"], 1250)
        self.assertEqual(rows[("b"*64, 250)]["candidate_output_ms"], 250)
        self.assertEqual(rows[("a"*64, 600)]["baseline_output_ms"], 600)
        self.assertEqual(rows[("a"*64, 600)]["candidate_output_ms"], 900)
        self.assertEqual(mc._matched_frames([], after, fetchable={})["status"], "unknown")

    def test_render_probe_finds_only_exact_tip_time_documents(self):
        import hashlib
        p = tape(clip(A, "1", 0, 1000), clip(B, "2", 0, 500))
        tip = ProjectTape(p.media, p.commands[:1], history_cursor=1, revision=1)  # as saved after first add
        digest = hashlib.sha256(json.dumps(tip.as_dict(), sort_keys=True).encode()).hexdigest()
        self.assertEqual(mc._probe(p, 1, {"preview": {digest}, "review": set()}), [(1, "preview")])
        self.assertEqual(mc._probe(p, 2, {"preview": {digest}, "review": set()}), [])
        self.assertEqual(mc._probe(p, 1, {"preview": set(), "review": set()}), [])


def cue(ident, start, end, text=SECRET, words=None):
    row = {"id": ident*32, "start_ms": start, "end_ms": end, "text": text}
    if words:
        row["words"] = words
    return row


class DefectRegressions(unittest.TestCase):
    """Cases reproduced over MCP on cb254bc (synthetic session, no real footage)."""

    def test_word_coverage_is_checked_at_the_cut_not_per_source(self):
        from pausio.montage_batch import word_intersections
        words = [{"text": "Prima", "start_ms": 100, "end_ms": 600}, {"text": "Seconda", "start_ms": 800, "end_ms": 1700}]
        p = tape(clip(A, "1", 0, 1900))
        p = p.append("caption.sources.set", {"style": "social", "sources": [{"sha256": A["sha256"], "cues": [
            {"id": "c"*32, "start_ms": 100, "end_ms": 600, "text": "Prima", "words": words[:1]},
            {"id": "d"*32, "start_ms": 800, "end_ms": 1700, "text": "Seconda", "words": words[1:]}]}]})
        trimmed = lambda base: base.append("clip.trim", {"clip_id": "1"*32, "start_ms": 0, "end_ms": 1200})
        aligned = word_intersections(p, trimmed(p), text=True)
        self.assertEqual((aligned["status"], [h["word"] for h in aligned["intersections"]]), ("checked", ["Seconda"]))
        corrected = p.append("caption.correct", {"caption_id": "d"*32, "text": "Seconda corretta"})
        result = word_intersections(corrected, trimmed(corrected), text=True)
        self.assertEqual({k: result[k] for k in ("status", "new_boundaries", "boundaries_without_word_timing", "intersections")},
                         {"status": "partial", "new_boundaries": 1, "boundaries_without_word_timing": 1, "intersections": []})
        # A cut inside a cue that still has word timing stays fully checked.
        inside_first = corrected.append("clip.trim", {"clip_id": "1"*32, "start_ms": 0, "end_ms": 400})
        first = word_intersections(corrected, inside_first, text=True)
        self.assertEqual((first["status"], [h["word"] for h in first["intersections"]]), ("checked", ["Prima"]))
        # A cut in the silence between cues is checked (no speech there).
        gap = corrected.append("clip.trim", {"clip_id": "1"*32, "start_ms": 0, "end_ms": 700})
        self.assertEqual(word_intersections(corrected, gap, text=True)["status"], "checked")

    def test_duplicate_joins_are_counted_with_multiplicity(self):
        def rows(*sources):
            return tape(*[clip(src, str(i + 1), 0, 1000) for i, src in enumerate(sources)])
        base, cand = rows(A, B, A), rows(A, B, A, B)
        b, c = multi_output_clips(base), multi_output_clips(cand)
        self.assertEqual(mc._join_delta(mc._joins(b), mc._joins(c)), ([3000], []))
        self.assertEqual(mc._join_delta(mc._joins(c), mc._joins(b)), ([], [3000]))
        # Extra duplicates are reported at their own times; unchanged ones pair by time.
        longer = rows(A, B, A, B, A)
        self.assertEqual(mc._join_delta(mc._joins(b), mc._joins(multi_output_clips(longer))), ([3000, 4000], []))
        self.assertEqual(mc._join_delta(mc._joins(b), mc._joins(b)), ([], []))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class CompareStudioMCP(unittest.TestCase):
    def setUp(self):
        try:
            from test_multisource_studio import fixtures
        except ModuleNotFoundError:  # run as tests.test_montage_compare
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

    def post(self, action, body, expected=200):
        status, raw = self.req("POST", "/api/library/"+action, body)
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

    def command(self, p, kind, payload, variant="angle-a"):
        return self.post("command", {"session": "shoot", "variant": variant, "revision": p["revision"],
                                     "type": kind, "payload": payload})["project"]

    def wait_job(self):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            state = self.state()
            if state["job"]["status"] != "running":
                self.assertEqual(state["job"]["status"], "done", state["job"])
                return state
            time.sleep(.15)
        self.fail("job did not finish")

    def frozen(self):
        s = self.state()
        return json.dumps([s["project"], s["agent_proposal"]], sort_keys=True)

    def test_compare_history_drafts_studio_mcp_parity_and_scope(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        self.post("variant", {"session": "shoot", "variant": "angle-b"})
        a, b = self.upload(self.a), self.upload(self.b)
        p = self.state()["project"]
        p = self.command(p, "clip.add", {"asset_id": a, "clip_id": "1"*32, "start_ms": 0, "end_ms": 1500})
        p = self.command(p, "clip.add", {"asset_id": b, "clip_id": "2"*32, "start_ms": 0, "end_ms": 400})
        words = [{"text": "Prima", "start_ms": 200, "end_ms": 600}, {"text": "Dopo", "start_ms": 700, "end_ms": 1100}]
        p = self.command(p, "caption.sources.set", {"style": "social", "sources": [
            {"sha256": a, "cues": [cue("c", 200, 1100, "Prima Dopo", words)]}]})
        self.command({"revision": 0}, "clip.add", {"asset_id": b, "start_ms": 0, "end_ms": 900}, variant="angle-b")
        client = StudioClient(self.server.server_port)
        origin = {"Origin": "http://"+self.host}

        def grant(**kw):
            body = {**dict(session="shoot", assets=[a, b], text=False, prepare=True, variant="angle-a", edit=True), **kw}
            self.assertEqual(self.req("POST", "/api/library/grant-session", body, origin)[0], 200)
            return call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        scope = grant()

        def compare(revision, **kw):
            return call_tool("pausio_compare_montage_drafts", {"scope": scope, "variant": "angle-a",
                                                               "revision": revision, **kw}, client)
        history = call_tool("pausio_get_montage", {"scope": scope, "variant": "angle-a"}, client)["draft_history"]
        self.assertEqual((history["cursor"], history["length"]), (3, 3))
        ref = {r["history_index"]: {"history_index": r["history_index"], "digest": r["digest"]} for r in history["points"]}
        before = self.frozen()
        # Identical drafts: zero deltas.
        same = compare(p["revision"], baseline=ref[3], candidate=ref[3])
        self.assertTrue(same["identical"])
        self.assertEqual(same["deltas"]["duration_ms"], 0)
        self.assertEqual({k: v["count"] for k, v in same["deltas"]["clips"].items()},
                         {"added": 0, "removed": 0, "changed": 0, "moved": 0})
        self.assertIsNone(same["deltas"]["changed_ranges"]["timeline"])
        self.assertEqual(same["deltas"]["issues"], {})
        self.assertEqual((same["deltas"]["joins"]["added"], same["deltas"]["joins"]["removed"]), (0, 0))
        self.assertEqual(same["deltas"]["captions"]["cues_added"]["count"], 0)
        # Default: position before the active one vs the active position.
        default = compare(p["revision"])
        self.assertEqual((default["baseline"]["history_index"], default["candidate"]["history_index"]), (2, 3))
        self.assertEqual(default["candidate"]["revision"], p["revision"])
        self.assertIsNone(default["baseline"]["revision"])
        self.assertEqual(default["deltas"]["duration_ms"], 0)
        self.assertEqual(default["deltas"]["captions"]["cue_count"], 1)
        self.assertIn("source_captions", default["deltas"]["changed_ranges"]["settings"])
        # Edit (history position 1 vs active): duration delta and added clip.
        first = compare(p["revision"], baseline=ref[1], candidate=None)
        self.assertEqual(first["baseline"]["duration_ms"], 1500)
        self.assertEqual(first["candidate"]["duration_ms"], 1900)
        self.assertEqual(first["deltas"]["duration_ms"], 400)
        self.assertEqual(first["deltas"]["clips"]["added"]["clip_ids"], ["2"*32])
        self.assertEqual((first["deltas"]["joins"]["count"], first["deltas"]["joins"]["added_output_ms"]), (1, [1500]))
        self.assertEqual(first["deltas"]["joins"]["new_boundaries_inside_words"],
                         {"status": "unknown", "reason": "text_consent_required"})
        self.assertEqual(first["baseline"]["loudness"]["status"], "unknown")
        self.assertEqual(first["deltas"]["loudness"]["status"], "unknown")
        self.assertEqual(first["matched_frames"]["matches"][0]["asset_id"], a)
        self.assertEqual(first["matched_frames"]["matches"][0]["candidate_output_ms"],
                         first["matched_frames"]["matches"][0]["baseline_output_ms"])
        self.assertNotIn(SECRET, json.dumps(first)); self.assertNotIn("Prima", json.dumps(first))
        # Stale/nonexistent references, wrong variant and unknown keys fail closed.
        for bad in ({"baseline": {"history_index": 9, "digest": ref[1]["digest"]}},
                    {"baseline": {"history_index": 2, "digest": ref[1]["digest"]}},
                    {"baseline": ref[1], "extra": 1}):
            with self.assertRaises(MCPToolError):
                compare(p["revision"], **bad)
        with self.assertRaises(MCPToolError):
            compare(p["revision"] - 1, baseline=ref[1])
        with self.assertRaises(MCPToolError):
            call_tool("pausio_compare_montage_drafts", {"scope": scope, "variant": "angle-b", "revision": 1}, client)
        self.assertEqual(self.frozen(), before)
        # Undo keeps both references valid and nothing in history changes on compare.
        p = self.command(p, "history.undo", {})
        state_before = self.state()["project"]
        self.assertTrue(state_before["can_redo"])
        tail = compare(p["revision"], baseline=ref[2], candidate=ref[3])
        self.assertEqual(tail["candidate"]["position"], "redo_tail")
        self.assertEqual(tail["baseline"]["position"], "active")
        after_compare = self.state()["project"]
        self.assertEqual(after_compare, state_before)
        # A new edit after undo truncates the tail: the old tail reference is stale.
        p = self.command(p, "clip.audio.gain", {"clip_id": "1"*32, "gain_db": -2})
        with self.assertRaises(MCPToolError):
            compare(p["revision"], baseline=ref[1], candidate=ref[3])
        # Pending proposal and undo/redo availability are unchanged by compare.
        staged = call_tool("pausio_stage_montage_edits", {"scope": scope, "variant": "angle-a", "revision": p["revision"],
                                                           "commands": [{"type": "clip.remove", "payload": {"clip_id": "2"*32}}]}, client)
        before = self.frozen()
        compare(p["revision"], baseline=ref[1])
        self.assertEqual(self.frozen(), before)
        self.assertEqual(self.req("POST", "/api/library/discard-agent-proposal",
                                  dict(session="shoot", variant="angle-a", proposal_id=staged["proposal_id"]), origin)[0], 200)
        # Studio parity (text grant on both sides): identical JSON, still no text.
        scope = grant(text=True)
        remote = compare(p["revision"], baseline=ref[1])
        local = self.post("montage-compare", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                              "baseline": ref[1], "candidate": None})
        self.assertEqual(remote, local)
        # Take b has no caption word timing, so the check is explicitly partial.
        self.assertEqual(remote["deltas"]["joins"]["new_boundaries_inside_words"]["status"], "partial")
        self.assertEqual(remote["candidate"]["joins"]["word_check"], "partial")
        self.assertEqual(remote["candidate"]["joins"]["inside_words"], 0)
        # SP-01 counts: every cut edge gets one status; numbers only, same per-side contract.
        joins = remote["candidate"]["joins"]
        self.assertEqual(set(joins["speech_edges"]), {"ok", "clipped", "tight", "unknown"})
        self.assertGreater(sum(joins["speech_edges"].values()), 0)
        self.assertIn(joins["speech_check"], ("checked", "partial"))
        self.assertEqual((joins["duplicate_source_spans"], joins["repeated_joins"]), (0, 0))
        self.assertEqual(first["candidate"]["joins"]["speech_check"], "unknown")  # no text grant
        self.assertNotIn(SECRET, json.dumps(remote)); self.assertNotIn("Prima", json.dumps(remote))
        self.assertNotIn("Dopo", json.dumps(remote))
        self.post("montage-compare", {"session": "shoot", "variant": "angle-a", "revision": p["revision"] - 1}, 409)
        self.post("montage-compare", {"session": "shoot", "variant": "angle-a", "revision": p["revision"], "x": 1}, 400)
        # Rate limit: 12/min per grant.
        self.server.library_studio.access.montage.comparisons.extend([time.monotonic()] * mc.COMPARE_PER_MINUTE)
        with self.assertRaises(MCPToolError) as ctx:
            compare(p["revision"], baseline=ref[1])
        self.assertIn("Limite", str(ctx.exception))

    def test_compare_rejects_drafts_outside_grant_and_reports_loudness_only_for_exact_digest(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        a, b = self.upload(self.a), self.upload(self.b)
        p = self.state()["project"]
        p = self.command(p, "clip.add", {"asset_id": b, "clip_id": "2"*32, "start_ms": 0, "end_ms": 400})
        p = self.command(p, "clip.remove", {"clip_id": "2"*32})
        p = self.command(p, "clip.add", {"asset_id": a, "clip_id": "1"*32, "start_ms": 0, "end_ms": 1500})
        client = StudioClient(self.server.server_port)
        origin = {"Origin": "http://"+self.host}
        body = dict(session="shoot", assets=[a], text=False, prepare=True, variant="angle-a", edit=True)
        self.assertEqual(self.req("POST", "/api/library/grant-session", body, origin)[0], 200)
        scope = call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        args = {"scope": scope, "variant": "angle-a"}
        history = call_tool("pausio_get_montage", args, client)["draft_history"]
        ref = {r["history_index"]: {"history_index": r["history_index"], "digest": r["digest"]} for r in history["points"]}
        # Position 1 uses take b, which this grant does not include.
        with self.assertRaises(MCPToolError) as ctx:
            call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"], "baseline": ref[1]}, client)
        self.assertIn("autorizzazione", str(ctx.exception))
        # Render the active draft (position 3) as a review copy. Studio keeps only the
        # latest render per kind, so the later preview of position 4 cannot evict it.
        call_tool("pausio_prepare_montage_preview", {**args, "revision": p["revision"], "kind": "review"}, client)
        self.assertTrue(self.wait_job()["project"]["review_ready"])
        rendered = call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"], "baseline": ref[2]}, client)
        cand = rendered["candidate"]["loudness"]
        self.assertEqual(cand["status"], "measured")
        self.assertIsNotNone(cand["integrated_lufs"])
        self.assertEqual(rendered["candidate"]["render"]["status"], "current")
        self.assertEqual(rendered["baseline"]["loudness"]["status"], "unknown")  # empty draft, never rendered
        self.assertEqual(cand["measured_on"], "review")
        self.assertFalse(rendered["matched_frames"]["fetch"]["edited_output"]["candidate"])  # no preview yet
        p = self.command(p, "clip.audio.gain", {"clip_id": "1"*32, "gain_db": -6})
        call_tool("pausio_prepare_montage_preview", {**args, "revision": p["revision"], "kind": "preview"}, client)
        self.assertTrue(self.wait_job()["project"]["preview_ready"])
        before = self.frozen()
        both = call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"], "baseline": ref[3]}, client)
        self.assertEqual(self.frozen(), before)
        base, cand = both["baseline"], both["candidate"]
        # The past draft's tip-time render digest is found exactly; no new render was made.
        self.assertEqual(base["render"]["status"], "matched_digest")
        self.assertEqual((base["render"]["matched_revision"], base["render"]["kind"]), (3, "review"))
        cand_prev = rendered["candidate"]["loudness"]["integrated_lufs"]
        self.assertEqual(base["loudness"]["integrated_lufs"], cand_prev)
        self.assertEqual(cand["render"]["status"], "current")
        self.assertEqual(both["deltas"]["loudness"]["status"], "measured")
        self.assertAlmostEqual(both["deltas"]["loudness"]["integrated_lu"],
                               round(cand["loudness"]["integrated_lufs"] - cand_prev, 2))
        self.assertLess(both["deltas"]["loudness"]["integrated_lu"], -3)
        self.assertEqual(both["deltas"]["clips"]["changed"]["clip_ids"], ["1"*32])
        self.assertEqual(both["deltas"]["duration_ms"], 0)
        self.assertFalse(both["matched_frames"]["fetch"]["edited_output"]["baseline"])
        self.assertTrue(both["matched_frames"]["fetch"]["edited_output"]["candidate"])
        # Undo: the previously active render no longer matches the full current document
        # (revision advanced), but the exact tip-time digest for position 4 is still found.
        p = self.command(p, "history.undo", {})
        undone = call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"], "baseline": ref[3],
                                                             "candidate": {"history_index": 4, "digest": both["candidate"]["digest"]}}, client)
        self.assertEqual(undone["candidate"]["render"]["status"], "matched_digest")
        self.assertEqual(undone["baseline"]["render"]["status"], "matched_digest")


    def test_measured_loudness_survives_render_replacement(self):
        from pausio.local_mcp import StudioClient, call_tool
        from pausio import studio_library
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        a = self.upload(self.a)
        p = self.state()["project"]
        p = self.command(p, "clip.add", {"asset_id": a, "clip_id": "1"*32, "start_ms": 0, "end_ms": 1500})
        client = StudioClient(self.server.server_port)
        body = dict(session="shoot", assets=[a], text=False, prepare=True, variant="angle-a", edit=True)
        self.assertEqual(self.req("POST", "/api/library/grant-session", body, {"Origin": "http://"+self.host})[0], 200)
        scope = call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        args = {"scope": scope, "variant": "angle-a"}
        # Preview the first draft, then edit and preview again: Studio deletes the
        # first preview video and its sidecar, as the ChatGPT trial on Rattle hit.
        call_tool("pausio_prepare_montage_preview", {**args, "revision": p["revision"], "kind": "preview"}, client)
        self.wait_job()
        first = call_tool("pausio_get_montage_readiness", {**args, "revision": p["revision"]}, client)["measurements"]
        self.assertIsNotNone(first["integrated_lufs"])
        ref = {r["history_index"]: {"history_index": r["history_index"], "digest": r["digest"]}
               for r in call_tool("pausio_get_montage", args, client)["draft_history"]["points"]}
        p = self.command(p, "clip.audio.gain", {"clip_id": "1"*32, "gain_db": -6})
        call_tool("pausio_prepare_montage_preview", {**args, "revision": p["revision"], "kind": "preview"}, client)
        self.wait_job()
        folder = next((self.root / "library" / "assemblies").glob("*/*"))
        self.assertEqual(len(list(folder.glob("preview-*.mp4"))), 1)  # old video really gone
        self.assertEqual(len(list((folder / "measurements").glob("preview-*.json"))), 2)
        before = self.frozen()
        both = call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"], "baseline": ref[1]}, client)
        self.assertEqual(self.frozen(), before)
        base, cand = both["baseline"], both["candidate"]
        self.assertEqual(base["render"]["status"], "measured_report")
        self.assertEqual(base["render"]["kind"], "preview")
        self.assertEqual(base["loudness"]["status"], "measured")
        self.assertEqual(base["loudness"]["integrated_lufs"], first["integrated_lufs"])
        self.assertEqual(base["loudness"]["true_peak_dbtp"], first["true_peak_dbtp"])
        self.assertEqual(cand["render"]["status"], "current")
        self.assertEqual(both["deltas"]["loudness"]["status"], "measured")
        self.assertLess(both["deltas"]["loudness"]["integrated_lu"], -3)
        self.assertFalse(both["matched_frames"]["fetch"]["edited_output"]["baseline"])  # no pixels for a gone video
        # A record that does not belong to that draft's audio settings is ignored.
        record = next(r for r in (folder / "measurements").glob("preview-*.json")
                      if json.loads(r.read_text())["report"]["output"]["integrated_lufs"] == first["integrated_lufs"])
        entry = json.loads(record.read_text()); entry["report"]["settings"] = {"enabled": "tampered"}
        record.write_text(json.dumps(entry))
        again = call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"], "baseline": ref[1]}, client)
        self.assertEqual(again["baseline"]["loudness"]["status"], "unknown")
        self.assertEqual(again["baseline"]["render"]["status"], "unknown")
        # The ledger is bounded per kind; the newest records are kept.
        for i in range(studio_library.MEASURE_KEEP + 3):
            (folder / "measurements" / f"preview-{i:064x}.json").write_text("{}")
        self.server.library_studio._record_measure(next(folder.glob("preview-*.mp4")), "preview",
                                                   json.loads(next(folder.glob("preview-*-audio-*.json")).read_text()))
        self.assertEqual(len(list((folder / "measurements").glob("preview-*.json"))), studio_library.MEASURE_KEEP)

if __name__ == "__main__":
    unittest.main()
