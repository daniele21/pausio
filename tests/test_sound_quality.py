"""Signal checks are measured on encoded previews, not postulated from controls."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_sound_director import ALL, CID, apply, draft

from pausio import sound_director, sound_quality
from pausio.media import MediaError
from pausio.sound_profile import defaults


def status(result, key):
    return next(row["status"] for row in result["checks"] if row["id"] == key)


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.settings = defaults()
        self.settings["director"]["hook_ms"] = 2000
        self.profile = {"outro": "off", "version": 1, "settings": self.settings}

    def check(self, tape, path=None):
        return sound_quality.report(tape, self.profile, ALL, path)

    def test_motion_sync_and_smart_mix_do_not_mutate_tape(self):
        tape = draft().append("clip.speed.set", {"clip_id": CID, "speed_pct": 200})
        tape = tape.append(
            "video.transform.add",
            {
                "effect": {
                    "id": "b" * 32,
                    "segment_id": CID,
                    "start_ms": 8500,
                    "end_ms": 9500,
                    "kind": "ease_push",
                    "start_scale_pct": 100,
                    "end_scale_pct": 110,
                    "anchor_x_pct": 50,
                    "anchor_y_pct": 50,
                }
            },
        )
        self.settings["smart_mix"]["mode"] = "on"
        scored = apply(tape, sound_director.plan(tape, self.profile, ALL))
        revision = scored.revision
        with patch("pausio.sound_quality._run", side_effect=AssertionError):
            data = self.check(scored)
            self.assertEqual(status(data, "preview"), "pending")
            self.assertEqual(status(data, "mixer"), "pass")
            self.assertEqual(status(data, "sync"), "pass")
            self.assertEqual(data["status"], "review")
            self.settings["smart_mix"]["mode"] = "off"
            self.settings["slots"]["U14"]["offset_ms"] = 51
            data = self.check(scored)
            self.assertEqual(status(data, "mixer"), "review")
            self.assertEqual(data["metrics"]["missing_cues"], 1)
            self.assertEqual(data["metrics"]["extra_cues"], 1)
            self.settings["quality"] = {"sync_tolerance_ms": 51}
            self.assertEqual(status(self.check(scored), "sync"), "pass")
        self.assertEqual(scored.revision, revision)

    def test_manual_overlaps_and_mutes(self):
        self.settings["intensity"] = "off"
        tape = draft()
        for i, start in enumerate((250, 300, 350)):
            tape = tape.append(
                "audio.add",
                {
                    "clip": {
                        "id": str(i) * 32,
                        "filename": "clip.wav",
                        "asset_sha256": "b" * 64,
                        "gain_db": -10,
                        "start_ms": start,
                        "duration_ms": 100,
                        "muted": i == 2,
                        "bus": "sfx",
                    }
                },
            )
        data = self.check(tape)
        self.assertEqual(data["metrics"]["overlap_count"], 1)
        self.assertEqual(data["metrics"]["dense_pairs"], 1)
        self.assertEqual(data["metrics"]["manual_count"], 3)
        self.assertEqual(status(data, "sync"), "pass")
        muted = tape.append("audio.mixer.configure", {**tape.view.audio_mix, "fx_muted": True})
        self.assertEqual(self.check(muted)["metrics"]["accent_count"], 0)
        self.profile["profile_id"] = "another"
        self.assertEqual(status(self.check(tape), "sync"), "pending")

    def test_no_paths_on_error_and_peak_limit(self):
        tape = draft()
        with patch("pausio.sound_quality._run", side_effect=MediaError("private-path")):
            data = self.check(tape, Path(__file__))
        self.assertEqual(data["status"], "fail")
        self.assertNotIn("private-path", json.dumps(data))
        with patch(
            "pausio.sound_quality._measure",
            return_value={
                "true_peak_dbtp": -1.6,
                "integrated_lufs": -18,
                "longest_silence_ms": 0,
                "preview_measured": True,
            },
        ):
            self.assertEqual(status(self.check(tape, Path(__file__)), "peak"), "pass")
            self.settings["quality"] = {"peak_tenths": -20}
            self.assertEqual(status(self.check(tape, Path(__file__)), "peak"), "review")
            tape = tape.append("audio.master.configure", {**tape.view.multi_audio, "enabled": True})
            self.assertEqual(status(self.check(tape, Path(__file__)), "peak"), "pass")
            self.assertEqual(status(self.check(tape, Path(__file__)), "loudness"), "review")

    @unittest.skipUnless(shutil.which("ffmpeg"), "Needs FFmpeg")
    def test_encoded_audio_levels_gaps_and_silence(self):
        self.settings["intensity"] = "off"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "preview.mp4"

            def render(source):
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        "color=s=160x240:d=3",
                        "-f",
                        "lavfi",
                        "-i",
                        source,
                        "-c:v",
                        "libx264",
                        "-threads",
                        "1",
                        "-c:a",
                        "aac",
                        "-t",
                        "3",
                        str(path),
                    ],
                    check=True,
                    timeout=10,
                )
                return self.check(draft(3000), path)

            data = render("sine=frequency=440:duration=1.5,apad=whole_dur=3")
            self.assertTrue(data["metrics"]["preview_measured"])
            self.assertAlmostEqual(data["metrics"]["longest_silence_ms"], 1500, delta=50)
            self.assertTrue(-30 < data["metrics"]["integrated_lufs"] < -15)
            self.assertEqual(status(data, "silence"), "review")
            self.settings["quality"] = {"silence_ms": 2000}
            self.assertEqual(status(self.check(draft(3000), path), "silence"), "pass")
            data = render("anullsrc=r=48000:cl=mono")
            self.assertIsNone(data["metrics"]["true_peak_dbtp"])
            self.assertEqual(data["status"], "fail")
            self.assertLess(len(json.dumps(data, allow_nan=False)), 4096)
