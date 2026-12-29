"""Pure production proposals use the same v11 replay as manual Studio edits."""
from copy import deepcopy
import unittest

from pausio.production import HUMAN, builtins, run, validate_style
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape
from pausio.style_profiles import request_payload


class ProductionTests(unittest.TestCase):
    def setUp(self):
        source = dict(filename="private.mp4", sha256="d"*64, duration_ms=62000, has_audio=True)
        self.commands = [dict(id="f"*32, type="clip.add", payload=dict(
            clip_id="a"*32, source=source, start_ms=1000, end_ms=51009))]

    def replay(self, plan):
        tape = ProjectTape(MULTI_SOURCE_MEDIA, self.commands)
        for event in plan["commands"]:
            payload = event["payload"]
            if event["type"] == "style.profile.apply":
                payload = request_payload(payload)
            tape = tape.append(event["type"], payload)
        return tape

    def test_reference_recipe_is_replayable_and_does_not_change_source(self):
        data = {"sounds": {"outro": dict(asset_sha256=HUMAN, filename="music.mp3", duration_ms=30000),
                           "riser": dict(asset_sha256="b"*64, filename="s.wav", duration_ms=800)}}
        source = deepcopy(self.commands)
        plan = run("plan", data, self.commands)
        self.assertEqual(self.commands, source)
        self.assertEqual(plan, run("plan", data, self.commands))
        tape = self.replay(plan)
        self.assertFalse(tape.view.approved)
        self.assertEqual([fx["end_scale_pct"] for fx in tape.view.video_fx], [104, 104])
        self.assertEqual(tape.view.audio_clips[0]["gain_db"], 0)
        marker = tape.view.audio_clips[-1]
        self.assertTrue(marker["outro_music"])
        self.assertEqual((marker["start_ms"], marker["duration_ms"]), (50008, 1))
        self.assertEqual(run("plan", data, tape.commands)["commands"], [])
        self.assertTrue(run("quality", {}, tape.commands)["checks"]["outro_music"])
        self.assertFalse(run("quality", {}, tape.undo().commands[:-1])["checks"]["outro_music"])

    def test_edited_clock_and_independent_emphasis(self):
        cue = dict(id="e"*32, start_ms=2000, end_ms=4000, text="Private example")
        self.commands.extend([
            dict(id="0"*32, type="caption.sources.set", payload=dict(
                style="social", sources=[dict(sha256="d"*64, cues=[cue])])),
            dict(id="1"*32, type="clip.speed.set", payload=dict(clip_id="a"*32, speed_pct=105))])
        beat = dict(at_ms=1000, role="reveal", title="Private", zoom=True,
                    caption_id=cue["id"], word_indexes=[1])
        tape = self.replay(run("plan", {"beats": [beat]}, self.commands))
        self.assertEqual(tape.view.graphic_overlays[0]["start_ms"], 2050)
        self.assertEqual(tape.view.video_fx[0]["start_ms"], 2050)
        snapshot = run("capture", {}, tape.commands)
        self.assertEqual(snapshot["observed"]["titles"], 1)
        self.assertEqual(snapshot["style"]["emphasis_pct"], 50)
        self.assertNotIn("private", str(snapshot).lower())
        self.assertNotIn(cue["id"], str(snapshot))
        self.assertNotIn("d"*64, str(snapshot))

    def test_bad_beats_style_and_audio_refused(self):
        for beat in (dict(at_ms=True, role="hook"), dict(at_ms=50009, role="hook"),
                     dict(at_ms=0, role="hook", html="<div>"), dict(at_ms=0, role="invalid")):
            with self.assertRaises(ValueError):
                run("plan", {"beats": [beat]}, self.commands)
        wrong = dict(filename="music.mp3", asset_sha256="f"*64, duration_ms=30000)
        with self.assertRaises(ValueError):
            run("plan", {"sounds": {"outro": wrong}}, self.commands)
        for key in builtins():
            validate_style(key)
        with self.assertRaises(ValueError):
            validate_style({**builtins()["insight"], "zoom_pct": True})

    def test_metrics_and_unknowns(self):
        data = dict(views=400, completions=100, saves=4, shares=10)
        rates = run("feedback", data, [])["rates_pct"]
        self.assertEqual(rates, dict(completions=25, saves=1, shares=2.5))
        with self.assertRaises(ValueError):
            run("feedback", {**data, "views": 1}, [])
        report = run("quality", {}, self.commands)
        self.assertIsNone(report["checks"]["emphasis"])
        self.assertFalse(report["publication_ready_claimed"])

    def test_speech_map_auto_titles_and_keyword_coverage(self):
        cues = [dict(id=f"{i:032x}", start_ms=1200+1200*i, end_ms=2150+1200*i,
                     text=f"Il modello numero {i} locale") for i in range(40)]
        cues[10]["emphasis"] = [2]
        self.commands.append(dict(id="b"*32, type="caption.sources.set", payload=dict(
            style="social", sources=[dict(sha256="d"*64, cues=cues)])))
        sounds = dict(riser=dict(filename="rise.wav", asset_sha256="b"*64, duration_ms=800),
                      impact=dict(filename="tick.wav", asset_sha256="c"*64, duration_ms=320),
                      outro=dict(filename="music.mp3", asset_sha256=HUMAN, duration_ms=30000))
        plan = run("plan", {"sounds": sounds}, self.commands)
        self.assertLessEqual(len(plan["commands"]), 24)
        self.assertTrue(any("24" in w for w in plan["warnings"]))
        starts = {c["start_ms"]-1000 for c in cues}
        for beat in plan["beats"]:
            self.assertIn(beat["at_ms"], starts)
            self.assertNotEqual(beat.get("caption_id"), cues[10]["id"])
        tape = self.replay(plan)
        titles = [g["text"] for g in tape.view.graphic_overlays]
        self.assertEqual(len(titles), 6)
        self.assertTrue(set(titles) <= {c["text"] for c in cues})
        observed = run("quality", {}, tape.commands)["observed"]
        self.assertEqual(observed["highlighted_thirds"], 3)
        repeated = run("plan", {"sounds": sounds}, tape.commands)
        self.assertFalse(any(c["type"].startswith("graphic.") for c in repeated["commands"]))
        used = {c["id"] for c in tape.view.source_captions[0]["cues"] if c.get("emphasis")}
        self.assertFalse(any(b.get("caption_id") in used for b in repeated["beats"]))
        custom = run("plan", {"beats": [dict(at_ms=20, role="hook")]}, self.commands)
        self.assertFalse(any(c["type"].startswith(("caption.", "graphic.")) for c in custom["commands"]))
