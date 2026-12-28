"""SP-01 speech integrity: per-edge word evidence, duplicates and coverage (pure)."""
from __future__ import annotations

import json
import unittest

from pausio import montage_readiness as mr
from pausio import speech_integrity as si
from pausio.project_commands import ProjectTape, MULTI_SOURCE_MEDIA

SECRET = "Segreto"
A = {"sha256": "a"*64, "filename": "a.mp4", "duration_ms": 10000, "has_audio": True}
B = {**A, "sha256": "b"*64, "filename": "b.mp4"}
SILENT = {**A, "sha256": "c"*64, "filename": "c.mp4", "has_audio": False}
OK = {"clips": {}, "composition": {}}
ABSENT = {"kind": None, "status": "absent", "revision": None, "report": None}
WORDS = [{"start_ms": 100, "end_ms": 400, "text": "Prima"}, {"start_ms": 500, "end_ms": 900, "text": SECRET}]


def clip(source, ident, start, end):
    return {"clip_id": ident*32, "source": source, "start_ms": start, "end_ms": end}


def tape(*clips, cues=None, sha=A["sha256"]):
    p = ProjectTape(MULTI_SOURCE_MEDIA)
    for row in clips:
        p = p.append("clip.add", row)
    if cues is not None:
        p = p.append("caption.sources.set", {"style": "social", "sources": [{"sha256": sha, "cues": cues}]})
    return p


def worded_cue(ident="1", words=WORDS, text="Prima " + SECRET):
    return {"id": ident*32, "start_ms": words[0]["start_ms"], "end_ms": words[-1]["end_ms"], "text": text,
            "words": words}


def transcript(*segments):
    return {"transcript": {"segments": list(segments), "word_timestamps_available": True},
            "transcript_cache_key": "f"*64, "quiet": None}


def segment(words, text=None):
    return {"start_ms": words[0]["start_ms"], "end_ms": words[-1]["end_ms"],
            "text": text if text is not None else " ".join(w["text"] for w in words), "words": words}


def edge(report, clip_ident, which):
    return next(e for e in report["edges"] if e["clip_id"] == clip_ident*32 and e["edge"] == which)


