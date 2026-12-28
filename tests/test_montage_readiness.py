"""D3 publication readiness: pure timeline checks and real Studio/MCP parity."""
from __future__ import annotations

import copy
import json
import unittest

from pausio import montage_readiness as mr
from pausio.project_commands import ProjectTape, MULTI_SOURCE_MEDIA, default_multi_audio, default_audio_mix

SECRET = "Parola segreta privata"
A = {"sha256": "a"*64, "filename": "a.mp4", "duration_ms": 10000, "has_audio": True}
B = {**A, "sha256": "b"*64, "filename": "b.mp4"}
SILENT = {**A, "sha256": "c"*64, "filename": "c.mp4", "has_audio": False}
OK = {"clips": {}, "composition": {}}
ABSENT = {"kind": None, "status": "absent", "revision": None, "report": None}


def clip(source, ident, start, end):
    return {"clip_id": ident*32, "source": source, "start_ms": start, "end_ms": end}


def cue(ident, start, end, text=SECRET):
    return {"id": ident*32, "start_ms": start, "end_ms": end, "text": text}


def tape(*clips):
    p = ProjectTape(MULTI_SOURCE_MEDIA)
    for row in clips:
        p = p.append("clip.add", row)
    return p


def current(p, lufs=-14.2, peak=-1.5, status="met"):
    output = {"integrated_lufs": lufs, "true_peak_dbtp": peak, "loudness_range_lu": 4.0}
    return {"kind": "preview", "status": "current", "revision": p.revision,
            "report": {"output": output, "target_status": status}}


def codes(result, severity=None):
    return [i["code"] for i in result["issues"] if severity in (None, i["severity"])]


