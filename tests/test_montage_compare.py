"""D4 draft comparison: pure history references and real Studio/MCP parity."""
from __future__ import annotations

import json
import unittest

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


if __name__ == "__main__":
    unittest.main()