class EdgeClassification(unittest.TestCase):
    def test_cut_crossing_caption_word_is_clipped_and_an_error(self):
        p = tape(clip(A, "1", 0, 700), clip(B, "2", 2000, 4000), cues=[worded_cue()])
        report = si.analyze(p, evidence={}, text=True)
        row = edge(report, "1", "end")
        self.assertEqual((row["status"], row["evidence"], row["source_ms"], row["output_ms"]),
                         ("clipped", "caption_word_timing", 700, 700))
        self.assertEqual((row["nearest_word_boundary_ms"], row["inside_word"]), (200, True))
        result = mr.assess(p, sources=OK, render=ABSENT, speech=report)
        clipped = [i for i in result["issues"] if i["code"] == "speech_word_clipped"]
        self.assertEqual(len(clipped), 1)
        self.assertEqual(clipped[0]["severity"], "error")
        self.assertEqual(clipped[0]["output_range"], {"start_ms": 200, "end_ms": 700})
        self.assertEqual(clipped[0]["candidate_command"], {"type": "clip.trim", "target": {"clip_id": "1"*32}})
        self.assertEqual(clipped[0]["evidence"], "caption_word_timing")
        self.assertEqual(result["summary"]["status"], "blocked")
        self.assertEqual(result["speech_integrity"], report)
        self.assertNotIn(SECRET, json.dumps(result))
        self.assertNotIn("Prima", json.dumps(result))

    def test_padding_thresholds(self):
        cues = [worded_cue()]
        inside_shallow = si.analyze(tape(clip(A, "1", 0, 530), cues=cues), evidence={}, text=True)
        row = edge(inside_shallow, "1", "end")
        self.assertEqual((row["status"], row["inside_word"], row["nearest_word_boundary_ms"]), ("tight", True, 30))
        self.assertEqual(edge(si.analyze(tape(clip(A, "1", 0, 530), cues=cues), evidence={}, text=True, padding=20),
                              "1", "end")["status"], "clipped")
        near = si.analyze(tape(clip(A, "1", 0, 460), cues=cues), evidence={}, text=True)
        row = edge(near, "1", "end")
        self.assertEqual((row["status"], row["inside_word"], row["nearest_word_boundary_ms"]), ("tight", False, 40))
        relaxed = si.analyze(tape(clip(A, "1", 0, 460), cues=cues), evidence={}, text=True, padding=30)
        self.assertEqual(edge(relaxed, "1", "end")["status"], "ok")
        self.assertEqual(relaxed["padding_ms"], 30)
        p = tape(clip(A, "1", 0, 460), clip(B, "2", 0, 1000), cues=cues)
        issue = next(i for i in mr.assess(p, sources=OK, render=ABSENT, speech=si.analyze(p, evidence={}, text=True))
                     ["issues"] if i["code"] == "speech_edge_tight")
        self.assertEqual(issue["severity"], "warning")
        self.assertEqual(issue["measured"]["padding_ms"], si.EDGE_PADDING_MS)

    def test_ok_requires_observed_words_on_both_sides(self):
        cues = [worded_cue()]
        # 1500 ms after the last word: one-sided evidence is not "ok" (silence is never assumed).
        row = edge(si.analyze(tape(clip(A, "1", 0, 2400), cues=cues), evidence={}, text=True), "1", "end")
        self.assertEqual((row["status"], row["reason"], row["nearest_word_boundary_ms"]),
                         ("unknown", "no_word_timing_near_edge", 1500))
        self.assertFalse(si.analyze(tape(clip(A, "1", 0, 2400), cues=cues), evidence={}, text=True)["silence_proven"])

    def test_partial_caption_clocks_and_never_inferred_from_text_length(self):
        late = [{"start_ms": 3000, "end_ms": 3300, "text": "Poi"}]
        cues = [worded_cue(), {"id": "2"*32, "start_ms": 1200, "end_ms": 2800, "text": "x" * 40},  # no clocks
                worded_cue("3", late, "Poi")]
        p = tape(clip(A, "1", 0, 2000), clip(B, "2", 0, 1000), cues=cues)
        report = si.analyze(p, evidence={}, text=True)
        row = edge(report, "1", "end")
        self.assertEqual((row["status"], row["evidence"], row["reason"]),
                         ("unknown", "caption_word_timing", "inside_phrase_without_word_timing"))
        self.assertIsNone(row["nearest_word_boundary_ms"])
        # (Cues whose words do not spell their text are rejected by the v11 reducer;
        # ASR segments with such words are covered in test_asr_transcript_*.)
        cov = next(c for c in report["coverage"] if c["asset_id"] == A["sha256"])
        # Caption-only lane: timed = verified cue span 100–900 inside used 0–2000.
        self.assertEqual((cov["used_ms"], cov["timed_ms"], cov["coverage_pct"]), (2000, 800, 40.0))
        self.assertEqual(cov["untimed_spans"], 2)
        self.assertEqual(cov["captions"], {"cues": 3, "aligned_cues": 2, "fallback_cues": 1})
        self.assertEqual(cov["untimed_output_ranges"][0], {"start_ms": 0, "end_ms": 100})
        result = mr.assess(p, sources=OK, render=ABSENT, speech=report)
        partial = next(i for i in result["issues"] if i["code"] == "speech_timing_coverage_partial")
        self.assertEqual(partial["severity"], "unknown")
        self.assertEqual(partial["measured"]["coverage_pct"], 40.0)
        unverified = [i for i in result["issues"] if i["code"] == "speech_edge_unverified"]
        self.assertTrue(unverified and all(i["severity"] == "unknown" for i in unverified))
        self.assertEqual(unverified[0]["suggested_tool"], "pausio_get_montage_audio")

    def test_absent_clocks_unknown_and_quiet_interval_never_decides(self):
        p = tape(clip(A, "1", 0, 2000), clip(B, "2", 0, 1000))
        report = si.analyze(p, evidence={}, text=True)
        row = edge(report, "1", "end")
        self.assertEqual((row["status"], row["evidence"], row["reason"], row["quiet_interval"]),
                         ("unknown", "none", "no_word_timing", None))
        quiet = {A["sha256"]: {"transcript": None, "transcript_cache_key": None, "quiet": [(1500, 2500)]}}
        row = edge(si.analyze(p, evidence=quiet, text=True), "1", "end")
        self.assertEqual((row["status"], row["evidence"], row["quiet_interval"]), ("unknown", "vad", True))
        self.assertEqual(report["status"], "partial")
        self.assertEqual(next(c for c in report["coverage"] if c["asset_id"] == A["sha256"])["coverage_pct"], 0.0)

    def test_asr_transcript_evidence_and_asr_silence(self):
        first = [{"start_ms": 100, "end_ms": 400, "text": "Uno"}, {"start_ms": 450, "end_ms": 900, "text": "due"}]
        second = [{"start_ms": 1600, "end_ms": 1900, "text": "tre"}]
        fallback = {"start_ms": 4000, "end_ms": 5000, "text": "quattro",  # words do not spell the text
                    "words": [{"start_ms": 4000, "end_ms": 4300, "text": "cinque"}]}
        ev = {A["sha256"]: transcript(segment(first), segment(second), fallback)}
        p = tape(clip(A, "1", 0, 600), clip(A, "2", 1200, 4500))
        report = si.analyze(p, evidence=ev, text=True)
        self.assertEqual((edge(report, "1", "end")["status"], edge(report, "1", "end")["evidence"]),
                         ("clipped", "asr_transcript"))
        # 1200: between ASR words 300 ms before and 400 ms after -> observed gap, not proven silence.
        row = edge(report, "2", "start")
        self.assertEqual((row["status"], row["nearest_word_boundary_ms"], row["evidence"]), ("ok", 300, "asr_transcript"))
        row = edge(report, "2", "end")
        self.assertEqual((row["status"], row["evidence"], row["reason"]),
                         ("unknown", "asr_transcript", "inside_phrase_without_word_timing"))
        cov = next(c for c in report["coverage"] if c["asset_id"] == A["sha256"])
        self.assertEqual(cov["lanes"], {"caption_word_timing": False, "asr_transcript": True})
        self.assertEqual((cov["used_ms"], cov["timed_ms"], cov["untimed_spans"]), (3900, 3400, 1))
        self.assertEqual(cov["untimed_output_ranges"], [{"start_ms": 3400, "end_ms": 3900}])
        self.assertEqual(cov["asr"]["aligned_segments"], 2)
        self.assertEqual(cov["asr"]["fallback_segments"], 1)
        self.assertEqual(cov["asr"]["cache_key"], "f"*64)
        self.assertEqual(cov["bound_to"], "source_sha256")
        self.assertNotIn("quattro", json.dumps(report))
        # A verified caption phrase re-covers the ASR fallback span.
        late = [{"start_ms": 4000, "end_ms": 5000, "text": "Quattro"}]
        both = si.analyze(tape(clip(A, "1", 0, 600), clip(A, "2", 1200, 4500), cues=[worded_cue("9", late, "Quattro")]),
                          evidence=ev, text=True)
        row = edge(both, "2", "end")
        self.assertEqual((row["status"], row["evidence"]), ("clipped", "caption_word_timing"))
        self.assertEqual(next(c for c in both["coverage"] if c["asset_id"] == A["sha256"])["coverage_pct"], 100.0)


