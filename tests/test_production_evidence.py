"""Track C: read-only v3 evidence (cut / look / sound) for the AI Director.

Real FFmpeg decode and WebRTC VAD on synthetic speech-like tone bursts, real
MediaLibrary caches (transcript via the patched local ASR, real audio-qc).
The v3 store (track A) and path composition (track B) are stubbed at their
frozen interfaces. Silero runs with deterministic stubbed scores so the
optional extra is exercised without model weights.
"""
from __future__ import annotations

from collections import deque
import json
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pausio import evidence_helpers as h
from pausio import production_evidence as pe
from pausio import production_tree_service as service
from pausio.media_library import LibraryError
from pausio.pause_evidence import analyze_pause_evidence, asr_interword_gaps
from pausio.production_contract import ProductionError, not_implemented
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape, multi_output_clips
from pausio.session_access import SessionAccess

FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
SESSION = "shoot"


# ---------------------------------------------------------------- fixtures

def tone_pcm(parts: list[tuple[int, float]]) -> bytes:
    """16 kHz mono s16le from (duration_ms, amplitude) parts: a voiced 180 Hz tone."""
    out = bytearray()
    t = 0
    for duration, amp in parts:
        for _ in range(16 * duration):
            value = amp * math.sin(2 * math.pi * 180 * t / 16000) * (0.6 + 0.4 * math.sin(2 * math.pi * 4 * t / 16000))
            out += struct.pack("<h", int(max(-1.0, min(1.0, value)) * 32767))
            t += 1
    return bytes(out)


def word(text, a, b):
    return {"start_ms": a, "end_ms": b, "text": text}


def stub_scores(pcm: bytes) -> list[float]:
    """Deterministic Silero stand-in: one score per 512 samples from the frame RMS."""
    scores = []
    for i in range(0, len(pcm) - 1023, 1024):
        samples = struct.unpack_from("<512h", pcm, i)
        rms = math.sqrt(sum(s * s for s in samples) / 512) / 32768
        scores.append(0.95 if rms > 0.01 else 0.02)
    return scores


def director(*, session=SESSION, text=True, **extra):
    """Stand-in for the project-scoped Director grant (``SessionAccess`` limiter semantics)."""
    return SimpleNamespace(session=session, text=text, limit=SessionAccess.limit, evidence_reads=deque(), **extra)


class GrantHolder:
    """A weak-referenceable grant without ``evidence_reads`` (module-side queue fallback)."""

    session, text, limit = SESSION, True, staticmethod(SessionAccess.limit)


def node(node_id, stage, payload, status="kept", parent=None):
    """A ``production_tree_store.load_node`` dict (frozen keys)."""
    return {"node_id": node_id, "stage": stage, "parent_id": parent, "derived_from": None, "origin": "director",
            "actor": "mcp", "title": node_id, "summary": "", "rank": 1, "recommended": False, "status": status,
            "status_version": 1, "created_at": 0, "payload": payload, "payload_digest": "0" * 64, "brief_fp": "",
            "takes_fp": "", "answers_request_id": None, "rationale": "", "tradeoffs": "", "limitations": "",
            "metrics": {}}


def ms_fields_are_ints(value, path="$"):
    """Every *_ms field is an integer or null (never a float or a guess)."""
    bad = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key.endswith("_ms") and not (item is None or type(item) is int):
                if not isinstance(item, dict):
                    bad.append(f"{path}.{key}")
            bad += ms_fields_are_ints(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            bad += ms_fields_are_ints(item, f"{path}[{index}]")
    return bad


# Take A (8 s): speech-like bursts; transcript with an unaligned phrase.
BURSTS = "between(t,0.3,1.5)+between(t,2.4,3.6)+between(t,4.8,6.0)+between(t,6.9,7.8)"
SEGMENTS = [
    {"start_ms": 300, "end_ms": 1500, "text": "Prima frase.",
     "words": [word("Prima", 300, 800), word(" frase.", 850, 1500)]},
    {"start_ms": 2400, "end_ms": 3600, "text": "Controlla il file config.json",
     "words": [word("Controlla", 2400, 2900), word(" il", 2950, 3050), word(" file", 3100, 3300),
               word(" config.json", 3350, 3600)]},
    {"start_ms": 4800, "end_ms": 6000, "text": "Costa il 30% in meno"},  # no word clocks: protected whole
    {"start_ms": 6900, "end_ms": 7800, "text": "Fine.", "words": [word("Fine.", 6900, 7800)]},
]
FIXTURE: dict = {}


def setUpModule():
    if not FFMPEG:
        return
    from pausio.media_library import MediaLibrary
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    expr = (f"if({BURSTS},0.3*sin(2*PI*180*t)*(0.55+0.45*sin(2*PI*4*t))+0.1*sin(2*PI*360*t),0)"
            .replace(",", "\\,"))
    a, b, c = root / "a.mp4", root / "b.mp4", root / "c.mp4"
    common = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "1"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=64x112:r=15:d=8",
                    "-f", "lavfi", "-i", f"aevalsrc={expr}:s=48000:d=8", *common, "-c:a", "aac", "-shortest",
                    str(a)], check=True, timeout=60)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=blue:s=64x112:r=15:d=2",
                    *common, str(b)], check=True, timeout=60)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=64x112:r=15:d=3",
                    "-f", "lavfi", "-i", f"aevalsrc={expr}:s=48000:d=3", *common, "-c:a", "aac", "-shortest",
                    str(c)], check=True, timeout=60)
    library = root / "library"
    with MediaLibrary(library) as lib:
        lib.create_session(SESSION, "Shoot")
        A = lib.import_video(SESSION, a)["asset_id"]
        B = lib.import_video(SESSION, b)["asset_id"]
        C = lib.import_video(SESSION, c)["asset_id"]
        duration = next(t for t in lib.list_media(SESSION) if t["asset_id"] == A)["metadata"]["duration_ms"]
        asr = {"schema_version": 1, "source_duration_ms": duration, "provider": "pausio-local",
               "backend": "mlx-whisper", "model": "mlx-community/whisper-large-v3-turbo", "language": "it",
               "text": " ".join(s["text"] for s in SEGMENTS), "segments": SEGMENTS,
               "word_timestamps_available": True, "warnings": []}
        with (patch("pausio.media_library._check_local_runtime"),
              patch("pausio.media_library._local_model_directory", return_value=root / "snapshot"),
              patch("pausio.media_library.transcribe_video_local", return_value=asr)):
            lib.prepare_transcript(SESSION, A)
        lib.prepare_audio_qc(SESSION, A)
    FIXTURE.update(tmp=tmp, root=root, library=library, A=A, B=B, C=C, duration=duration)


