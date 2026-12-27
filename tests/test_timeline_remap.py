"""Pure unit tests for output-time ripple remapping across cuts and speed changes."""
from __future__ import annotations

import unittest

from pausio import timeline_remap as tr


def _audio_cmd(
    ident: str,
    start_ms: int,
    duration_ms: int,
    *,
    bus: str = "fx",
    fade_in_ms: int = 0,
    fade_out_ms: int = 0,
) -> dict:
    clip = {
        "id": ident,
        "asset_sha256": "a" * 64,
        "filename": "sfx.wav",
        "start_ms": start_ms,
        "duration_ms": duration_ms,
        "gain_db": -6,
        "bus": bus,
    }
    if fade_in_ms:
        clip["fade_in_ms"] = fade_in_ms
    if fade_out_ms:
        clip["fade_out_ms"] = fade_out_ms
    return {"type": "audio.add", "payload": {"clip": clip}}


def _scene_cmd(ident: str, template: str, start_ms: int, duration_ms: int) -> dict:
    return {
        "type": "scene.template.add",
        "payload": {
            "scene": {
                "id": ident,
                "template": template,
                "start_ms": start_ms,
                "duration_ms": duration_ms,
                "accent": "mint",
                "content": {"title": "Titolo", "detail": "Dettaglio"},
            }
        },
    }


def _image_cmd(ident: str, start_ms: int, duration_ms: int) -> dict:
    return {
        "type": "image.overlay.add",
        "payload": {
            "image": {
                "id": ident,
                "asset_sha256": "b" * 64,
                "filename": "pic.png",
                "start_ms": start_ms,
                "duration_ms": duration_ms,
                "x_pct": 50,
                "y_pct": 20,
                "width_pct": 40,
            }
        },
    }


def _video_cmd(ident: str, start_ms: int, duration_ms: int) -> dict:
    return {
        "type": "video.overlay.add",
        "payload": {
            "video": {
                "id": ident,
                "asset_sha256": "c" * 64,
                "filename": "broll.mp4",
                "start_ms": start_ms,
                "duration_ms": duration_ms,
                "source_start_ms": 0,
                "full_frame": False,
                "x_pct": 50,
                "y_pct": 20,
                "width_pct": 40,
            }
        },
    }