class StructureAndConsent(unittest.TestCase):
    def test_source_boundaries_and_seamless_continuations_are_not_cuts(self):
        p = tape(clip(A, "1", 0, 1000), clip(A, "2", 1000, A["duration_ms"]))
        report = si.analyze(p, evidence={}, text=True)
        self.assertEqual(report["edges"], [])
        self.assertEqual(report["edges_skipped"], {"source_boundary": 2, "continuous": 2})
        self.assertEqual(report["duplicates"]["repeated_joins"], [])
        self.assertEqual(report["status"], "checked")

    def test_duplicate_source_spans_and_repeated_joins(self):
        p = tape(clip(A, "1", 1000, 2000), clip(B, "2", 0, 1000), clip(A, "3", 1000, 2000), clip(B, "4", 0, 1000),
                 clip(A, "5", 1500, 3000))
        dup = si.analyze(p, evidence={}, text=False)["duplicates"]
        spans = {(s["first_clip_id"][0], s["clip_id"][0]): s for s in dup["source_spans"]}
        self.assertEqual(set(spans), {("1", "3"), ("1", "5"), ("3", "5"), ("2", "4")})
        self.assertEqual(spans[("1", "5")]["overlap_ms"], 500)
        self.assertEqual(spans[("1", "5")]["source_range"], {"start_ms": 1500, "end_ms": 2000})
        self.assertEqual(spans[("1", "5")]["first_output_range"], {"start_ms": 500, "end_ms": 1000})
        self.assertEqual(spans[("1", "5")]["output_range"], {"start_ms": 4000, "end_ms": 4500})
        self.assertEqual(len(dup["repeated_joins"]), 1)
        join = dup["repeated_joins"][0]
        self.assertEqual((join["from_asset_id"], join["from_source_ms"], join["to_asset_id"], join["to_source_ms"]),
                         (A["sha256"], 2000, B["sha256"], 0))
        self.assertEqual((join["count"], join["output_ms"], join["clip_ids"]), (2, [1000, 3000], ["2"*32, "4"*32]))
        result = mr.assess(p, sources=OK, render=ABSENT, speech=si.analyze(p, evidence={}, text=False))
        warn = [i for i in result["issues"] if i["code"] in ("duplicate_source_span", "repeated_join")]
        self.assertTrue(warn and all(i["severity"] == "warning" for i in warn))
        rj = next(i for i in warn if i["code"] == "repeated_join")
        self.assertEqual(rj["output_range"], {"start_ms": 2500, "end_ms": 3500})
        self.assertEqual(rj["candidate_command"], {"type": "clip.remove", "target": {"clip_id": "4"*32}})

    def test_no_audio_take(self):
        p = tape(clip(SILENT, "1", 500, 1500), clip(A, "2", 0, 700), cues=[worded_cue()])
        report = si.analyze(p, evidence={}, text=True)
        self.assertEqual({k: edge(report, "1", k)["status"] for k in ("start", "end")}, {"start": "ok", "end": "ok"})
        self.assertEqual(edge(report, "1", "end")["reason"], "take_has_no_audio")
        self.assertEqual(next(c for c in report["coverage"] if c["asset_id"] == SILENT["sha256"])["status"], "no_audio")
        codes = [i["code"] for i in mr.assess(p, sources=OK, render=ABSENT, speech=report)["issues"]
                 if (i["measured"] or {}).get("clip_id") == "1"*32]
        self.assertNotIn("speech_edge_unverified", codes)

    def test_source_offset_maps_one_to_one_to_output(self):
        # v11 clips play at rate 1.0: output = output_start + (source - start).
        words = [{"start_ms": 3950, "end_ms": 4100, "text": "Ecco"}, {"start_ms": 4300, "end_ms": 4500, "text": "qui"}]
        p = tape(clip(B, "1", 0, 2000), clip(A, "2", 4000, 6000), cues=[worded_cue("1", words, "Ecco qui")])
        report = si.analyze(p, evidence={}, text=True)
        row = edge(report, "2", "start")
        self.assertEqual((row["source_ms"], row["output_ms"], row["status"], row["nearest_word_boundary_ms"]),
                         (4000, 2000, "tight", 50))
        issue = next(i for i in mr.assess(p, sources=OK, render=ABSENT, speech=report)["issues"]
                     if i["code"] == "speech_edge_tight")
        self.assertEqual(issue["output_range"], {"start_ms": 2000, "end_ms": 2500})

    def test_without_text_consent_everything_is_unknown_but_duplicates_remain(self):
        p = tape(clip(A, "1", 0, 700), clip(A, "2", 300, 1000), cues=[worded_cue()])
        report = si.analyze(p, evidence={A["sha256"]: transcript(segment(WORDS))}, text=False)
        self.assertEqual((report["status"], report["reason"]), ("unknown", "text_consent_required"))
        self.assertTrue(all(e["status"] == "unknown" and e["reason"] == "text_consent_required" for e in report["edges"]))
        self.assertEqual(report["coverage"][0]["status"], "unknown")
        self.assertEqual(len(report["duplicates"]["source_spans"]), 1)
        codes = [i["code"] for i in mr.assess(p, sources=OK, render=ABSENT, speech=report)["issues"]]
        self.assertEqual(codes.count("speech_evidence_not_authorized"), 1)
        self.assertNotIn("speech_edge_unverified", codes)
        self.assertNotIn("speech_word_clipped", codes)
        self.assertIn("duplicate_source_span", codes)

    def test_new_edges_marked_against_base_and_report_is_deterministic(self):
        base = tape(clip(A, "1", 0, 2000), clip(B, "2", 0, 1000), cues=[worded_cue()])
        cand = base.append("clip.trim", {"clip_id": "1"*32, "start_ms": 0, "end_ms": 700})
        report = si.analyze(cand, evidence={}, text=True, base=base)
        self.assertTrue(edge(report, "1", "end")["new"])
        self.assertFalse(edge(report, "2", "end")["new"])
        self.assertEqual(report, si.analyze(cand, evidence={}, text=True, base=base))
        self.assertNotIn("new", edge(si.analyze(cand, evidence={}, text=True), "1", "end"))

    def test_empty_timeline_and_issue_contract(self):
        empty = si.analyze(ProjectTape(MULTI_SOURCE_MEDIA), evidence={}, text=True)
        self.assertEqual((empty["status"], empty["reason"], empty["edges"]), ("unknown", "empty_timeline", []))
        p = tape(clip(A, "1", 0, 700), clip(A, "2", 300, 1000), clip(B, "3", 0, 500), cues=[worded_cue()])
        for row in mr.assess(p, sources=OK, render=ABSENT, speech=si.analyze(p, evidence={}, text=True))["issues"]:
            self.assertIn(row["code"], mr.ISSUE_CODES)
            if row["output_range"]:
                self.assertLess(row["output_range"]["start_ms"], row["output_range"]["end_ms"])


if __name__ == "__main__":
    unittest.main()
