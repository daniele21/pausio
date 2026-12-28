"""Read-only A/B/C plans, scope checks and a real disposable FFmpeg preview."""

import hashlib
import io
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from pausio import sound_comparison, sound_director, sound_library, sound_profile
from pausio.media import probe
from pausio.media_library import LibraryError
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape
from pausio.sound_monitor import monitor
from pausio.studio_library import SessionStudio
from pausio.style_profiles import request_payload


class SoundComparisonTest(unittest.TestCase):
    def test_three_intensities_preserve_manual_audio_graphics_and_outro(self):
        cid = "c" * 32
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", {
            "clip_id": cid, "start_ms": 0, "end_ms": 12000,
            "source": {"filename": "take.mp4", "duration_ms": 12000,
                       "sha256": "a" * 64, "has_audio": True},
        })
        tape = tape.append("style.profile.apply", request_payload({
            "profile_id": "ibrida_avorio", "version": 1, "overrides": {},
            "outro": {"template": "B", "text": "Test", "topic": "AI"},
        })).append("graphic.overlay.add", {"graphic": {
            "id": "d" * 32, "segment_id": cid, "start_ms": 5000, "end_ms": 6500,
            "kind": "headline", "text": "Headline", "animation": "fade",
            "x_pct": 50, "y_pct": 12, "font_size": 54, "color": "#FFFAEE",
        }}).append("audio.add", {"clip": {
            "id": "e" * 32, "asset_sha256": "b" * 64, "filename": "manual.wav",
            "start_ms": 200, "duration_ms": 1000, "bus": "voiceover", "gain_db": -4,
        }})
        settings = sound_profile.defaults()
        profile = dict(settings=settings, version=1, outro="A")
        available = {item["sha256"] for item in sound_library.CATALOG.values()}
        before = tape.as_dict()
        rows = sound_director.compare_intensities(tape, profile, available)["comparison"]
        self.assertEqual([r["level"] for r in rows], list(sound_comparison.LEVELS))
        self.assertGreater(rows[0]["removed"], 0)
        self.assertEqual((rows[1]["added"], rows[1]["removed"]), (0, 0))
        self.assertGreater(rows[2]["added"], 0)
        for row in rows:
            candidate = sound_comparison.materialize(
                tape, profile, available, row["level"], row["preview_key"]
            )
            self.assertIn(tape.view.audio_clips[0], candidate.view.audio_clips)
            self.assertEqual(candidate.view.graphic_overlays, tape.view.graphic_overlays)
            self.assertEqual(candidate.view.style_profile, tape.view.style_profile)
            self.assertIn("B1", row["summary"])
        with self.assertRaises(LibraryError):
            sound_comparison.materialize(tape, profile, set(), "balanced", rows[1]["preview_key"])
        self.assertEqual(tape.as_dict(), before)

    def test_real_preview_is_private_and_never_changes_the_draft(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        studio = SessionStudio(root / "lib")
        self.addCleanup(studio.close)
        scope = dict(session="shoot", variant="demo")
        studio.mutate("create", dict(session="shoot", title="Demo"))
        studio.mutate("variant", scope)
        path = root / "take.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=240x320:d=4",
                        str(path)], check=True, timeout=20)
        with path.open("rb") as stream:
            asset = studio.import_stream("shoot", path.name, stream, path.stat().st_size)
        studio.mutate("command", dict(scope, type="clip.add", revision=0,
                      payload=dict(asset_id=asset["asset_id"], start_ms=0, end_ms=4000)))
        sound = sound_library.lookup("U07-M")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as stream:
            stream.setparams((2, 2, 48000, 0, "NONE", "NONE"))
            stream.writeframes(b"\x00\x02" * (96 * sound["duration_ms"]))
        data = buf.getvalue()
        self.enterContext(patch.dict(sound, sha256=hashlib.sha256(data).hexdigest(),
                                     size_bytes=len(data)))
        with studio.library() as lib:
            (sound_library.cache_dir(lib) / sound_library.filename(sound)).write_bytes(data)
        settings = sound_profile.defaults()
        settings["director"]["markers"] = [{"slot": "U07", "at_ms": 2100}]
        sound_profile.handle(studio, "save_sound_profile",
                             dict(scope, revision=1, version=0, settings=settings))
        req = dict(scope, revision=1, version=1)
        plan = sound_profile.handle(studio, "plan_sound_direction", req)
        balanced = plan["comparison"][1]
        self.assertEqual(balanced["count"], 1)
        args = dict(req, intensity="balanced", preview_key=balanced["preview_key"])
        before = studio.project(**scope)
        for fields in ({"version": 2}, {"revision": 0}, {"preview_key": "old"},
                       {"intensity": "other"}, {"clip_id": "a" * 32}, {"commands": []}):
            with self.assertRaises(LibraryError):
                monitor(studio, {**args, **fields})
        media, mime = monitor(studio, args)
        self.assertEqual(mime, "video/mp4")
        video = root / "comparison.mp4"
        video.write_bytes(media)
        self.assertTrue(probe(video).has_audio)
        self.assertEqual(studio.project(**scope), before)
        self.assertEqual(len(studio.state(**scope)["variants"]), 1)
        self.assertEqual(sound_profile.handle(studio, "plan_sound_direction", req), plan)
        # Neither audition nor a QA scan may publish a preview or alter the saved tape.
        report = sound_profile.handle(studio, "check_sound_quality", req)
        self.assertFalse(report["preview_available"])
        self.assertEqual(studio.project(**scope), before)
        studio.mutate("command", dict(scope, type="timeline.approve", revision=1, payload={}))
        approved = studio.project(**scope)
        with self.assertRaises(LibraryError):
            monitor(studio, dict(args, revision=2))
        _, mime = monitor(studio, dict(scope, revision=2))
        self.assertEqual(mime, "video/mp4")
        sound_profile.handle(studio, "check_sound_quality", dict(req, revision=2))
        self.assertEqual(studio.project(**scope), approved)