class ReadinessTimelineChecks(unittest.TestCase):
    def test_empty_timeline_is_blocked(self):
        result = mr.assess(ProjectTape(MULTI_SOURCE_MEDIA), sources=OK, render=ABSENT)
        self.assertEqual(codes(result, "error"), ["timeline_empty"])
        self.assertEqual(result["summary"]["status"], "blocked")
        self.assertIsNone(result["issues"][0]["output_range"])
        self.assertEqual(result["issues"][0]["candidate_command"], {"type": "clip.add", "target": {}})
        self.assertNotIn("render_absent", codes(result))
        self.assertFalse(result["summary"]["publication_ready_claimed"])

    def test_every_issue_has_contract_shape_and_known_code(self):
        p = tape(clip(A, "1", 0, 400), clip(B, "2", 0, 3000))
        result = mr.assess(p, sources=OK, render=ABSENT)
        self.assertEqual(result["timebase"], "edited_output")
        self.assertEqual(result["revision"], p.revision)
        for row in result["issues"]:
            self.assertTrue({"code", "severity", "output_range", "measured", "evidence", "suggestion",
                             "candidate_command"} <= set(row))
            self.assertIn(row["code"], mr.ISSUE_CODES)
            self.assertIn(row["severity"], mr.SEVERITIES)
            if row["output_range"]:
                self.assertLess(row["output_range"]["start_ms"], row["output_range"]["end_ms"])
        severities = [mr.SEVERITIES.index(r["severity"]) for r in result["issues"]]
        self.assertEqual(severities, sorted(severities))

    def test_short_clip_at_join(self):
        p = tape(clip(A, "1", 0, 3000), clip(B, "2", 0, mr.SHORT_CLIP_WARNING_MS - 100))
        short = next(i for i in mr.assess(p, sources=OK, render=ABSENT)["issues"] if i["code"] == "clip_very_short")
        self.assertEqual(short["output_range"], {"start_ms": 3000, "end_ms": 3500})
        self.assertEqual(short["measured"]["duration_ms"], 500)
        self.assertEqual(short["candidate_command"], {"type": "clip.trim", "target": {"clip_id": "2"*32}})

    def test_source_and_composition_library_states(self):
        p = tape(clip(A, "1", 0, 2000), clip(B, "2", 0, 2000), clip(SILENT, "3", 0, 2000))
        p = p.append("audio.add", {"clip": {"id": "d"*32, "asset_sha256": "e"*64, "filename": "m.mp3",
                                            "start_ms": 500, "duration_ms": 1000, "gain_db": 0, "bus": "music"}})
        sources = {"clips": {A["sha256"]: "missing", B["sha256"]: "file_missing", SILENT["sha256"]: "metadata_mismatch"},
                   "composition": {"d"*32: "missing"}}
        result = mr.assess(p, sources=sources, render=ABSENT)
        errors = {i["code"]: i for i in result["issues"] if i["severity"] == "error"}
        self.assertEqual(set(errors), {"source_missing", "source_file_missing", "source_metadata_mismatch",
                                       "composition_asset_mismatch"})
        self.assertEqual(errors["source_file_missing"]["output_range"], {"start_ms": 2000, "end_ms": 4000})
        self.assertEqual(errors["composition_asset_mismatch"]["output_range"], {"start_ms": 500, "end_ms": 1500})
        self.assertEqual(errors["composition_asset_mismatch"]["candidate_command"]["type"], "audio.remove")
        self.assertEqual(result["summary"]["status"], "blocked")

    def test_audio_absent_and_voice_muted(self):
        self.assertIn("audio_absent", codes(mr.assess(tape(clip(SILENT, "1", 0, 2000)), sources=OK, render=ABSENT)))
        silent = mr.assess(tape(clip(SILENT, "1", 0, 2000)), sources=OK, render=ABSENT)
        self.assertNotIn("loudness_unmeasured", codes(silent))
        p = tape(clip(A, "1", 0, 2000)).append("audio.mixer.configure", {**default_audio_mix(), "voice_muted": True})
        self.assertIn("voice_muted", codes(mr.assess(p, sources=OK, render=ABSENT)))
        # An unmuted voiceover on an unmuted voiceover bus suppresses voice_muted.
        vo = {"id": "f" * 32, "asset_sha256": "e" * 64, "filename": "vo.wav",
              "start_ms": 0, "duration_ms": 1800, "gain_db": 0, "bus": "voiceover", "muted": False}
        with_vo = p.append("audio.add", {"clip": vo})
        self.assertNotIn("voice_muted", codes(mr.assess(with_vo, sources=OK, render=ABSENT)))
        # Muting the voiceover clip or bus restores the warning.
        muted_clip = with_vo.append("audio.clip.mix", {"clip_id": vo["id"], "gain_db": 0, "muted": True})
        self.assertIn("voice_muted", codes(mr.assess(muted_clip, sources=OK, render=ABSENT)))
        buses = {b: {"gain_db": 0, "muted": (b == "voiceover")} for b in ("music", "riser", "sfx", "voiceover")}
        muted_bus = with_vo.append("audio.mixer.configure", {**default_audio_mix(), "voice_muted": True, "buses": buses})
        self.assertIn("voice_muted", codes(mr.assess(muted_bus, sources=OK, render=ABSENT)))

    def test_caption_checks_over_cuts_and_limits(self):
        p = tape(clip(A, "1", 0, 2000), clip(A, "2", 4000, 8000))
        cues = [cue("1", 1500, 4500),                         # crosses both cuts
                cue("2", 5000, 5400, "Breve"),                # too short
                cue("3", 5450, 6400, "x" * (mr.CAPTION_MAX_CHARS + 4)),  # long, fast, flicker gap 50 ms
                cue("4", 6500, 7900, "Calmo")]
        p = p.append("caption.sources.set", {"style": "social", "sources": [{"sha256": A["sha256"], "cues": cues}]})
        result = mr.assess(p, sources=OK, render=ABSENT)
        found = codes(result)
        for code in ("caption_cut_at_join", "caption_too_short", "caption_too_long",
                     "caption_reading_speed_high", "caption_flicker_gap"):
            self.assertIn(code, found)
        cuts = [i for i in result["issues"] if i["code"] == "caption_cut_at_join"]
        # Visible fragments: 1500–2000 in clip 1 and 4000–4500 (output 2000–2500) in clip 2.
        self.assertEqual([c["output_range"] for c in cuts],
                         [{"start_ms": 1500, "end_ms": 2000}, {"start_ms": 2000, "end_ms": 2500}])
        self.assertEqual(cuts[0]["measured"]["cue_ms"], 3000)
        gap = next(i for i in result["issues"] if i["code"] == "caption_flicker_gap")
        self.assertEqual(gap["measured"]["gap_ms"], 50)
        self.assertNotIn("captions_absent", found)
        self.assertNotIn("caption_font_outside_trial", found)  # social preset 64 px

    def test_caption_font_absent_and_orphaned_sources(self):
        p = tape(clip(A, "1", 0, 3000))
        self.assertIn("captions_absent", codes(mr.assess(p, sources=OK, render=ABSENT)))
        p = tape(clip(A, "1", 0, 3000), clip(B, "2", 0, 3000)).append("caption.sources.set", {"style": "minimal", "sources": [
            {"sha256": A["sha256"], "cues": [cue("1", 100, 2000)]}, {"sha256": B["sha256"], "cues": [cue("2", 100, 2000)]}]})
        font = next(i for i in mr.assess(p, sources=OK, render=ABSENT)["issues"] if i["code"] == "caption_font_outside_trial")
        self.assertEqual(font["measured"]["font_size_px"], 48)
        p = p.append("clip.remove", {"clip_id": "2"*32})
        self.assertIn("caption_source_orphaned", codes(mr.assess(p, sources=OK, render=ABSENT)))

    def test_never_returns_text_and_never_mutates(self):
        p = tape(clip(A, "1", 0, 2000), clip(A, "2", 4000, 6000)).append(
            "caption.sources.set", {"style": "social", "sources": [{"sha256": A["sha256"], "cues": [cue("1", 1000, 5000)]}]})
        before = copy.deepcopy(p.as_dict())
        first = mr.assess(p, sources=OK, render=current(p))
        self.assertNotIn(SECRET, json.dumps(first))
        self.assertNotIn("Parola", json.dumps(first))
        self.assertFalse(first["text_included"])
        self.assertFalse(first["auto_applied"])
        self.assertEqual(p.as_dict(), before)
        self.assertEqual(first, mr.assess(p, sources=OK, render=current(p)))


