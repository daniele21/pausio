"""SP-01 speech integrity: per-edge word evidence, duplicates and coverage (pure)."""
from __future__ import annotations

import http.client
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, quote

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


class StudioLabels(unittest.TestCase):
    def test_every_readiness_code_and_speech_evidence_has_an_italian_label(self):
        import re
        js = (Path(__file__).resolve().parents[1] / "src/pausio/studio_static/library_readiness_ui.js").read_text()
        codes = js.split("const CODES={", 1)[1].split("};", 1)[0]
        labelled = set(re.findall(r"^\s*([a-z_]+):\[", codes, re.M))
        self.assertEqual(labelled, set(mr.ISSUE_CODES))
        evidence = js.split("const EVIDENCE={", 1)[1].split("};", 1)[0]
        for name in (*si.EVIDENCE, "not_authorized"):
            self.assertRegex(evidence, r"\b%s:'" % name)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class SpeechIntegrityStudioMCP(unittest.TestCase):
    """Real Studio + MCP: cached local ASR evidence, identical D2/D3 JSON, text grant."""

    def setUp(self):
        try:
            from test_multisource_studio import fixtures
        except ModuleNotFoundError:  # run as tests.test_speech_integrity
            from tests.test_multisource_studio import fixtures
        from pausio.studio import StudioWorkspace, create_server
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.a, self.b = fixtures(self.root)  # b has no audio stream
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

    def test_asr_evidence_parity_and_text_grant(self):
        from pausio.local_mcp import StudioClient, call_tool
        from pausio.media_library import MediaLibrary
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        a, b = self.upload(self.a), self.upload(self.b)
        duration = next(t for t in self.state()["takes"] if t["asset_id"] == a)["metadata"]["duration_ms"]
        words = [{"start_ms": 100, "end_ms": 350, "text": "Prima"}, {"start_ms": 900, "end_ms": 1300, "text": "Dopo."}]
        asr = {"schema_version": 1, "source_duration_ms": duration, "provider": "pausio-local",
               "backend": "mlx-whisper", "model": "mlx-community/whisper-large-v3-turbo", "language": "it",
               "text": "Prima Dopo.", "segments": [{"start_ms": 100, "end_ms": 1300, "text": "Prima Dopo.",
                                                     "words": words}],
               "word_timestamps_available": True, "warnings": []}
        with (patch("pausio.media_library._check_local_runtime"),
              patch("pausio.media_library._local_model_directory", return_value=self.root / "snapshot"),
              patch("pausio.media_library.transcribe_video_local", return_value=asr)):
            with MediaLibrary(self.root / "library") as lib:
                record = lib.prepare_transcript("shoot", a)
        rows = [{"asset_id": a, "clip_id": "1"*32, "start_ms": 0, "end_ms": 1100},   # end inside "Dopo."
                {"asset_id": b, "clip_id": "2"*32, "start_ms": 0, "end_ms": 1000},   # no audio
                {"asset_id": a, "clip_id": "3"*32, "start_ms": 1000, "end_ms": 1800}]  # repeats 1000–1100
        p = self.state()["project"]
        for row in rows:
            p = self.post("command", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                      "type": "clip.add", "payload": row})["project"]
        client = StudioClient(self.server.server_port)
        origin = {"Origin": "http://"+self.host}

        def scope_for(text):
            grant = dict(session="shoot", assets=[a, b], text=text, prepare=False, variant="angle-a", edit=True)
            self.assertEqual(self.req("POST", "/api/library/grant-session", grant, origin)[0], 200)
            return call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        body = {"session": "shoot", "variant": "angle-a", "revision": p["revision"]}
        local = self.post("montage-readiness", body)
        args = {"scope": scope_for(True), "variant": "angle-a", "revision": p["revision"]}
        remote = call_tool("pausio_get_montage_readiness", args, client)
        self.assertEqual(remote, local)
        report = remote["speech_integrity"]
        status = {(e["clip_id"][0], e["edge"]): (e["status"], e["evidence"]) for e in report["edges"]}
        self.assertEqual(status[("1", "end")], ("clipped", "asr_transcript"))
        self.assertEqual(status[("3", "start")], ("clipped", "asr_transcript"))
        self.assertEqual(status[("2", "end")], ("ok", "none"))  # take without audio
        cov = next(c for c in report["coverage"] if c["asset_id"] == a)
        self.assertEqual((cov["asr"]["cache_key"], cov["lanes"]["asr_transcript"], cov["coverage_pct"]),
                         (record["cache_key"], True, 100.0))
        found = [i["code"] for i in remote["issues"]]
        self.assertEqual(found.count("speech_word_clipped"), 2)
        self.assertIn("duplicate_source_span", found)
        self.assertEqual(remote["summary"]["status"], "blocked")
        for secret in ("Prima", "Dopo"):
            self.assertNotIn(secret, json.dumps(remote))
        # D2: Studio dry run and MCP validate return the same speech report.
        commands = [{"type": "clip.trim", "payload": {"clip_id": "1"*32, "start_ms": 0, "end_ms": 600}}]
        dry = self.post("command-dry-run", {**body, "commands": commands})
        validated = call_tool("pausio_validate_montage_edits", {**args, "commands": commands}, client)
        self.assertEqual(dry["speech_integrity"], validated["speech_integrity"])
        fixed = next(e for e in validated["speech_integrity"]["edges"] if e["clip_id"] == "1"*32 and e["edge"] == "end")
        self.assertEqual((fixed["status"], fixed["new"], fixed["nearest_word_boundary_ms"]), ("ok", True, 250))
        # Without the text grant the cached transcript is not read at all.
        args["scope"] = scope_for(False)
        with patch("pausio.media_library.MediaLibrary.transcript", side_effect=AssertionError("read")):
            blind = call_tool("pausio_get_montage_readiness", args, client)
            blind_validate = call_tool("pausio_validate_montage_edits", {**args, "commands": commands}, client)
        self.assertEqual(blind["speech_integrity"]["reason"], "text_consent_required")
        self.assertEqual(blind_validate["speech_integrity"]["reason"], "text_consent_required")
        self.assertIn("speech_evidence_not_authorized", [i["code"] for i in blind["issues"]])
        self.assertEqual(self.state()["project"]["revision"], p["revision"])


if __name__ == "__main__":
    unittest.main()
