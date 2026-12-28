"""Automatic scoring exercises real v11 replay, without proprietary files."""

import unittest

from pausio import sound_director as director
from pausio.media_library import LibraryError
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape
from pausio.sound_library import CATALOG
from pausio.sound_profile import defaults, validate

ALL = {a["sha256"] for a in CATALOG.values()}
CID = "c" * 32


def draft(duration=12000):
    return ProjectTape(MULTI_SOURCE_MEDIA).append(
        "clip.add",
        {
            "clip_id": CID,
            "start_ms": 500,
            "end_ms": duration + 500,
            "source": {
                "filename": "take.mp4",
                "duration_ms": duration + 500,
                "sha256": "a" * 64,
                "has_audio": True,
            },
        },
    )


def apply(tape, plan):
    for cmd in plan["commands"]:
        tape = tape.append(cmd["type"], cmd["payload"])
    return tape


class SoundDirectionTests(unittest.TestCase):
    def setUp(self):
        self.settings = defaults()
        self.cfg = self.settings["director"]
        self.cfg["hook_ms"] = 2000
        self.profile = {"outro": "B", "version": 1, "settings": self.settings}

    def test_sound_guard_rejects_visual_changes_and_approval(self):
        from dataclasses import fields, replace
        from pausio.project_commands import _check_sound_edit, ProjectFormatError

        before = draft().view
        for field in fields(before):
            if field.name in {"audio_mix", "audio_clips", "approved"}:
                continue
            with self.subTest(field=field.name), self.assertRaises(ProjectFormatError):
                _check_sound_edit(before, replace(before, **{field.name: object()}))
        with self.assertRaises(ProjectFormatError):
            _check_sound_edit(before, replace(before, approved=True))
        _check_sound_edit(replace(before, approved=True), before)

    def test_replay_and_manual_preservation(self):
        tape = draft()
        plan = director.plan(tape, self.profile, ALL)
        self.assertEqual([x["sound"] for x in plan["cues"]], ["01", "R12-D", "H1", "B1"])
        scored = apply(tape, plan)
        self.assertFalse(director.plan(scored, self.profile, ALL)["commands"])
        self.assertTrue(director.plan(scored, self.profile, set())["blocked"])
        edited = scored.append(
            "audio.clip.mix",
            {"clip_id": scored.view.audio_clips[2]["id"], "gain_db": -24, "muted": True},
        )
        self.assertFalse(director.plan(edited, self.profile, ALL)["commands"])
        self.settings["intensity"] = "off"
        clean = apply(edited, director.plan(edited, self.profile, ALL))
        self.assertEqual(len(clean.view.audio_clips), 1)
        self.assertTrue(clean.view.audio_clips[0]["muted"])
        self.assertEqual(ProjectTape(MULTI_SOURCE_MEDIA, clean.commands).view, clean.view)

    def test_comparison_preserves_revision_settings_and_commands(self):
        from copy import deepcopy

        tape = draft()
        self.cfg["markers"] = [{"slot": "U07", "at_ms": 6000}]
        original = deepcopy(self.profile)
        before = tape.as_dict()
        expected = director.plan(tape, self.profile, ALL)
        compared = director.compare_intensities(tape, self.profile, ALL)
        minimal, balanced, expressive = compared.pop("comparison")
        self.assertNotIn("U07-", minimal["summary"])
        self.assertIn("U07-M", balanced["summary"])
        self.assertIn("U07-E", expressive["summary"])
        self.assertEqual(compared, expected)
        self.assertEqual(tape.as_dict(), before)
        self.assertEqual(self.profile, original)

    def test_three_mixes_preserve_headline_caption_config_and_both_endings(self):
        from dataclasses import replace
        from pausio import sound_quality
        from pausio.style_profiles import request_payload

        for template in ("A", "B"):
            style = request_payload({
                "profile_id": "ibrida_avorio", "version": 1, "overrides": {},
                "outro": {"template": template, "text": "Verifica prima di pubblicare.", "topic": "AI"},
            })
            base = draft().append("style.profile.apply", style).append("graphic.overlay.add", {
                "graphic": {
                    "id": "d" * 32, "segment_id": CID, "start_ms": 4500, "end_ms": 6500,
                    "kind": "headline", "text": "Controlla il risultato", "animation": "fade",
                    "x_pct": 50, "y_pct": 12, "font_size": 54, "color": "#FFFAEE",
                }
            })
            self.assertEqual(base.view.style_profile["outro"]["template"], template)
            tape = base
            for intensity in ("minimal", "balanced", "expressive"):
                with self.subTest(template=template, intensity=intensity):
                    self.settings["intensity"] = intensity
                    tape = apply(tape, director.plan(tape, self.profile, ALL))
                    replay = ProjectTape.from_dict(tape.as_dict())
                    self.assertTrue(replay.view.audio_clips)
                    metrics = sound_quality.report(replay, self.profile, ALL)["metrics"]
                    self.assertEqual((metrics["missing_cues"], metrics["extra_cues"]), (0, 0))
                    self.assertFalse(metrics["preview_measured"])
                    self.assertEqual(replace(replay.view, audio_clips=base.view.audio_clips,
                                             audio_mix=base.view.audio_mix), base.view)

    def test_rise_and_visual_clock(self):
        self.settings["slots"]["riser"]["sound"] = "R12-I"
        tape = draft().append("clip.speed.set", {"clip_id": CID, "speed_pct": 200})
        tape = tape.append(
            "video.transform.add",
            {
                "effect": {
                    "id": "b" * 32,
                    "segment_id": CID,
                    "start_ms": 6500,
                    "end_ms": 7500,
                    "kind": "ease_push",
                    "start_scale_pct": 100,
                    "end_scale_pct": 110,
                    "anchor_x_pct": 50,
                    "anchor_y_pct": 50,
                }
            },
        )
        self.cfg["markers"] = [{"slot": "U01", "at_ms": 3500}]
        plan = director.plan(tape, self.profile, ALL)
        self.assertIn("Distanza minima", [x["reason"] for x in plan["skipped"]])
        self.cfg["markers"] = []
        plan = director.plan(tape, self.profile, ALL)
        self.assertEqual(
            [(x["sound"], x["start_ms"]) for x in plan["cues"]],
            [("01", 0), ("R12-I", 1000), ("U14-M", 3000), ("B1", 4322)],
        )
        self.assertEqual(len(apply(tape, plan).view.audio_clips), 4)

    def test_slow_and_long_form(self):
        tape = draft(50000).append("clip.speed.set", {"clip_id": CID, "speed_pct": 50})
        scored = apply(tape, director.plan(tape, self.profile, ALL))
        self.assertEqual(
            sum(c["duration_ms"] for c in scored.view.audio_clips if c["bus"] == "music"), 100000
        )
        self.assertEqual(
            max(c["start_ms"] + c["duration_ms"] for c in scored.view.audio_clips), 100000
        )

    def test_invalid_inputs_and_approval(self):
        tape = draft().append("timeline.approve", {})
        with self.assertRaises(LibraryError):
            director.plan(tape, self.profile, ALL)
        for key, val in (
            ("max_cues", 13),
            ("spacing_ms", True),
            ("markers", [{"slot": "music", "at_ms": 0}]),
            ("automatic", 1),
        ):
            with self.assertRaises(LibraryError):
                validate({**self.settings, "director": {**self.cfg, key: val}})