def tearDownModule():
    if FIXTURE:
        FIXTURE["tmp"].cleanup()


# ------------------------------------------------------------ pure measures

LOUD, QUIET_WORD = 0.35, 0.0004
# 0–1000 speech, 1000–1800 silence, 1800–2600 speech, 2600–3400 a very quiet
# real word (VAD calls it silence), 3400–4200 speech.
PCM = tone_pcm([(1000, LOUD), (800, 0.0), (800, LOUD), (800, QUIET_WORD), (800, LOUD)])
TRANSCRIPT = {"segments": [{"start_ms": 100, "end_ms": 4100, "text": "Uno due sì tre.",
                            "words": [word("Uno", 100, 900), word(" due", 1900, 2500), word(" sì", 2700, 3100),
                                      word(" tre.", 3500, 4100)]}]}


class MeasureClipTests(unittest.TestCase):
    def overlaps_word(self, c):
        return any(w["start_ms"] < c["end_ms"] and w["end_ms"] > c["start_ms"]
                   for w in TRANSCRIPT["segments"][0]["words"])

    def test_quiet_word_is_protected_and_guarded_time_is_reported_apart(self):
        m = pe.measure_clip(PCM, 0, 4200, 5000, TRANSCRIPT, webrtc=True, silero=False)
        names = [p["profile"] for p in m["profiles"]]
        self.assertEqual(names, ["webrtc:0", "webrtc:1", "webrtc:2", "webrtc:3"])
        for p in m["profiles"]:
            self.assertLessEqual(p["guarded_ms"], p["raw_ms"])
            self.assertEqual(set(p["potential_ms"]), {"natural", "balanced", "dynamic"})
        # WebRTC hears the quiet word as a gap: raw > guarded, the word stays protected.
        level1 = next(p for p in m["profiles"] if p["profile"] == "webrtc:1")
        self.assertGreater(level1["raw_ms"], level1["guarded_ms"])
        self.assertGreaterEqual(level1["protected_count"], 1)
        self.assertIn({"start_ms": 2700, "end_ms": 3100, "kind": "words"}, m["protected"]["spans"])
        for c in m["candidates"]:
            if c["classification"] == "safe":
                self.assertFalse(self.overlaps_word(c), c)
        quiet = next(c for c in m["candidates"] if c["start_ms"] < 3100 and c["end_ms"] > 2700)
        self.assertNotEqual(quiet["classification"], "safe")
        self.assertTrue(quiet["touches_protection"])
        self.assertLess(quiet["unprotected_ms"], quiet["duration_ms"])
        self.assertGreaterEqual(m["disagreements"]["vad_over_protected"], 1)
        pause = next(c for c in m["candidates"] if c["start_ms"] < 1800 and c["end_ms"] > 1000)
        self.assertEqual(pause["classification"], "safe")
        self.assertEqual(pause["guards"]["left_end_ms"], 900)
        self.assertEqual(pause["guards"]["right_start_ms"], 1900)
        self.assertEqual(m["alignment"]["mode"], "word")
        self.assertEqual(m["edges"]["start"]["reason"], "take_boundary")
        self.assertEqual(m["edges"]["end"]["status"], "unknown")  # 4200: no word after it

    def test_without_transcript_nothing_is_safe_or_guarded(self):
        m = pe.measure_clip(PCM, 0, 4200, 5000, None, webrtc=True, silero=False)
        self.assertTrue(m["candidates"])
        for c in m["candidates"]:
            self.assertNotEqual(c["classification"], "safe")
            self.assertIsNone(c["unprotected_ms"])
            self.assertIsNone(c["guards"])
        self.assertTrue(any("no_word_protection" in c["reasons"] for c in m["candidates"]))
        self.assertTrue(all(p["guarded_ms"] is None for p in m["profiles"]))
        self.assertEqual((m["alignment"]["mode"], m["alignment"]["coverage_pct"]), ("unavailable", None))
        self.assertEqual(m["edges"]["end"], {"source_ms": 4200, "status": "unknown", "reason": "no_transcript",
                                             "nearest_word_boundary_ms": None, "inside_word": False})
        self.assertIsNone(m["protected"]["head_free_ms"])

    def test_energy_fallback_is_level_only_never_safe(self):
        m = pe.measure_clip(PCM, 0, 4200, 5000, TRANSCRIPT, webrtc=False, silero=False)
        self.assertEqual([p["profile"] for p in m["profiles"]], ["energy:adaptive"])
        self.assertEqual(m["engines"]["energy"], "fallback")
        self.assertTrue(m["candidates"])
        self.assertTrue(all(c["classification"] != "safe" for c in m["candidates"]))

    def test_silero_thresholds_share_one_pass_and_report_disagreements(self):
        calls = []

        def scores(pcm):
            calls.append(1)
            return stub_scores(pcm)
        with patch("pausio.production_evidence.silero_scores", side_effect=scores):
            m = pe.measure_clip(PCM, 0, 4200, 5000, TRANSCRIPT, webrtc=True, silero=True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(m["engines"]["silero"], "used")
        silero = [p for p in m["profiles"] if p["profile"].startswith("silero:")]
        self.assertEqual([p["profile"] for p in silero], ["silero:35", "silero:50", "silero:65"])
        self.assertTrue(all(p["silero_conflicts"] >= 1 for p in silero))
        review = m["silero_review"]
        self.assertTrue(review["available"] and review["review_only"])
        self.assertGreaterEqual(review["conflicts"], 1)
        for d in review["details"]:
            self.assertTrue(500 <= d["listen"]["duration_ms"] <= 6000)

    def test_silero_runtime_failure_keeps_webrtc(self):
        with patch("pausio.production_evidence.silero_scores", side_effect=ValueError("Invalid VAD output")):
            m = pe.measure_clip(PCM, 0, 4200, 5000, TRANSCRIPT, webrtc=True, silero=True)
        self.assertEqual(m["engines"]["silero"], "failed")
        self.assertTrue(all(p["profile"].startswith("webrtc:") for p in m["profiles"]))


class PauseEvidenceExtensionTests(unittest.TestCase):
    """Additive options of pause_evidence keep the original default behaviour."""

    def test_window_over_whole_take_equals_default(self):
        from pausio.domain import Interval
        vad = {"webrtc": [Interval(1000, 1800), Interval(2600, 3400)]}
        base = analyze_pause_evidence(PCM, duration_ms=4200, transcript=TRANSCRIPT, vad_gaps_by_engine=vad)
        windowed = analyze_pause_evidence(PCM, duration_ms=4200, transcript=TRANSCRIPT, vad_gaps_by_engine=vad,
                                          window=(0, 4200))
        self.assertEqual(base, windowed)

    def test_window_keeps_real_clocks_of_words_crossing_the_edge(self):
        excerpt = PCM[2 * 16 * 2000:]  # pcm starts at source 2000, inside the word " due"
        report = analyze_pause_evidence(excerpt, duration_ms=4200, transcript=TRANSCRIPT, window=(2000, 4200))
        self.assertEqual(report["protection_mode"], "word")  # not degraded to a whole-phrase guard
        for c in report["candidates"]:
            self.assertGreaterEqual(c["start_ms"], 2000)
            self.assertLessEqual(c["end_ms"], 4200)

    def test_strict_asr_gaps_skip_unaligned_speech(self):
        transcript = {"segments": [SEGMENTS[1], SEGMENTS[2], SEGMENTS[3]]}
        loose = asr_interword_gaps(transcript, 8000)
        strict = asr_interword_gaps(transcript, 8000, skip_unaligned=True)
        self.assertIn((3600, 6900), [(g["start_ms"], g["end_ms"]) for g in loose])
        self.assertNotIn((3600, 6900), [(g["start_ms"], g["end_ms"]) for g in strict])


# ------------------------------------------------------------- pure helpers

class HelperTests(unittest.TestCase):
    def test_output_map_matches_the_v11_reducer(self):
        clips = [{"asset_id": "a" * 64, "start_ms": 100, "end_ms": 1433, "speed_pct": 125},
                 {"asset_id": "b" * 64, "start_ms": 0, "end_ms": 999},
                 {"asset_id": "a" * 64, "start_ms": 2000, "end_ms": 3001, "speed_pct": 80}]
        tape = ProjectTape(MULTI_SOURCE_MEDIA)
        for i, c in enumerate(clips):
            cid = f"{i + 1:032x}"
            tape = tape.append("clip.add", {"clip_id": cid, "start_ms": c["start_ms"], "end_ms": c["end_ms"],
                                            "source": {"filename": "t.mp4", "sha256": c["asset_id"],
                                                       "duration_ms": 9000, "has_audio": True}})
            if "speed_pct" in c:
                tape = tape.append("clip.speed.set", {"clip_id": cid, "speed_pct": c["speed_pct"]})
        rows = h.output_map(clips)
        reducer = multi_output_clips(tape)
        self.assertEqual([(r["output_start_ms"], r["output_end_ms"]) for r in rows],
                         [(r["output_start_ms"], r["output_end_ms"]) for r in reducer])
        from pausio.project_commands import output_time
        self.assertEqual(h.to_output(rows[0], 1000), output_time(reducer[0], 1000))
        self.assertEqual([j["to_index"] for j in h.joins(rows)], [1, 2])

    def test_phrase_cues_keep_real_clocks_and_flag_partial_text(self):
        phrases = h.phrases({"segments": SEGMENTS}, 8000)
        rows = h.output_map([{"asset_id": "a", "start_ms": 1000, "end_ms": 3200},
                             {"asset_id": "a", "start_ms": 5000, "end_ms": 7900}])
        cues = h.phrase_cues(rows, {"a": phrases})
        first = cues[0]  # "file" (3100–3300) crosses the clip end at 3200: only whole words stay
        self.assertEqual((first["source_start_ms"], first["source_end_ms"], first["partial"]), (2400, 3050, True))
        self.assertEqual((first["text"], first["words"]), ("Controlla il", 2))
        unaligned = next(c for c in cues if not c["aligned"])
        self.assertEqual((unaligned["source_start_ms"], unaligned["partial"], unaligned["text"]), (5000, True, None))
        last = cues[-1]
        self.assertEqual((last["text"], last["partial"], last["output_start_ms"]), ("Fine.", False, 2200 + 1900))

    def test_literal_moments_reuse_planner_rules(self):
        cues = [{"text": "Apri il file config.json", "output_start_ms": 0, "output_end_ms": 900},
                {"text": "Il 30% degli utenti", "output_start_ms": 1000, "output_end_ms": 2000},
                {"text": "Verifica i permessi", "output_start_ms": 2000, "output_end_ms": 3000},
                {"text": "Niente di speciale", "output_start_ms": 3000, "output_end_ms": 4000},
                {"text": "Il 40% troppo breve", "output_start_ms": 4000, "output_end_ms": 4300}]
        moments = h.literal_moments(cues)
        self.assertEqual([(m["kind"], m["quote"]) for m in moments],
                         [("code", "config.json"), ("stat", "Il 30% degli utenti"), ("tip", "Verifica i permessi")])

    def test_motion_points_follow_visual_fx_rules(self):
        rows = h.output_map([{"asset_id": "a", "start_ms": 0, "end_ms": 1000},
                             {"asset_id": "a", "start_ms": 1500, "end_ms": 2600},       # join, 1100 ms
                             {"asset_id": "a", "start_ms": 2600, "end_ms": 6000},       # continuous: no join
                             {"asset_id": "b", "start_ms": 0, "end_ms": 1500}])         # take change
        points = h.motion_points(rows, {"a": [{"start_ms": 3400, "end_ms": 4000, "words": (), "text": ""}]})
        joins = [p for p in points if p["kind"] == "cut_join"]
        self.assertEqual([p["clip_index"] for p in joins], [1, 3])
        self.assertEqual(joins[0]["eligible"], ["educativo", "dinamico"])
        self.assertEqual(joins[1]["eligible"], ["naturale", "educativo", "dinamico"])
        push = next(p for p in points if p["kind"] == "phrase_start")
        # 3400 ms continuous clip: too short for naturale's 2600 ms push (+900 ms margin).
        self.assertEqual((push["source_ms"], push["eligible"]), (3400, ["educativo", "dinamico"]))

    def test_merge_listening_caps_merges_and_keeps_priority(self):
        items = [{"asset_id": "a", "start_ms": 1000, "end_ms": 2400, "reason": "edge_clipped", "ref": "e1"},
                 {"asset_id": "b", "start_ms": 0, "end_ms": 1400, "reason": "edge_tight", "ref": "e2"},
                 {"asset_id": "a", "start_ms": 2000, "end_ms": 3000, "reason": "uncertain_pause", "ref": "p1"},
                 {"asset_id": "a", "start_ms": 2900, "end_ms": 8000, "reason": "uncertain_pause", "ref": "p2"}]
        out = h.merge_listening(items, 2)
        self.assertEqual(len(out), 2)
        self.assertEqual((out[0]["start_ms"], out[0]["duration_ms"], out[0]["reasons"]),
                         (1000, 2000, ["edge_clipped", "uncertain_pause"]))
        self.assertEqual(out[1]["asset_id"], "b")
        self.assertTrue(all(w["clock"] == "source" for w in out))

    def test_alignment_coverage_semantics(self):
        phrases = h.phrases({"segments": SEGMENTS}, 8000)
        self.assertEqual(h.alignment_coverage(0, 1000, None), (None, []))
        self.assertEqual(h.alignment_coverage(4500, 6500, phrases), (40.0, [(4800, 6000)]))
        unaligned = h.phrases({"segments": [SEGMENTS[2]]}, 8000)
        self.assertEqual(h.alignment_coverage(4500, 6500, unaligned)[0], 0.0)

    def test_clean_text_drops_controls_and_bounds(self):
        self.assertEqual(h.clean_text("a\u0000b\nc  d"), "a b c d")
        self.assertEqual(len(h.clean_text("x" * 1000)), h.MAX_TEXT_CHARS)
        self.assertIsNone(h.clean_text(42))


# ---------------------------------------------------------------- service

@unittest.skipUnless(FFMPEG, "FFmpeg required")
class EvidenceServiceTests(unittest.TestCase):
    def setUp(self):
        from pausio.studio_library import SessionStudio
        self.A, self.B, self.C = FIXTURE["A"], FIXTURE["B"], FIXTURE["C"]
        self.studio = SessionStudio(FIXTURE["library"])
        self.story = node("s1", "story", {"clips": [
            {"asset_id": self.A, "start_ms": 200, "end_ms": 3500, "reason": "apertura"},   # ends inside config.json
            {"asset_id": self.B, "start_ms": 0, "end_ms": 2000, "reason": "b-roll muto"},
            {"asset_id": self.A, "start_ms": 4500, "end_ms": 7950, "reason": "chiusura"}]})
        self.cut_clips = [{"asset_id": self.A, "start_ms": 250, "end_ms": 1560},
                          {"asset_id": self.A, "start_ms": 2340, "end_ms": 3700},
                          {"asset_id": self.B, "start_ms": 0, "end_ms": 1000},
                          {"asset_id": self.A, "start_ms": 4700, "end_ms": 6100},
                          {"asset_id": self.A, "start_ms": 6850, "end_ms": 7900, "speed_pct": 125}]
        self.cut = node("c1", "cut", {"clips": self.cut_clips}, parent="s1")
        from pausio.production_render import _clip_id
        from pausio.scene_templates import TEMPLATES
        self.segment = _clip_id(self.A, 2340, 3700, 0)  # track B's deterministic clip id
        self.look = node("l1", "look", {
            "direction": {"id": "d", "label": "Sobrio"}, "style_profile": None,
            "commands": [
                {"type": "caption.sources.set", "payload": {"style": "social", "sources": [{"sha256": self.A, "cues": [
                    {"id": "a" * 32, "start_ms": 300, "end_ms": 1500, "text": "Prima frase."},
                    {"id": "b" * 32, "start_ms": 2400, "end_ms": 3600, "text": "Controlla il file config.json"}]}]}},
                {"type": "graphic.overlay.add", "payload": {"graphic": {
                    "id": "c" * 32, "segment_id": self.segment, "start_ms": 2400, "end_ms": 3600,
                    "text": "config.json", "kind": "code", "animation": "slide", "x_pct": 50, "y_pct": 12,
                    "font_size": 56, "color": "#FFFFFF"}}},
                {"type": "scene.template.add", "payload": {"scene": {
                    "id": "d" * 32, "start_ms": 3000, "duration_ms": 2500, "template": "stat_reveal",
                    "accent": "mint",
                    "content": {f["key"]: f["default"] for f in TEMPLATES["stat_reveal"]["fields"]}}}}],
            "visual_beats": [{"output_start_ms": 1200, "duration_ms": 900, "kind": "hook",
                              "label": "Apertura forte", "reason": "aggancio"}]},
            status="proposed", parent="c1")
        self.paths = {"s1": [self.story], "c1": [self.story, self.cut], "l1": [self.story, self.cut, self.look]}

        def load_path(db, session, node_id):
            if session != SESSION or node_id not in self.paths:
                raise ProductionError("not_found", "Proposta non trovata.")
            return [dict(n) for n in self.paths[node_id]]
        self.store = patch("pausio.production_tree_store.load_path", side_effect=load_path)
        self.store.start()

    def tearDown(self):
        self.store.stop()
        self.studio.close()

    def call(self, node_id, kind, access=None, **extra):
        return pe.get_evidence(self.studio, {"session": SESSION, "node_id": node_id, "kind": kind, **extra}, access)

    @staticmethod
    def compose_unavailable():
        """Defensive path: track B's composition missing (``not_implemented``)."""
        return patch("pausio.production_render.compose_tape",
                     side_effect=lambda *a: (_ for _ in ()).throw(not_implemented("compose_tape")))

    def tape(self):
        """Hand-built composition whose cut stage already carries captions (not
        reachable through v3 payloads today): exercises the caption-moments branch."""
        meta = {self.A: (FIXTURE["duration"], True), self.B: (2000, False)}
        tape = ProjectTape(MULTI_SOURCE_MEDIA)
        for i, c in enumerate(self.cut_clips):
            cid = f"{i + 1:032x}"
            duration, audio = meta[c["asset_id"]]
            tape = tape.append("clip.add", {"clip_id": cid, "start_ms": c["start_ms"], "end_ms": c["end_ms"],
                                            "source": {"filename": "take.mp4", "sha256": c["asset_id"],
                                                       "duration_ms": duration, "has_audio": audio}})
            if "speed_pct" in c:
                tape = tape.append("clip.speed.set", {"clip_id": cid, "speed_pct": c["speed_pct"]})
        return tape.append("caption.sources.set", {"style": "social", "sources": [{"sha256": self.A, "cues": [
            {"id": "a" * 32, "start_ms": 300, "end_ms": 1500, "text": "Prima frase."},
            {"id": "b" * 32, "start_ms": 2400, "end_ms": 3600, "text": "Controlla il file config.json"}]}]})

    # ---------------------------------------------------------------- cut

    def test_cut_evidence_on_a_story(self):
        # Deterministic WebRTC-only expectations; Silero is covered separately.
        self.enterContext(patch.object(pe, "_silero_available", lambda: False))
        out = self.call("s1", "cut")
        self.assertEqual((out["kind"], out["node_stage"], out["for_stage"]), ("cut", "story", "cut"))
        self.assertTrue(out["review_only"] and out["text_included"] and out["parent_kept"])
        self.assertEqual(out["status"], "complete")
        self.assertEqual(out["engines"]["webrtc"], "used")
        self.assertEqual([c["status"] for c in out["clips"]], ["analyzed", "no_audio", "analyzed"])
        first, _, last = out["clips"]
        end = next(e for e in first["edges"] if e["edge"] == "end")
        self.assertEqual((end["source_ms"], end["output_ms"], end["status"], end["inside_word"]),
                         (3500, 3300, "clipped", True))
        self.assertEqual(first["alignment"]["mode"], "word")
        self.assertEqual(last["alignment"]["mode"], "mixed")
        self.assertLess(last["alignment"]["coverage_pct"], 100)
        self.assertIn({"start_ms": 4800, "end_ms": 6000, "kind": "unaligned"}, last["protected"]["spans"])
        # Never a safe pause over protected speech; the two real pauses are found.
        spans = [(s["start_ms"], s["end_ms"], c["asset_id"]) for c in out["clips"]
                 for s in c.get("protected", {}).get("spans", ())]
        safe = [c for c in out["candidates"] if c["classification"] == "safe"]
        for c in safe:
            self.assertFalse(any(x < c["end_ms"] and y > c["start_ms"] for x, y, _ in spans), c)
        pause = next(c for c in safe if c["clip_index"] == 0)
        self.assertEqual((pause["start_ms"], pause["end_ms"], pause["output_start_ms"]), (1500, 2400, 1300))
        self.assertEqual(set(pause["profiles"]), {"webrtc:0", "webrtc:1", "webrtc:2", "webrtc:3"})
        self.assertEqual((pause["left_word"], pause["right_word"]), ("frase.", "Controlla"))
        self.assertTrue(any(c["clip_index"] == 2 and 6000 <= c["start_ms"] < 6900 for c in safe))
        # The ASR gap spanning the unaligned phrase must not swallow that pause.
        self.assertFalse(any(c["start_ms"] < 4800 and c["end_ms"] > 6000 for c in out["candidates"]))
        totals = {p["profile"]: p for p in out["totals"]["profiles"]}
        self.assertEqual(set(totals), {"webrtc:0", "webrtc:1", "webrtc:2", "webrtc:3"})
        for p in totals.values():
            self.assertLessEqual(p["guarded_ms"], p["raw_ms"])
            self.assertEqual(p["clips"], 2)
        self.assertEqual(out["totals"]["edges"]["clipped"], 1)
        windows = out["listening_windows"]
        self.assertTrue(1 <= len(windows) <= pe.MAX_LISTEN)
        self.assertIn("edge_clipped", windows[0]["reasons"])
        for w in windows:
            self.assertEqual(w["clock"], "source")
            self.assertTrue(500 <= w["duration_ms"] <= 6000)
            self.assertLessEqual(w["start_ms"] + w["duration_ms"], FIXTURE["duration"])
        if not pe._silero_available():
            self.assertEqual(out["engines"]["silero"], "not_installed")
            self.assertIn("silero_not_installed", [u["code"] for u in out["unavailable"]])
        self.assertEqual(ms_fields_are_ints(out), [])
        raw = json.dumps(out)
        self.assertNotIn(str(FIXTURE["root"]), raw)
        self.assertLess(len(raw.encode()), pe.MAX_RESPONSE_BYTES)
        for banned in ("clip.split", '"parts"', '"commands"', '"kept"'):  # evidence, never a cut list
            self.assertNotIn(banned, raw.replace('"node_status": "kept"', ""))

    def test_cut_evidence_is_deterministic_and_cached(self):
        first = self.call("s1", "cut")
        with patch("pausio.production_evidence.decode", side_effect=AssertionError("decoded again")):
            again = self.call("s1", "cut")
        self.assertEqual(first, again)

    def test_service_facade_delegates(self):
        args = {"session": SESSION, "node_id": "s1", "kind": "cut"}
        self.assertEqual(service.get_evidence(self.studio, dict(args)), self.call("s1", "cut"))

    def test_budget_defers_instead_of_blocking(self):
        with patch.object(pe, "MAX_FRESH_AUDIO_MS", 4000):
            partial = self.call("s1", "cut")
            self.assertEqual(partial["status"], "partial")
            self.assertEqual([c["status"] for c in partial["clips"]], ["analyzed", "no_audio", "pending"])
            pending = {p["code"]: p for p in partial["pending"]}
            self.assertEqual(pending["analysis_budget"]["clip_indexes"], [2])
            complete = self.call("s1", "cut")  # clip 0 now comes from the cache
        self.assertEqual(complete["status"], "complete")
        self.assertEqual(complete, self.call("s1", "cut"))

    def test_silero_budget_and_disagreements(self):
        with (patch.object(pe, "_silero_available", return_value=True),
              patch.object(pe, "MAX_FRESH_SILERO_MS", 3400),
              patch("pausio.production_evidence.silero_scores", side_effect=stub_scores)):
            partial = self.call("s1", "cut")
            self.assertEqual(partial["engines"]["silero"], "partial")
            self.assertEqual([c["status"] for c in partial["clips"]], ["analyzed", "no_audio", "partial"])
            self.assertEqual({p["code"]: p for p in partial["pending"]}["silero_budget"]["clip_indexes"], [2])
            full = self.call("s1", "cut")
        self.assertEqual(full["status"], "complete")
        self.assertEqual(full["engines"]["silero"], "used")
        profiles = [p["profile"] for p in full["totals"]["profiles"]]
        self.assertEqual(profiles[-3:], ["silero:35", "silero:50", "silero:65"])
        for clip in (full["clips"][0], full["clips"][2]):
            self.assertEqual(clip["disagreements"]["silero"]["level"], 50)
        for d in full["disagreements"]:
            self.assertEqual(d["level"], 50)
            self.assertIn(d["clip_index"], (0, 2))

    def test_missing_transcript_and_missing_take(self):
        self.paths["s2"] = [node("s2", "story", {"clips": [
            {"asset_id": self.C, "start_ms": 100, "end_ms": 2900, "reason": "senza trascrizione"},
            {"asset_id": "f" * 64, "start_ms": 0, "end_ms": 1000, "reason": "take rimosso"}]})]
        out = self.call("s2", "cut")
        self.assertEqual(out["status"], "partial")
        pending = {p["code"]: p for p in out["pending"]}
        self.assertEqual((pending["transcript_missing"]["asset_ids"], pending["transcript_missing"]["action"]),
                         ([self.C], "pausio_prepare_takes"))
        clip, gone = out["clips"]
        self.assertEqual((clip["status"], clip["alignment"]["mode"]), ("analyzed", "unavailable"))
        self.assertTrue(all(c["classification"] != "safe" for c in out["candidates"]))
        self.assertTrue(all(p["guarded_ms"] is None for p in out["totals"]["profiles"]))
        self.assertEqual((gone["status"], gone["reason"]), ("unavailable", "take_missing"))
        self.assertIn("take_missing", [u["code"] for u in out["unavailable"]])

    def test_text_is_withheld_without_the_text_grant(self):
        access = director(text=False)
        cut = self.call("s1", "cut", access)
        look = self.call("c1", "look", access)
        sound = self.call("l1", "sound", access)
        for out in (cut, look, sound):
            self.assertFalse(out["text_included"])
            raw = json.dumps(out)
            for secret in ("Prima", "frase", "Controlla", "config.json", "Costa", "Apertura forte"):
                self.assertNotIn(secret, raw)
        # Word clocks still protect the cut server-side, and literal moments keep their kind.
        self.assertIn({"start_ms": 2400, "end_ms": 2900, "kind": "words"}, cut["clips"][0]["protected"]["spans"])
        self.assertEqual(cut["clips"][0]["edges"][1]["status"], "clipped")
        self.assertTrue(all("left_word" not in c for c in cut["candidates"]))
        self.assertIn("code", [m["kind"] for m in look["moments"]["items"]])
        self.assertTrue(all("quote" not in m for m in look["moments"]["items"]))
        self.assertTrue(all("text" not in p for p in look["phrases"]["items"]))

    # ---------------------------------------------------------- contract

    def test_arguments_stage_order_and_scope(self):
        def code(args, access=None):
            with self.assertRaises(ProductionError) as ctx:
                pe.get_evidence(self.studio, args, access)
            return ctx.exception.code

        base = {"session": SESSION, "node_id": "s1", "kind": "cut"}
        self.assertEqual(code({**base, "preset": "natural"}), "invalid_argument")
        self.assertEqual(code({"session": SESSION, "node_id": "s1"}), "invalid_argument")
        self.assertEqual(code({**base, "kind": "music"}), "invalid_argument")
        self.assertEqual(code({**base, "kind": ["cut"]}), "invalid_argument")
        self.assertEqual(code({**base, "node_id": ""}), "invalid_argument")
        self.assertEqual(code([base]), "invalid_argument")
        for node_id, kind in (("s1", "look"), ("s1", "sound"), ("c1", "cut"), ("c1", "sound"),
                              ("l1", "cut"), ("l1", "look")):
            self.assertEqual(code({**base, "node_id": node_id, "kind": kind}), "stage_order", (node_id, kind))
        self.assertEqual(code({**base, "node_id": "missing"}), "not_found")
        self.assertEqual(code({**base, "session": "nope"}), "not_found")
        other = director(session="other")
        self.assertEqual(code(base, other), "forbidden")

        def deny(asset):
            raise LibraryError("Take non autorizzato.")
        denied = director(check=deny)
        self.assertEqual(code(base, denied), "forbidden")
        with self.assertRaises(ProductionError) as ctx:
            pe.get_evidence(self.studio, {**base, "kind": "look"})
        self.assertIn("cut", ctx.exception.details[0]["message"])

    def test_director_reads_are_rate_limited_but_studio_is_not(self):
        access = director()
        args = {"session": SESSION, "node_id": "s1", "kind": "look"}  # cheap: fails after the limiter
        for _ in range(pe.RATE_PER_MINUTE):
            with self.assertRaises(ProductionError) as ctx:
                pe.get_evidence(self.studio, dict(args), access)
            self.assertEqual(ctx.exception.code, "stage_order")
        with self.assertRaises(ProductionError) as ctx:
            pe.get_evidence(self.studio, dict(args), access)
        self.assertEqual(ctx.exception.code, "rate_limited")
        self.assertEqual(len(access.evidence_reads), pe.RATE_PER_MINUTE)
        for _ in range(pe.RATE_PER_MINUTE + 1):
            with self.assertRaises(ProductionError) as ctx:
                pe.get_evidence(self.studio, dict(args))
            self.assertEqual(ctx.exception.code, "stage_order")
        # A grant without its own queue gets a per-grant queue, not the exhausted one above.
        holder = GrantHolder()
        with self.assertRaises(ProductionError) as ctx:
            pe.get_evidence(self.studio, dict(args), holder)
        self.assertEqual(ctx.exception.code, "stage_order")

    def test_evidence_never_writes(self):
        def snapshot():
            return sorted((str(p.relative_to(FIXTURE["library"])), p.stat().st_size, p.stat().st_mtime_ns)
                          for p in FIXTURE["library"].rglob("*")
                          if p.is_file() and not p.name.endswith(("-wal", "-shm", "-journal")))
        before = snapshot()
        self.call("s1", "cut")
        self.call("c1", "look")
        self.call("l1", "sound")
        self.assertEqual(before, snapshot())

    # ------------------------------------------------------------- look

    def test_look_evidence_without_composition(self):
        with self.compose_unavailable():
            out = self.call("c1", "look")
        self.assertEqual(out["composition"]["reason"], "composition_unavailable")
        self.assertIn("composition_unavailable", [u["code"] for u in out["unavailable"]])
        timeline = out["timeline"]
        self.assertEqual(timeline["clock_source"], "payload")
        self.assertNotIn("outro_tail_ms", timeline)
        self.assertEqual(timeline["duration_ms"], h.output_map(self.cut_clips)[-1]["output_end_ms"])
        self.assertEqual([j["output_ms"] for j in timeline["joins"]], [1310, 2670, 3670, 5070])
        self.assertIsNone(out["motion"]["suggestions"])
        self.assertIsNone(out["layout"]["occupied"])
        self.assertEqual(out["captions"]["status"], "unavailable")
        self.assertTrue(out["phrases"]["items"] and out["moments"]["items"])

    def test_look_evidence_on_a_composed_cut(self):
        from pausio.production_render import _clip_id, compose_tape
        out = self.call("c1", "look")  # real track B composition
        with self.studio.library() as lib:
            _, digest = compose_tape(self.studio, lib, SESSION, self.paths["c1"])
        self.assertEqual(out["composition"], {"status": "composed", "digest": digest})
        timeline = out["timeline"]
        self.assertEqual((timeline["clock_source"], timeline["outro_tail_ms"]), ("composed", 0))
        self.assertEqual([c["clip_id"] for c in timeline["clips"]],
                         [_clip_id(c["asset_id"], c["start_ms"], c["end_ms"], 0) for c in self.cut_clips])
        self.assertEqual(timeline["duration_ms"], h.output_map(self.cut_clips)[-1]["output_end_ms"])
        self.assertEqual([j["output_ms"] for j in timeline["joins"]], [1310, 2670, 3670, 5070])
        self.assertEqual([p["text"] for p in out["phrases"]["items"]],
                         ["Prima frase.", "Controlla il file config.json", "Costa il 30% in meno", "Fine."])
        last = out["phrases"]["items"][-1]  # speed 125: 900 ms of source -> 720 ms of output
        self.assertEqual((last["output_start_ms"], last["output_end_ms"]), (5110, 5830))
        self.assertEqual(out["captions"]["status"], "none")  # captions are authored at the look stage
        self.assertEqual(out["moments"]["text_source"], "asr_transcript")
        kinds = {m["kind"]: m for m in out["moments"]["items"]}
        self.assertEqual((kinds["code"]["quote"], kinds["code"]["clip_id"]), ("config.json", self.segment))
        self.assertEqual((kinds["stat"]["output_start_ms"], kinds["stat"]["source_ms"]), (3770, 4800))
        joins = [p for p in out["motion"]["points"] if p["kind"] == "cut_join"]
        self.assertEqual([p["clip_index"] for p in joins], [1, 2, 3, 4])
        self.assertEqual(set(out["motion"]["rules"]), {"naturale", "educativo", "dinamico"})
        suggestions = out["motion"]["suggestions"]
        self.assertEqual(set(suggestions), {"naturale", "educativo", "dinamico"})
        segments = {c["clip_id"] for c in timeline["clips"]}
        for plan in suggestions.values():
            self.assertTrue(plan["advisory"])
            for c in plan["candidates"]:
                self.assertEqual(c["command"]["type"], "video.transform.add")
                self.assertIn(c["command"]["payload"]["effect"]["segment_id"], segments)
        self.assertEqual(out["face"]["status"], "unavailable")
        self.assertEqual(out["layout"]["canvas"], [1080, 1920])
        self.assertIn("safe_bottom", out["layout"]["safe_areas"])
        self.assertEqual((out["layout"]["occupied"], out["layout"]["occupied_omitted"]), ([], 0))
        self.assertEqual((out["status"], out["pending"], out["unavailable"]), ("complete", [], []))
        self.assertEqual(ms_fields_are_ints(out), [])

    def test_look_moments_prefer_composed_captions(self):
        with patch("pausio.production_render.compose_tape",
                   side_effect=lambda studio, lib, session, path: (self.tape(), "d" * 64)):
            out = self.call("c1", "look")
        self.assertEqual(out["captions"]["status"], "composed")
        self.assertEqual([c["id"] for c in out["captions"]["items"]], ["a" * 32, "b" * 32])
        self.assertEqual(out["moments"]["text_source"], "captions")
        code = next(m for m in out["moments"]["items"] if m["kind"] == "code")
        self.assertEqual((code["clip_id"], code["source_ms"]), (f"{2:032x}", 2400))
        self.assertEqual({o["kind"] for o in out["layout"]["occupied"]}, {"caption"})

    def test_composition_errors_degrade_explicitly(self):
        with patch("pausio.production_render.compose_tape",
                   side_effect=ProductionError("validation", "Comandi non validi.")):
            out = self.call("c1", "look")
        self.assertEqual(out["composition"], {"status": "unavailable", "reason": "composition_failed",
                                              "detail": "validation"})
        self.assertTrue(out["phrases"]["items"])
        # A look whose commands the reducer refuses degrades the same way, through real track B.
        broken = node("l2", "look", {"commands": [{"type": "graphic.overlay.add", "payload": {"graphic": {}}}]},
                      parent="c1")
        self.paths["l2"] = [self.story, self.cut, broken]
        out = self.call("l2", "sound")
        self.assertEqual((out["composition"]["reason"], out["composition"]["detail"]),
                         ("composition_failed", "validation"))
        self.assertEqual(out["placement_plan"]["status"], "unavailable")

    # ------------------------------------------------------------ sound

    def test_sound_evidence_without_composition(self):
        with self.compose_unavailable():
            out = self.call("l1", "sound")
        self.assertFalse(out["parent_kept"])
        self.assertEqual(out["placement_plan"], {"status": "unavailable", "reason": "composition_unavailable"})
        kinds = [e["kind"] for e in out["events"]]
        self.assertEqual(kinds.count("join"), 4)
        self.assertEqual(kinds.count("speech_phrase"), 4)
        self.assertNotIn("visual", kinds)
        beat = next(e for e in out["events"] if e["kind"] == "visual_beat")
        self.assertEqual((beat["output_ms"], beat["label"]), (1200, "Apertura forte"))
        self.assertEqual(ms_fields_are_ints(out), [])

    def test_sound_evidence_on_a_composed_look(self):
        out = self.call("l1", "sound")  # real track B composition of story -> cut -> look
        self.assertEqual(out["composition"]["status"], "composed")
        self.assertEqual(out["captions"]["status"], "composed")
        visual = [e for e in out["events"] if e["kind"] == "visual"]
        # Graphic on clip 2 at source 2400 -> output 1310 + 60; the scene is already on the output clock.
        self.assertEqual([(e["output_ms"], e["slot"], e["label"]) for e in visual],
                         [(1370, "U08", "code"), (3000, "U07", "stat_reveal")])
        kinds = [e["kind"] for e in out["events"]]
        self.assertEqual((kinds.count("caption_cue"), kinds.count("join"), kinds.count("speech_phrase")), (2, 4, 0))
        self.assertEqual([e["output_ms"] for e in out["events"]], sorted(e["output_ms"] for e in out["events"]))
        takes = {t["asset_id"]: t for t in out["speech"]["takes"]}
        self.assertEqual(takes[self.A]["status"], "measured")
        self.assertIsInstance(takes[self.A]["integrated_lufs"], float)
        self.assertEqual(takes[self.B]["status"], "no_audio")
        for q in out["speech"]["output_quiet"]["items"]:
            self.assertGreaterEqual(q["output_end_ms"] - q["output_start_ms"], pe.MIN_QUIET_MS)
        plan = out["placement_plan"]
        self.assertEqual((plan["status"], plan["settings"], plan["clock"]), ("available", "brand_defaults", "output"))
        self.assertTrue(plan["advisory"])
        for key in ("hook_ms", "cues", "skipped", "missing", "commands"):
            self.assertIn(key, plan)
        self.assertLessEqual(len(plan["commands"]), 24)
        # Without the synced brand library nothing is placed and the plan says so.
        self.assertTrue({s["slot"] for s in plan["skipped"]} >= {"U07", "U08"})
        self.assertEqual(ms_fields_are_ints(out), [])


@unittest.skipUnless(FFMPEG, "FFmpeg required")
class EvidenceMcpTests(unittest.TestCase):
    """Real project-scoped grant and track D dispatcher (``pausio_get_evidence``) to this service."""

    def setUp(self):
        from pausio.studio_library import SessionStudio
        self.studio = SessionStudio(FIXTURE["library"])
        self.access = SessionAccess()
        self.access.grant(self.studio, {"session": SESSION, "assets": [FIXTURE["A"], FIXTURE["B"], FIXTURE["C"]],
                                        "text": True, "prepare": True, "director": "full", "project": True})
        story = node("s1", "story", {"clips": [{"asset_id": FIXTURE["A"], "start_ms": 200, "end_ms": 3500,
                                                "reason": "apertura"}]})
        self.store = patch("pausio.production_tree_store.load_path", return_value=[story])
        self.store.start()

    def tearDown(self):
        self.store.stop()
        self.studio.close()

    def tool(self, **args):
        return self.access.handle(self.studio, {"operation": "pausio_get_evidence",
                                                "arguments": {"scope": self.access.scope, **args}})

    def test_director_tool_reaches_the_evidence_service(self):
        with self.studio.lock:  # the MCP route dispatches under the Studio lock
            out = self.tool(node_id="s1", kind="cut")
        self.assertNotIn("tool_error", out)
        self.assertEqual((out["kind"], out["session"], out["text_included"]), ("cut", SESSION, True))
        self.assertEqual(out["clips"][0]["edges"][1]["status"], "clipped")
        self.assertEqual(self.tool(node_id="s1", kind="look")["tool_error"]["code"], "stage_order")
        self.assertEqual(self.tool(node_id="s1", kind="cut", preset="x")["tool_error"]["code"], "invalid_argument")
        self.access.text = False  # same grant object, text withheld
        blind = self.tool(node_id="s1", kind="cut")
        self.assertFalse(blind["text_included"])
        self.assertNotIn("frase", json.dumps(blind))


@unittest.skipUnless(FFMPEG, "FFmpeg required")
class EvidenceHttpTests(unittest.TestCase):
    """The frozen ``POST /api/v3/evidence`` route reaches this service and maps its errors."""

    def setUp(self):
        import threading
        from pausio.studio import StudioWorkspace, create_server
        story = node("s1", "story", {"clips": [{"asset_id": FIXTURE["A"], "start_ms": 200, "end_ms": 3500,
                                                "reason": "apertura"}]})
        self.store = patch("pausio.production_tree_store.load_path", return_value=[story])
        self.store.start()
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=FIXTURE["library"])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace.close()
        self.store.stop()

    def post(self, body):
        import http.client
        port = self.server.server_port
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        conn.request("POST", "/api/v3/evidence", body=json.dumps(body).encode(),
                     headers={"Host": f"127.0.0.1:{port}", "Content-Type": "application/json",
                              "X-Pausio-Client": "studio", "Origin": f"http://127.0.0.1:{port}"})
        response = conn.getresponse()
        status, payload = response.status, json.loads(response.read())
        conn.close()
        return status, payload

    def test_route_serves_evidence_and_structured_errors(self):
        status, body = self.post({"session": SESSION, "node_id": "s1", "kind": "cut"})
        self.assertEqual((status, body["kind"], body["clips"][0]["status"]), (200, "cut", "analyzed"))
        status, body = self.post({"session": SESSION, "node_id": "s1", "kind": "sound"})
        self.assertEqual((status, body["code"]), (400, "stage_order"))
        status, body = self.post({"session": SESSION, "node_id": "s1", "kind": "cut", "extra": 1})
        self.assertEqual((status, body["code"]), (400, "invalid_argument"))


