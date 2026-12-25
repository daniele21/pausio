"""Unit tests for read-only multi-evidence pause discovery and diagnostics."""
from __future__ import annotations

import math
import struct
import unittest

from pausio.domain import Interval
from pausio.pause_evidence import (
    analyze_pause_evidence,
    asr_interword_gaps,
    energy_profile,
)


def _pcm_segments(segments: list[tuple[int, float]], sample_rate: int = 16000) -> bytes:
    """Build synthetic 16 kHz mono s16le PCM from (duration_ms, amplitude_0_to_1)."""
    chunks = bytearray()
    for dur_ms, amp in segments:
        count = (sample_rate * dur_ms) // 1000
        for i in range(count):
            val = amp * math.sin(2.0 * math.pi * 440.0 * (i / sample_rate))
            sample = max(-32767, min(32767, int(val * 32767.0)))
            chunks.extend(struct.pack("<h", sample))
    return bytes(chunks)


class PauseEvidenceTests(unittest.TestCase):
    def test_energy_profile_adapts_to_local_dynamic_range(self) -> None:
        pcm = _pcm_segments([(1000, 0.35), (800, 0.002), (1000, 0.35)])
        prof = energy_profile(pcm)
        self.assertGreater(prof["dynamic_range_db"], 20.0)
        self.assertGreater(prof["quiet_threshold_db"], prof["noise_floor_db"])
        self.assertLess(prof["quiet_threshold_db"], prof["speech_level_db"])

    def test_asr_interword_gaps_finds_short_gaps_and_sentence_boundary(self) -> None:
        transcript = {
            "segments": [
                {
                    "start_ms": 0,
                    "end_ms": 2000,
                    "text": "Ciao mondo. Come va?",
                    "words": [
                        {"start_ms": 0, "end_ms": 400, "text": "Ciao"},
                        {"start_ms": 420, "end_ms": 900, "text": "mondo."},
                        {"start_ms": 1150, "end_ms": 1500, "text": "Come"},
                        {"start_ms": 1500, "end_ms": 1950, "text": "va?"},
                    ],
                }
            ]
        }
        gaps = asr_interword_gaps(transcript, 2000, min_gap_ms=150)
        self.assertEqual(len(gaps), 1)
        self.assertEqual((gaps[0]["start_ms"], gaps[0]["end_ms"]), (900, 1150))
        self.assertTrue(gaps[0]["sentence_boundary"])
        self.assertEqual(gaps[0]["punctuation"], ".")
        self.assertEqual(gaps[0]["left_word"], "mondo.")
        self.assertEqual(gaps[0]["right_word"], "Come")

    def test_bidirectional_reconciliation_surfaces_asr_only_quiet_gap(self) -> None:
        # 1s speech, 300ms quiet (missed by VAD), 1s speech
        pcm = _pcm_segments([(1000, 0.35), (300, 0.002), (1000, 0.35)])
        transcript = {
            "segments": [
                {
                    "start_ms": 0,
                    "end_ms": 2300,
                    "text": "Prima. Seconda",
                    "words": [
                        {"start_ms": 0, "end_ms": 1000, "text": "Prima."},
                        {"start_ms": 1300, "end_ms": 2300, "text": "Seconda"},
                    ],
                }
            ]
        }
        report = analyze_pause_evidence(
            pcm,
            duration_ms=2300,
            transcript=transcript,
            vad_gaps_by_engine={"webrtc": [], "silero": []},
        )
        self.assertTrue(report["review_only"])
        self.assertEqual(report["source_counts"]["asr_interword"], 1)
        self.assertEqual(report["summary"]["uncertain"], 1)
        cand = report["candidates"][0]
        self.assertEqual(cand["classification"], "uncertain")
        self.assertIn("asr", cand["sources"])
        self.assertIn("energy", cand["sources"])
        self.assertIn("asr_only_quiet_gap", cand["reasons"])
        self.assertTrue(cand["sentence_boundary"])
        self.assertGreater(len(cand["energy"]["waveform"]), 0)
        self.assertLessEqual(cand["listen"]["duration_ms"], 6000)
        codes = {a["code"] for a in report["anomalies"]}
        self.assertIn("asr_gaps_missed_by_vad", codes)

    def test_safe_classification_requires_unprotected_quiet_vad_gap(self) -> None:
        pcm = _pcm_segments([(800, 0.35), (800, 0.001), (800, 0.35)])
        transcript = {
            "segments": [
                {
                    "start_ms": 0,
                    "end_ms": 2400,
                    "text": "Uno Due",
                    "words": [
                        {"start_ms": 0, "end_ms": 800, "text": "Uno"},
                        {"start_ms": 1600, "end_ms": 2400, "text": "Due"},
                    ],
                }
            ]
        }
        report = analyze_pause_evidence(
            pcm,
            duration_ms=2400,
            transcript=transcript,
            vad_gaps_by_engine={"webrtc": [Interval(800, 1600)], "silero": [Interval(800, 1600)]},
        )
        self.assertEqual(report["summary"]["safe"], 1)
        self.assertEqual(report["candidates"][0]["classification"], "safe")
        self.assertEqual(report["candidates"][0]["unprotected_ms"], 800)

    def test_detects_webrtc_zero_gaps_and_low_dynamic_range_anomalies(self) -> None:
        # 16s constant-level signal -> WebRTC zero gaps + low dynamic range
        pcm = _pcm_segments([(16_000, 0.15)])
        report = analyze_pause_evidence(
            pcm,
            duration_ms=16_000,
            vad_gaps_by_engine={"webrtc": [], "silero": []},
        )
        codes = {a["code"] for a in report["anomalies"]}
        self.assertIn("webrtc_zero_gaps", codes)
        self.assertIn("low_dynamic_range", codes)
        self.assertIn("missing_word_timing", codes)

    def test_hard_guard_always_marks_candidate_risky(self) -> None:
        pcm = _pcm_segments([(800, 0.35), (800, 0.001), (800, 0.35)])
        # Caption without verified word timing creates a hard guard covering 0..2400.
        cues = [{"start_ms": 0, "end_ms": 2400, "text": "Frase manuale protetta"}]
        report = analyze_pause_evidence(
            pcm,
            duration_ms=2400,
            cues=cues,
            vad_gaps_by_engine={"webrtc": [Interval(800, 1600)]},
        )
        self.assertEqual(report["summary"]["safe"], 0)
        self.assertEqual(report["candidates"][0]["classification"], "risky")
        self.assertIn("hard_guard_overlap", report["candidates"][0]["reasons"])


if __name__ == "__main__":
    unittest.main()