class ReadinessRenderEvidence(unittest.TestCase):
    def test_absent_render_keeps_expensive_measures_unknown(self):
        p = tape(clip(A, "1", 0, 2000))
        result = mr.assess(p, sources=OK, render=ABSENT)
        unknown = {i["code"]: i for i in result["issues"] if i["severity"] == "unknown"}
        self.assertEqual(set(unknown), {"render_absent", "loudness_unmeasured", "black_frames_not_measured",
                                        "listening_not_performed"})
        self.assertEqual(unknown["render_absent"]["suggested_tool"], "pausio_prepare_montage_preview")
        self.assertIsNone(result["measurements"]["integrated_lufs"])
        self.assertEqual(result["render"], {"kind": None, "status": "absent", "revision": None, "stale": False, "job": None})

    def test_stale_render_is_unknown_not_reused(self):
        p = tape(clip(A, "1", 0, 2000))
        stale = {"kind": "preview", "status": "stale", "revision": None, "report": None}
        result = mr.assess(p, sources=OK, render=stale)
        self.assertIn("render_stale", codes(result, "unknown"))
        self.assertIn("loudness_unmeasured", codes(result, "unknown"))
        self.assertTrue(result["render"]["stale"])
        self.assertIsNone(result["measurements"]["true_peak_dbtp"])
        self.assertNotIn("loudness_off_target", codes(result))

    def test_current_report_measures_against_named_targets(self):
        p = tape(clip(A, "1", 0, 2000))
        ok = mr.assess(p, sources=OK, render=current(p))
        self.assertEqual(ok["targets"], {"integrated_lufs": mr.DEFAULT_TARGET_LUFS,
                                         "true_peak_dbtp": mr.DEFAULT_TRUE_PEAK_CEILING_DBTP,
                                         "tolerance_lu": mr.LOUDNESS_TOLERANCE_LU, "source": "plan_default"})
        self.assertEqual(ok["measurements"]["integrated_lufs"], -14.2)
        self.assertEqual(ok["measurements"]["measured_on"], "preview")
        self.assertEqual(ok["render"]["revision"], p.revision)
        self.assertFalse({"loudness_off_target", "true_peak_over_ceiling", "loudness_unmeasured",
                          "render_absent", "render_stale"} & set(codes(ok)))
        # Listening and black frames stay unknown even with a measured render.
        self.assertIn("listening_not_performed", codes(ok, "unknown"))
        self.assertIn("black_frames_not_measured", codes(ok, "unknown"))
        loud = mr.assess(p, sources=OK, render=current(p, lufs=-9.0, peak=0.3))
        issues = {i["code"]: i for i in loud["issues"]}
        self.assertEqual(issues["loudness_off_target"]["measured"]["integrated_lufs"], -9.0)
        self.assertEqual(issues["true_peak_over_ceiling"]["measured"]["true_peak_dbtp"], 0.3)
        self.assertEqual(issues["true_peak_over_ceiling"]["candidate_command"]["type"], "audio.master.configure")
        # Project mastering target overrides plan default.
        mastered = p.append("audio.master.configure", {**default_multi_audio(), "enabled": True})
        result = mr.assess(mastered, sources=OK, render=current(mastered, lufs=-16.3, peak=-1.6))
        self.assertEqual(result["targets"]["source"], "project_master")
        self.assertEqual(result["targets"]["integrated_lufs"], -16.0)
        self.assertNotIn("loudness_off_target", codes(result))
        self.assertIn("loudness_off_target", codes(mr.assess(mastered, sources=OK, render=current(mastered, lufs=-14.0))))

    def test_unmeasurable_current_report_is_unknown(self):
        p = tape(clip(A, "1", 0, 2000))
        render = current(p, lufs=None, peak=None, status="unmeasurable")
        self.assertIn("loudness_unmeasured", codes(mr.assess(p, sources=OK, render=render), "unknown"))


if __name__ == "__main__":
    unittest.main()