class BoundTests(unittest.TestCase):
    def candidate(self, i, classification):
        return {"id": f"0:{i}", "clip_index": 0, "start_ms": i * 1000, "duration_ms": 400 + i,
                "classification": classification, "note": "x" * 2000}

    def test_oversized_results_are_trimmed_by_priority_and_flagged(self):
        candidates = [self.candidate(i, ("risky", "safe", "uncertain")[i % 3]) for i in range(300)]
        out = pe._bound({"candidates": candidates, "candidates_omitted": 0, "clips": []})
        self.assertTrue(out["truncated"])
        self.assertLessEqual(h.json_size(out), pe.MAX_RESPONSE_BYTES)
        kept = out["candidates"]
        self.assertEqual(out["candidates_omitted"], 300 - len(kept))
        self.assertNotIn("risky", {c["classification"] for c in kept})  # lowest priority goes first
        self.assertEqual(kept, sorted(kept, key=lambda c: c["start_ms"]))  # story order preserved

    def test_candidate_byte_budget_keeps_safe_pauses_first(self):
        candidates = [self.candidate(i, ("risky", "safe")[i % 2]) for i in range(60)]
        kept = pe._by_priority(candidates, 200, 30 * 1024)
        self.assertTrue(kept)
        self.assertEqual({c["classification"] for c in kept}, {"safe"})
        self.assertLessEqual(sum(h.json_size(c) for c in kept), 30 * 1024)


if __name__ == "__main__":
    unittest.main()


class SileroInstalledEvidence(unittest.TestCase):
    """When the optional Silero extra is installed, its profiles must appear
    and keep the guarded/raw invariant. Skipped otherwise (no download)."""

    def test_profile_order_lists_all_silero_thresholds(self):
        self.assertTrue({"silero:35", "silero:50", "silero:65"} <= set(pe.PROFILE_ORDER))

    @unittest.skipUnless(pe._silero_available(), "silero-vad-lite not installed")
    def test_silero_scores_run_on_real_audio(self):
        from pausio.speech_trials import silero_scores
        rate = 16000
        samples = [int(8000 * math.sin(2 * math.pi * 220 * n / rate)) if (n // 8000) % 2 == 0 else 0
                   for n in range(rate * 2)]
        pcm = struct.pack(f"<{len(samples)}h", *samples)
        scores = silero_scores(pcm)
        self.assertTrue(scores)
        self.assertTrue(all(0.0 <= float(x) <= 1.0 for x in scores))

