"""SP-06 private experiment log: storage bounds/atomicity and real Studio/MCP behavior."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest import mock

from pausio import montage_experiments as mx
from pausio.media_library import LibraryError

try:
    import test_montage_compare as _compare
except ModuleNotFoundError:  # run as tests.test_montage_experiments
    from tests import test_montage_compare as _compare

NOTE = "Nota privata del creatore"


def entry(i, verdict="kept"):
    ref = {"history_index": i, "digest": format(i, "064x")}
    return {"id": format(i, "032x"), "recorded_at": i, "actor": "studio", "revision": i, "baseline": ref,
            "candidate": ref, "active_after": ref, "variable": "cut_timing", "verdict": verdict,
            "note": NOTE if i % 2 else None, "measures": {"duration_ms": -i}, "evidence_unavailable": []}


class Storage(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_bounded_newest_first_private_and_atomic(self):
        for i in range(mx.KEEP + 7):
            mx.append(self.folder, entry(i))
        rows = mx.read(self.folder)
        self.assertEqual(len(rows), mx.KEEP)
        self.assertEqual([r["recorded_at"] for r in rows][:2], [7, 8])  # oldest dropped
        self.assertEqual(oct((self.folder / "experiments.json").stat().st_mode & 0o777), "0o600")
        self.assertEqual([p.name for p in self.folder.iterdir()], ["experiments.json"])  # no staged leftovers
        # A crash while writing the new log leaves the previous one intact.
        before = (self.folder / "experiments.json").read_bytes()
        with mock.patch("pausio.montage_experiments.os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                mx.append(self.folder, entry(999))
        self.assertEqual((self.folder / "experiments.json").read_bytes(), before)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["experiments.json"])

    def test_malformed_and_oversized_logs_read_empty_and_bad_rows_are_skipped(self):
        path = self.folder / "experiments.json"
        for raw in ("{", "[]", json.dumps({"schema_version": 2, "entries": []})):
            path.write_text(raw)
            self.assertEqual(mx.read(self.folder), [])
        good, bad = entry(1), {**entry(2), "verdict": "approved"}
        path.write_text(json.dumps({"schema_version": 1, "entries": [good, bad, "x", {**entry(3), "baseline": {}}]}))
        self.assertEqual(mx.read(self.folder), [good])
        path.write_bytes(b" " * (mx.MAX_FILE_BYTES + 1))
        self.assertEqual(mx.read(self.folder), [])

    def test_public_projection_and_summary_never_include_notes(self):
        rows = [entry(i, ("kept", "reverted", "undecided")[i % 3]) for i in range(15)]
        summary = mx.summary(rows)
        self.assertEqual(summary["count"], 15)
        self.assertEqual(summary["by_verdict"], {"kept": 5, "reverted": 5, "undecided": 5})
        self.assertEqual([r["recorded_at"] for r in summary["recent"]], list(range(14, 4, -1)))
        self.assertNotIn(NOTE, json.dumps(summary))
        self.assertTrue(summary["recent"][0]["has_note"] is False and summary["recent"][1]["has_note"] is True)

    def test_note_validation(self):
        self.assertIsNone(mx._note(None))
        self.assertIsNone(mx._note("   "))
        self.assertEqual(mx._note(" ok "), "ok")
        for bad in ("x" * (mx.NOTE_MAX + 1), "a\nb", "\x00", 3):
            with self.assertRaises(LibraryError):
                mx._note(bad)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ExperimentStudioMCP(unittest.TestCase):
    setUp = _compare.CompareStudioMCP.setUp
    tearDown = _compare.CompareStudioMCP.tearDown
    req = _compare.CompareStudioMCP.req
    post = _compare.CompareStudioMCP.post
    state = _compare.CompareStudioMCP.state
    upload = _compare.CompareStudioMCP.upload
    command = _compare.CompareStudioMCP.command
    frozen = _compare.CompareStudioMCP.frozen

    def build(self):
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        self.post("variant", {"session": "shoot", "variant": "angle-b"})
        a, b = self.upload(self.a), self.upload(self.b)
        p = self.state()["project"]
        # A, B, A then A, B, A, B: the candidate repeats the A→B join.
        for i, (asset, start, end) in enumerate([(a, 0, 1000), (b, 0, 400), (a, 0, 1000), (b, 0, 400)]):
            p = self.command(p, "clip.add", {"asset_id": asset, "clip_id": str(i + 1) * 32, "start_ms": start, "end_ms": end})
        return a, b, p

    def grant(self, a, b, **kw):
        from pausio.local_mcp import StudioClient, call_tool
        client = StudioClient(self.server.server_port)
        body = {**dict(session="shoot", assets=[a, b], text=True, prepare=True, variant="angle-a", edit=True), **kw}
        self.assertEqual(self.req("POST", "/api/library/grant-session", body, {"Origin": "http://" + self.host})[0], 200)
        return client, call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]

    def test_record_is_measured_by_compare_private_and_never_touches_the_tape(self):
        from pausio.local_mcp import MCPToolError, call_tool
        a, b, p = self.build()
        client, scope = self.grant(a, b)
        args = {"scope": scope, "variant": "angle-a"}
        history = call_tool("pausio_get_montage", args, client)["draft_history"]
        ref = {r["history_index"]: {"history_index": r["history_index"], "digest": r["digest"]} for r in history["points"]}
        compared = call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"]}, client)
        self.assertEqual(compared["experiment_log"]["count"], 0)
        # Duplicate join: the repeated A→B edge is reported at its own output time.
        self.assertEqual((compared["deltas"]["joins"]["added"], compared["deltas"]["joins"]["added_output_ms"]), (1, [2400]))
        before = self.frozen()
        recorded = call_tool("pausio_record_montage_experiment", {**args, "revision": p["revision"], "variable": "clip_order",
                                                                 "verdict": "undecided", "note": NOTE}, client)
        self.assertEqual(self.frozen(), before)  # timeline, revision, history and proposal untouched
        self.assertFalse(recorded["timeline_changed"])
        got = recorded["entry"]
        self.assertNotIn(NOTE, json.dumps(recorded))
        self.assertTrue(got["has_note"])
        self.assertEqual((got["baseline"], got["candidate"], got["active_after"]), (ref[3], ref[4], ref[4]))
        self.assertEqual((got["actor"], got["variable"], got["verdict"], got["revision"]), ("mcp", "clip_order", "undecided", p["revision"]))
        m = got["measures"]
        self.assertEqual(m["duration_ms"], compared["deltas"]["duration_ms"])
        self.assertEqual(m["clips"], {k: v["count"] for k, v in compared["deltas"]["clips"].items()})
        words = compared["deltas"]["joins"]["new_boundaries_inside_words"]
        self.assertEqual((m["joins"]["added"], m["joins"]["word_check"]), (1, words["status"]))
        self.assertEqual(m["loudness"], compared["deltas"]["loudness"])
        self.assertEqual(got["evidence_unavailable"], ["baseline_loudness_unknown", "candidate_loudness_unknown",
                                                       *(["word_coverage_partial"] if words["status"] == "partial" else []),
                                                       "baseline_pixels_unavailable", "candidate_pixels_unavailable"])
        # The note lives only in the private local file; Studio lists it.
        folder = next((self.root / "library" / "assemblies").glob("*/angle-a"))
        self.assertIn(NOTE, (folder / "experiments.json").read_text())
        self.assertEqual(oct((folder / "experiments.json").stat().st_mode & 0o777), "0o600")
        local = self.post("montage-experiments", {"session": "shoot", "variant": "angle-a"})
        self.assertEqual(local["entries"][0]["note"], NOTE)
        self.assertEqual(local["history"], history)
        # Studio record: identical measures for the same pair; compare JSON (incl. log) identical.
        studio = self.post("montage-experiment", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                                  "baseline": ref[3], "candidate": ref[4], "variable": "clip_order", "verdict": "kept"})
        strip = lambda e: {k: v for k, v in e.items() if k not in ("id", "recorded_at", "actor", "verdict", "has_note")}
        self.assertEqual(strip(studio["entry"]), strip(got))
        self.assertEqual(studio["log"]["count"], 2)
        remote = call_tool("pausio_compare_montage_drafts", {**args, "revision": p["revision"]}, client)
        mine = self.post("montage-compare", {"session": "shoot", "variant": "angle-a", "revision": p["revision"]})
        self.assertEqual(remote, mine)
        self.assertEqual(remote["experiment_log"]["by_verdict"], {"kept": 1, "reverted": 0, "undecided": 1})
        self.assertNotIn(NOTE, json.dumps(remote))
        self.assertEqual(self.frozen(), before)
        # Bad arguments fail closed and write nothing.
        for bad in ({"variable": "everything"}, {"verdict": "approved"}, {"note": "a\nb"},
                    {"baseline": {"history_index": 9, "digest": ref[1]["digest"]}}):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_record_montage_experiment", {**args, "revision": p["revision"], "variable": "other",
                                                               "verdict": "kept", **bad}, client)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_record_montage_experiment", {**args, "revision": p["revision"] - 1, "variable": "other", "verdict": "kept"}, client)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_record_montage_experiment", {"scope": scope, "variant": "angle-b", "revision": 1,
                                                           "variable": "other", "verdict": "kept"}, client)
        self.post("montage-experiment", {"session": "shoot", "variant": "angle-a", "revision": p["revision"] - 1,
                                         "variable": "other", "verdict": "kept"}, 409)
        self.post("montage-experiment", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                         "variable": "other", "verdict": "kept", "extra": 1}, 400)
        self.assertEqual(self.post("montage-experiments", {"session": "shoot", "variant": "angle-a"})["count"], 2)
        # Own rate limit (12/min per grant), separate from compare.
        self.server.library_studio.access.montage.experiment_writes.extend([time.monotonic()] * mx.RECORD_PER_MINUTE)
        with self.assertRaises(MCPToolError) as ctx:
            call_tool("pausio_record_montage_experiment", {**args, "revision": p["revision"], "variable": "other", "verdict": "kept"}, client)
        self.assertIn("Limite", str(ctx.exception))
        # Revoked grant: no write (no new consent path either).
        self.server.library_studio.access.montage.experiment_writes.clear()
        self.assertEqual(self.req("POST", "/api/library/revoke-session", {}, {"Origin": "http://" + self.host})[0], 200)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_record_montage_experiment", {**args, "revision": p["revision"], "variable": "other", "verdict": "kept"}, client)
        self.assertEqual(self.post("montage-experiments", {"session": "shoot", "variant": "angle-a"})["count"], 2)

    def test_go_back_is_one_reversible_history_batch_and_truncation_makes_refs_stale(self):
        from pausio.local_mcp import MCPToolError, call_tool
        a, b, p = self.build()
        client, scope = self.grant(a, b)
        args = {"scope": scope, "variant": "angle-a"}
        ref = {r["history_index"]: {"history_index": r["history_index"], "digest": r["digest"]}
               for r in call_tool("pausio_get_montage", args, client)["draft_history"]["points"]}
        # "Torna a questa bozza" (#2 from #4): the Studio's atomic batch of existing undo commands.
        state = self.post("command-batch", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                            "commands": [{"type": "history.undo", "payload": {}}] * 2})
        q = state["project"]
        self.assertEqual((len(q["clips"]), q["can_redo"]), (2, True))
        rec = self.post("montage-experiment", {"session": "shoot", "variant": "angle-a", "revision": q["revision"],
                                               "baseline": ref[2], "candidate": ref[4], "variable": "clip_selection", "verdict": "reverted"})
        self.assertEqual(rec["entry"]["active_after"], ref[2])
        self.assertEqual(rec["entry"]["measures"]["clips"]["added"], 2)
        # The choice stays reversible: redo twice returns to the candidate.
        q = self.post("command-batch", {"session": "shoot", "variant": "angle-a", "revision": q["revision"],
                                        "commands": [{"type": "history.redo", "payload": {}}] * 2})["project"]
        self.assertEqual(len(q["clips"]), 4)
        q = self.command(q, "history.undo", {})
        q = self.command(q, "clip.audio.gain", {"clip_id": "1" * 32, "gain_db": -2})  # truncates #4
        with self.assertRaises(MCPToolError):
            call_tool("pausio_record_montage_experiment", {**args, "revision": q["revision"], "baseline": ref[2],
                                                           "candidate": ref[4], "variable": "other", "verdict": "kept"}, client)
        listed = self.post("montage-experiments", {"session": "shoot", "variant": "angle-a"})
        self.assertNotIn(ref[4]["digest"], [r["digest"] for r in listed["history"]["points"]])
        self.assertEqual(listed["count"], 1)  # old entries are kept, stale refs are history

    def test_unconsented_source_is_rejected_and_writes_nothing(self):
        from pausio.local_mcp import MCPToolError, call_tool
        a, b, p = self.build()
        p = self.command(p, "clip.remove", {"clip_id": "2" * 32})
        p = self.command(p, "clip.remove", {"clip_id": "4" * 32})
        client, scope = self.grant(a, b, assets=[a])
        args = {"scope": scope, "variant": "angle-a", "revision": p["revision"], "variable": "other", "verdict": "kept"}
        ref = {r["history_index"]: {"history_index": r["history_index"], "digest": r["digest"]}
               for r in call_tool("pausio_get_montage", {"scope": scope, "variant": "angle-a"}, client)["draft_history"]["points"]}
        with self.assertRaises(MCPToolError) as ctx:
            call_tool("pausio_record_montage_experiment", {**args, "baseline": ref[4]}, client)
        self.assertIn("autorizzazione", str(ctx.exception))
        ok = call_tool("pausio_record_montage_experiment", {**args, "baseline": ref[1], "candidate": ref[6]}, client)
        self.assertEqual(ok["log"]["count"], 1)


    def test_log_is_filtered_to_the_readers_grant_and_text_consent(self):
        """Entries recorded by Studio (text evidence, both takes) never reach an agent
        whose current grant does not cover them; word evidence is redacted without text."""
        from pausio.local_mcp import call_tool
        a, b, p = self.build()
        p = self.command(p, "clip.remove", {"clip_id": "2" * 32})
        p = self.command(p, "clip.remove", {"clip_id": "4" * 32})
        history = self.post("montage-experiments", {"session": "shoot", "variant": "angle-a"})["history"]["points"]
        ref = {r["history_index"]: {"history_index": r["history_index"], "digest": r["digest"]} for r in history}
        studio = {"session": "shoot", "variant": "angle-a", "revision": p["revision"], "verdict": "kept"}
        self.post("montage-experiment", {**studio, "variable": "other", "baseline": ref[0], "candidate": ref[1]})  # take A only
        self.post("montage-experiment", {**studio, "variable": "clip_order", "baseline": ref[3], "candidate": ref[4]})  # A and B
        self.assertEqual(self.post("montage-experiments", {"session": "shoot", "variant": "angle-a"})["count"], 2)
        # Agent with take A only and no text consent.
        client, scope = self.grant(a, b, assets=[a], text=False)
        args = {"scope": scope, "variant": "angle-a", "revision": p["revision"]}
        pair = {"baseline": ref[1], "candidate": ref[6]}  # both drafts use take A only
        log = call_tool("pausio_compare_montage_drafts", {**args, **pair}, client)["experiment_log"]
        self.assertEqual((log["count"], log["omitted_outside_grant"]), (1, 1))
        shown = log["recent"][0]
        self.assertEqual(shown["variable"], "other")
        self.assertEqual(shown["assets"]["takes"], [a])
        self.assertEqual(shown["measures"]["joins"]["word_check"], "unknown")
        self.assertIsNone(shown["measures"]["joins"]["inside_words"])
        self.assertFalse(any(c.startswith("speech_") for c in shown["measures"]["issues"]))
        self.assertIn("word_evidence_redacted", shown["evidence_unavailable"])
        self.assertNotIn(b, json.dumps(log))
        # The record response is scoped the same way.
        own = call_tool("pausio_record_montage_experiment", {**args, "variable": "other", "verdict": "undecided",
                                                              **pair}, client)
        self.assertEqual((own["log"]["count"], own["log"]["omitted_outside_grant"]), (2, 1))
        self.assertFalse(own["entry"]["text_evidence"])
        # Full grant with text consent sees everything, unredacted.
        client, scope = self.grant(a, b, text=True)
        full = call_tool("pausio_compare_montage_drafts", {**args, **pair, "scope": scope}, client)["experiment_log"]
        self.assertEqual((full["count"], full["omitted_outside_grant"]), (3, 0))
        studio_entry = next(r for r in full["recent"] if r["variable"] == "clip_order")
        self.assertNotIn("word_evidence_redacted", studio_entry["evidence_unavailable"])
        # Studio (local creator) is not filtered.
        local = self.post("montage-compare", {"session": "shoot", "variant": "angle-a", "revision": p["revision"], **pair})
        self.assertEqual(local["experiment_log"]["count"], 3)

    def test_entries_without_a_recorded_footprint_are_hidden_from_agents(self):
        from pausio import montage_experiments as mx
        legacy = {"verdict": "kept", "measures": {}, "evidence_unavailable": []}
        scope = {"takes": frozenset({"a" * 64}), "composition": frozenset(), "text": True}
        self.assertFalse(mx.visible(legacy, scope))
        self.assertTrue(mx.visible(legacy, None))

if __name__ == "__main__":
    unittest.main()