class TimelineRemapTests(unittest.TestCase):
    def test_single_cut_before_spanning_inside_and_after(self) -> None:
        old = [{"asset_id": "t1", "start_ms": 0, "end_ms": 4000}]
        # Cut 1000..1600 (removes 600 ms) -> new total 3400 ms
        new = [
            {"asset_id": "t1", "start_ms": 0, "end_ms": 1000},
            {"asset_id": "t1", "start_ms": 1600, "end_ms": 4000},
        ]
        mapper = tr.build_clip_mapper(old, new)
        self.assertEqual(mapper.new_total_ms, 3400)
        self.assertEqual(mapper.map_instant(200), 200)
        self.assertIsNone(mapper.map_instant(1200))
        self.assertEqual(mapper.map_instant(2000), 1400)
        self.assertEqual(mapper.map_instant(4000), 3400)

        cmds = [
            _audio_cmd("1" * 32, 100, 500),  # completely before cut -> unchanged
            _audio_cmd("2" * 32, 1100, 400),  # completely inside cut -> dropped
            _audio_cmd("3" * 32, 500, 1500, fade_in_ms=400, fade_out_ms=800),  # bus=fx spans cut -> split into 2 synced slices
            _audio_cmd("4" * 32, 2200, 400),  # completely after cut -> rippled by -600 ms
            _audio_cmd("5" * 32, 0, 4000, bus="music", fade_in_ms=200, fade_out_ms=600),  # bus=music stays unsplit
            {"type": "style.profile.apply", "payload": {"profile_id": "ibrida_avorio", "version": 1, "overrides": {}}},
        ]
        out = tr.remap_commands(cmds, mapper)
        self.assertEqual(len(out), 6)

        before = out[0]["payload"]["clip"]
        self.assertEqual((before["start_ms"], before["duration_ms"]), (100, 500))

        span_a = out[1]["payload"]["clip"]
        span_b = out[2]["payload"]["clip"]
        self.assertEqual(span_a["id"], "3" * 32)
        self.assertEqual((span_a["start_ms"], span_a["duration_ms"]), (500, 500))
        self.assertEqual(span_a.get("source_start_ms", 0), 0)
        self.assertEqual(span_a["fade_out_ms"], 6)
        self.assertLessEqual(span_a["fade_in_ms"] + span_a["fade_out_ms"], 500)

        self.assertNotEqual(span_b["id"], span_a["id"])
        self.assertRegex(span_b["id"], r"^[0-9a-f]{32}$")
        self.assertEqual((span_b["start_ms"], span_b["duration_ms"]), (1000, 400))
        self.assertEqual(span_b["source_start_ms"], 1100)
        self.assertLessEqual(span_b["fade_in_ms"] + span_b["fade_out_ms"], 400)

        after = out[3]["payload"]["clip"]
        self.assertEqual((after["start_ms"], after["duration_ms"]), (1600, 400))
        self.assertEqual(after.get("source_start_ms", 0), 0)

        music = out[4]["payload"]["clip"]
        self.assertEqual((music["start_ms"], music["duration_ms"]), (0, 3400))
        self.assertEqual(music["id"], "5" * 32)

        self.assertEqual(out[5]["type"], "style.profile.apply")
        # Input list must not be mutated
        self.assertEqual(cmds[3]["payload"]["clip"]["start_ms"], 2200)

    def test_external_voiceover_splits_with_exact_source_offset_across_cut(self) -> None:
        # Mirrors the real rattle / montaggio scenario:
        # 6 clips totaling 50633 ms, 2400 ms cut inside clip 0 at output 4940..7340 ms,
        # and two external voiceover audio.add pieces (0..38590 and 38590..50633 src=41623).
        old = [
            {"asset_id": "t1", "start_ms": 500, "end_ms": 12867},    # out 0..12367
            {"asset_id": "t1", "start_ms": 18717, "end_ms": 37517},  # out 12367..31167
            {"asset_id": "t1", "start_ms": 37517, "end_ms": 45050},  # out 31167..38700
            {"asset_id": "t2", "start_ms": 2737, "end_ms": 8654},    # out 38700..44617
            {"asset_id": "t2", "start_ms": 10204, "end_ms": 13637},  # out 44617..48050
            {"asset_id": "t3", "start_ms": 13222, "end_ms": 15805},  # out 48050..50633
        ]
        new = [
            {"asset_id": "t1", "start_ms": 500, "end_ms": 5440},     # out 0..4940
            {"asset_id": "t1", "start_ms": 7840, "end_ms": 12867},   # out 4940..9967
            *old[1:],
        ]
        mapper = tr.build_clip_mapper(old, new)
        self.assertEqual(mapper.new_total_ms, 48233)
        # Contiguous untouched clips must coalesce into just 2 pieces
        self.assertEqual(len(mapper.pieces), 2)

        cmds = [
            {
                "type": "audio.add",
                "payload": {"clip": {
                    "id": "0" * 30 + "c9",
                    "asset_sha256": "d" * 64,
                    "filename": "d" * 64 + ".mp3",
                    "start_ms": 0,
                    "duration_ms": 38590,
                    "gain_db": 0,
                    "bus": "sfx",
                    "fade_out_ms": 6,
                }},
            },
            {
                "type": "audio.add",
                "payload": {"clip": {
                    "id": "0" * 30 + "ca",
                    "asset_sha256": "d" * 64,
                    "filename": "d" * 64 + ".mp3",
                    "start_ms": 38590,
                    "duration_ms": 12043,
                    "gain_db": 0,
                    "bus": "sfx",
                    "source_start_ms": 41623,
                    "fade_in_ms": 6,
                }},
            },
        ]
        out = tr.remap_commands(cmds, mapper)
        self.assertEqual(len(out), 3)

        p0 = out[0]["payload"]["clip"]
        p1 = out[1]["payload"]["clip"]
        p2 = out[2]["payload"]["clip"]

        self.assertEqual((p0["start_ms"], p0["duration_ms"]), (0, 4940))
        self.assertEqual(p0.get("source_start_ms", 0), 0)
        self.assertEqual(p0["fade_out_ms"], 6)

        self.assertNotEqual(p1["id"], p0["id"])
        self.assertRegex(p1["id"], r"^[0-9a-f]{32}$")
        self.assertEqual((p1["start_ms"], p1["duration_ms"]), (4940, 31250))
        self.assertEqual(p1["source_start_ms"], 7340)
        self.assertEqual(p1["fade_in_ms"], 6)

        self.assertEqual((p2["start_ms"], p2["duration_ms"]), (36190, 12043))
        self.assertEqual(p2["source_start_ms"], 41623)

    def test_start_cut_advances_voiceover_source_start_ms(self) -> None:
        old = [{"asset_id": "t1", "start_ms": 0, "end_ms": 3000}]
        new = [{"asset_id": "t1", "start_ms": 600, "end_ms": 3000}]
        mapper = tr.build_clip_mapper(old, new)
        cmds = [
            _audio_cmd("1" * 32, 0, 3000, bus="voiceover"),
            _video_cmd("2" * 32, 0, 2000),
        ]
        out = tr.remap_commands(cmds, mapper)
        vo = out[0]["payload"]["clip"]
        self.assertEqual((vo["start_ms"], vo["duration_ms"], vo["source_start_ms"]), (0, 2400, 600))
        broll = out[1]["payload"]["video"]
        self.assertEqual((broll["start_ms"], broll["duration_ms"], broll["source_start_ms"]), (0, 1400, 600))

    def test_multiple_consecutive_cuts_across_two_clips(self) -> None:
        old = [
            {"asset_id": "t1", "start_ms": 0, "end_ms": 3000},
            {"asset_id": "t2", "start_ms": 0, "end_ms": 3000},
        ]
        # Cut 500..1000 from t1 (-500 ms) and 1000..2000 from t2 (-1000 ms) -> total 4500 ms
        new = [
            {"asset_id": "t1", "start_ms": 0, "end_ms": 500},
            {"asset_id": "t1", "start_ms": 1000, "end_ms": 3000},
            {"asset_id": "t2", "start_ms": 0, "end_ms": 1000},
            {"asset_id": "t2", "start_ms": 2000, "end_ms": 3000},
        ]
        mapper = tr.build_clip_mapper(old, new)
        self.assertEqual(mapper.new_total_ms, 4500)

        cmds = [
            _audio_cmd("1" * 32, 0, 6000, bus="music", fade_in_ms=200, fade_out_ms=500),
            _image_cmd("2" * 32, 2000, 600),  # after first cut only -> -500 ms
            _video_cmd("3" * 32, 5200, 500),  # after both cuts -> -1500 ms
            _image_cmd("4" * 32, 4100, 800),  # completely inside second cut -> dropped
        ]
        out = tr.remap_commands(cmds, mapper)
        self.assertEqual(len(out), 3)
        self.assertEqual((out[0]["payload"]["clip"]["start_ms"], out[0]["payload"]["clip"]["duration_ms"]), (0, 4500))
        self.assertEqual((out[1]["payload"]["image"]["start_ms"], out[1]["payload"]["image"]["duration_ms"]), (1500, 600))
        self.assertEqual((out[2]["payload"]["video"]["start_ms"], out[2]["payload"]["video"]["duration_ms"]), (3700, 500))

    def test_speed_up_200_pct_ripples_and_shrinks(self) -> None:
        old = [{"asset_id": "t1", "start_ms": 0, "end_ms": 4000}]
        # Middle 1000..2000 sped up to 200% (1000 -> 500 ms), total 3500 ms
        new = [
            {"asset_id": "t1", "start_ms": 0, "end_ms": 1000, "speed_pct": 100},
            {"asset_id": "t1", "start_ms": 1000, "end_ms": 2000, "speed_pct": 200},
            {"asset_id": "t1", "start_ms": 2000, "end_ms": 4000, "speed_pct": 100},
        ]
        mapper = tr.build_clip_mapper(old, new)
        self.assertEqual(mapper.new_total_ms, 3500)
        cmds = [
            _audio_cmd("1" * 32, 0, 4000, bus="music"),
            _audio_cmd("2" * 32, 1000, 1000),  # spans sped-up region -> duration halved
            _audio_cmd("3" * 32, 2400, 500),  # after sped-up region -> rippled by -500 ms
        ]
        out = tr.remap_commands(cmds, mapper)
        self.assertEqual((out[0]["payload"]["clip"]["start_ms"], out[0]["payload"]["clip"]["duration_ms"]), (0, 3500))
        self.assertEqual((out[1]["payload"]["clip"]["start_ms"], out[1]["payload"]["clip"]["duration_ms"]), (1000, 500))
        self.assertEqual((out[2]["payload"]["clip"]["start_ms"], out[2]["payload"]["clip"]["duration_ms"]), (1900, 500))

    def test_slow_down_50_pct_ripples_forward_without_expanding_audio(self) -> None:
        old = [{"asset_id": "t1", "start_ms": 0, "end_ms": 3000}]
        # First 1000 ms slowed down to 50% (1000 -> 2000 ms), total 4000 ms
        new = [
            {"asset_id": "t1", "start_ms": 0, "end_ms": 1000, "speed_pct": 50},
            {"asset_id": "t1", "start_ms": 1000, "end_ms": 3000, "speed_pct": 100},
        ]
        mapper = tr.build_clip_mapper(old, new)
        self.assertEqual(mapper.new_total_ms, 4000)
        cmds = [
            _audio_cmd("1" * 32, 0, 3000, bus="music"),  # capped at original audio duration (3000)
            _audio_cmd("2" * 32, 1500, 400),  # after slowed segment -> shifted +1000 ms
        ]
        out = tr.remap_commands(cmds, mapper)
        self.assertEqual((out[0]["payload"]["clip"]["start_ms"], out[0]["payload"]["clip"]["duration_ms"]), (0, 3000))
        self.assertEqual((out[1]["payload"]["clip"]["start_ms"], out[1]["payload"]["clip"]["duration_ms"]), (2500, 400))

    def test_scene_template_respects_per_template_min_duration(self) -> None:
        old = [{"asset_id": "t1", "start_ms": 0, "end_ms": 4000}]
        # Cut 1500..2200 (700 ms removed)
        new = [
            {"asset_id": "t1", "start_ms": 0, "end_ms": 1500},
            {"asset_id": "t1", "start_ms": 2200, "end_ms": 4000},
        ]
        mapper = tr.build_clip_mapper(old, new)
        cmds = [
            # floating_insight min_duration_ms is 900: 1000..2400 loses 700 ms -> 700 ms < 900 -> dropped
            _scene_cmd("1" * 32, "floating_insight", 1000, 1400),
            # floating_insight at 2400..3400 shifts to 1700..2700 (1000 ms >= 900) -> kept
            _scene_cmd("2" * 32, "floating_insight", 2400, 1000),
            # stat_reveal default min_duration_ms is 2500: 1000..3800 loses 700 ms -> 2100 ms < 2500 -> dropped
            _scene_cmd("3" * 32, "stat_reveal", 1000, 2800),
        ]
        out = tr.remap_commands(cmds, mapper)
        self.assertEqual(len(out), 1)
        scene = out[0]["payload"]["scene"]
        self.assertEqual(scene["id"], "2" * 32)
        self.assertEqual((scene["start_ms"], scene["duration_ms"]), (1700, 1000))

    def test_remap_visual_beats_ripples_and_drops_collapsed(self) -> None:
        old = [{"asset_id": "t1", "start_ms": 0, "end_ms": 4000}]
        new = [
            {"asset_id": "t1", "start_ms": 0, "end_ms": 500},
            {"asset_id": "t1", "start_ms": 1100, "end_ms": 4000},
        ]
        mapper = tr.build_clip_mapper(old, new)
        beats = [
            {"output_start_ms": 550, "duration_ms": 450, "kind": "cut", "label": "Gone", "reason": "r"},
            {"output_start_ms": 2100, "duration_ms": 800, "kind": "title", "label": "Hook", "reason": "r"},
        ]
        out = tr.remap_visual_beats(beats, mapper)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["output_start_ms"], out[0]["duration_ms"]), (1500, 800))


if __name__ == "__main__":
    unittest.main()
