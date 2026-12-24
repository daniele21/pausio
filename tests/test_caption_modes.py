"""W2-A: per-cue caption modes, placement/typography opt-ins and the caption box.

Synthetic fixtures only (no recordings, no network). Covers replay
compatibility (histories without modes render byte-identical ASS, pinned
against the pre-W2 renderer), static/semantic/word_focus rendering, fallback
on untimed cues, reducer validation and survival through cuts, corrections,
split/merge and undo/redo, readiness fallback and overuse warnings, shadow/
outline bounds, profile placement preset, caption_limits social_safe, ASS
determinism and a real libass smoke for the shadow.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from pausio import caption_grouping as cg
from pausio import montage_layout
from pausio import montage_readiness as mr
from pausio import style_profiles as sp
from pausio.captions import (CAPTION_MODES, CAPTION_STYLES, MAX_MODE_IDS, WORD_FOCUS_MAX_CONSECUTIVE, ass_document,
                             caption_box, cue_render_mode, default_caption_config, validate_caption_config)
from pausio.project_commands import (MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape, multi_output_captions)

A = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 20000, "has_audio": True}
ID1, ID2, ID3, ID4, ID5 = ("1" * 31 + "a", "1" * 31 + "b", "1" * 31 + "c", "1" * 31 + "d", "1" * 31 + "e")
RENDER = {"kind": None, "status": "absent", "revision": None, "report": None}
SOURCES = {"clips": {}, "composition": {}}


def w(text, start, end):
    return {"text": text, "start_ms": start, "end_ms": end}


def timed(ident, start, texts, **extra):
    words, t = [], start
    for text in texts:
        words.append(w(text, t, t + 300))
        t += 350
    return {"id": ident, "start_ms": start, "end_ms": t, "text": " ".join(texts), "words": words, **extra}


def untimed(ident, start, end, text, **extra):
    return {"id": ident, "start_ms": start, "end_ms": end, "text": text, **extra}


def cues():
    return [timed(ID1, 100, ["Configura", "Kubernetes", "subito"], emphasis=[1]),
            untimed(ID2, 1300, 2600, "Frase senza tempi parola", emphasis=[3]),
            timed(ID3, 2700, ["Ciao", "a", "tutti"]),
            untimed(ID4, 3900, 5000, "Testo semplice")]


def montage(rows=None, style="kinetic", end=8000):
    p = ProjectTape(MULTI_SOURCE_MEDIA).append(
        "clip.add", {"clip_id": "f" * 32, "source": A, "start_ms": 0, "end_ms": end})
    return p.append("caption.sources.set", {"style": style, "sources": [
        {"sha256": A["sha256"], "cues": rows if rows is not None else cues()}]})


def render(p):
    return ass_document(multi_output_captions(p), style=p.view.caption_style, settings=p.view.caption_config)


def source(p):
    return {c["id"]: c for c in p.view.source_captions[0]["cues"]}


def legacy_documents() -> dict[str, str]:
    """ASS of histories that predate W2-A (no modes, no shadow) across presets/profiles."""
    out = {}
    rows = cues() + [untimed("2" * 32, 5100, 5150, "troppo breve")]
    for style in CAPTION_STYLES:
        out[f"preset/{style}"] = ass_document(rows, style=style)
    for ident in ("clean_tech", "dynamic_social", "editorial_explainer"):
        config = sp.caption_config(sp.resolve(ident, 1, {}))
        out[f"profile/{ident}"] = ass_document(rows, settings=config)
        for behavior in ("static", "kinetic", "word_focus"):
            out[f"profile/{ident}/{behavior}"] = ass_document(rows, settings={**config, "behavior": behavior})
    for style in ("kinetic", "word_focus", "social"):
        p = montage(style=style).append("clip.split", {"clip_id": "f" * 32, "parts": [
            {"clip_id": "e" * 32, "start_ms": 0, "end_ms": 1000}, {"clip_id": "d" * 32, "start_ms": 1200, "end_ms": 8000}]})
        out[f"tape/{style}"] = render(p)
    return out


# sha256 of json.dumps(legacy_documents(), sort_keys=True) computed with the
# pre-W2-A renderer (main b9f0017). Any drift means old histories changed.
LEGACY_DIGEST = "552e4d7bf7681ac81e08e65418ad5e6074bc324c8f1115e80d10dc7f7e70bcf9"


class ReplayCompatibility(unittest.TestCase):
    def test_histories_without_modes_render_byte_identical_ass(self):
        digest = hashlib.sha256(json.dumps(legacy_documents(), sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest, LEGACY_DIGEST)

    def test_inherit_restores_exactly_the_configured_behaviour(self):
        base = montage()
        changed = base.append("caption.mode.set", {"caption_ids": [ID1, ID3], "mode": "static"})
        self.assertNotEqual(render(changed), render(base))
        back = changed.append("caption.mode.set", {"caption_ids": [ID1, ID3], "mode": "inherit"})
        self.assertEqual(render(back), render(base))
        self.assertEqual(back.view.source_captions, base.view.source_captions)

    def test_history_round_trip_undo_redo_and_determinism(self):
        p = montage().append("caption.mode.set", {"caption_ids": [ID3], "mode": "word_focus"})
        again = ProjectTape.from_dict(json.loads(json.dumps(p.as_dict())))
        self.assertEqual(render(again), render(p))
        self.assertEqual(render(p), render(p))  # deterministic
        self.assertEqual(render(p.undo()), render(montage()))
        self.assertEqual(render(p.undo().redo()), render(p))


class ModeRendering(unittest.TestCase):
    def events(self, p, ident_start):
        return [line for line in render(p).splitlines() if line.startswith("Dialogue:") and ident_start in line]

    def test_static_is_uniform_text_without_highlight_or_motion(self):
        p = montage().append("caption.mode.set", {"caption_ids": [ID1], "mode": "static"})
        lines = self.events(p, "0:00:00.10")
        self.assertEqual(len(lines), 1)
        self.assertNotIn("\\c&", lines[0])
        self.assertNotIn("\\fad", lines[0])
        self.assertTrue(lines[0].endswith("}Configura Kubernetes subito"))

    def test_semantic_colours_only_key_terms_with_static_timing(self):
        p = montage().append("caption.mode.set", {"caption_ids": [ID1], "mode": "semantic"})
        lines = self.events(p, "0:00:00.10")
        self.assertEqual(len(lines), 1)  # no per-word overlays
        self.assertIn("{\\c&H00FFE34D}Kubernetes", lines[0])
        self.assertNotIn("\\fad", lines[0])  # kinetic entrance dropped for this cue
        # Other cues keep the configured (kinetic) behaviour.
        self.assertIn("\\fad", self.events(p, "0:00:02.70")[0])

    def test_word_focus_uses_only_verified_clocks(self):
        p = montage(style="social").append("caption.mode.set", {"caption_ids": [ID1, ID2], "mode": "word_focus"})
        overlays = [line for line in render(p).splitlines() if line.startswith("Dialogue: 1,")]
        self.assertEqual(len(overlays), 3)  # three timed words of ID1; untimed ID2 gets none
        semantic = montage(style="social").append("caption.mode.set", {"caption_ids": [ID2], "mode": "semantic"})
        untimed_line = [line for line in render(p).splitlines() if "0:00:01.30" in line]
        self.assertEqual(untimed_line, [line for line in render(semantic).splitlines() if "0:00:01.30" in line])

    def test_cue_render_mode_reports_requested_rendered_and_fallback(self):
        config = default_caption_config("word_focus")
        self.assertEqual(cue_render_mode(cues()[1], config),
                         {"requested": "word_focus", "rendered": "semantic", "explicit": False, "fallback": True})
        self.assertEqual(cue_render_mode({**cues()[0], "mode": "static"}, config)["rendered"], "static")
        self.assertEqual(cue_render_mode(cues()[0], default_caption_config("kinetic"))["requested"], "kinetic")
        self.assertEqual(cue_render_mode(cues()[0], default_caption_config("social"))["requested"], "semantic")
        # Malformed stored values never reach the renderer as a mode.
        self.assertFalse(cue_render_mode({**cues()[0], "mode": "x"}, config)["explicit"])


class ModeCommand(unittest.TestCase):
    def test_validation_fails_closed(self):
        p = montage()
        for payload in ({"caption_ids": [], "mode": "static"},
                        {"caption_ids": [ID1, ID1], "mode": "static"},
                        {"caption_ids": [ID1], "mode": "kinetic"},
                        {"caption_ids": [ID1], "mode": None},
                        {"caption_ids": ["XYZ"], "mode": "static"},
                        {"caption_ids": [ID1, "9" * 32], "mode": "static"},   # unknown id: atomic reject
                        {"caption_ids": ["%032x" % i for i in range(MAX_MODE_IDS + 1)], "mode": "static"},
                        {"caption_ids": [ID1], "mode": "static", "extra": 1},
                        {"caption_id": ID1, "mode": "static"}):
            with self.subTest(payload=payload), self.assertRaises(ProjectFormatError):
                p.append("caption.mode.set", payload)
        with self.assertRaises(ProjectFormatError):  # no captions yet
            ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", {"clip_id": "f" * 32, "source": A, "start_ms": 0,
                                                                "end_ms": 4000}).append(
                "caption.mode.set", {"caption_ids": [ID1], "mode": "static"})

    def test_cue_mode_field_is_v11_only_and_strict(self):
        with self.assertRaises(ProjectFormatError):
            montage([{**cues()[0], "mode": "loud"}])
        self.assertEqual(source(montage([{**cues()[0], "mode": "static"}]))[ID1]["mode"], "static")
        single = ProjectTape({"filename": "a.mp4", "sha256": "a" * 64, "duration_ms": 20000, "has_audio": True})
        single = single.append("timeline.keep_all", {})
        with self.assertRaises(ProjectFormatError):
            single.append("caption.set", {"style": "social", "cues": [{**cues()[0], "mode": "static"}]})

    def test_mode_survives_cut_correction_retime_and_split(self):
        p = montage().append("caption.mode.set", {"caption_ids": [ID1, ID2], "mode": "semantic"})
        p = p.append("caption.correct", {"caption_id": ID1, "text": "Configura Kubernetes ora", "keep_word_timing": True})
        p = p.append("caption.retime", {"caption_id": ID2, "start_ms": 1300, "end_ms": 2500})
        p = p.append("caption.split", {"caption_id": ID1, "at_word": 2, "new_caption_id": ID5})
        rows = source(p)
        self.assertEqual([rows[i].get("mode") for i in (ID1, ID5, ID2, ID3)], ["semantic", "semantic", "semantic", None])
        cut = p.append("clip.split", {"clip_id": "f" * 32, "parts": [
            {"clip_id": "e" * 32, "start_ms": 0, "end_ms": 500}, {"clip_id": "d" * 32, "start_ms": 900, "end_ms": 8000}]})
        out = {c["id"]: c.get("mode") for c in multi_output_captions(cut)}
        self.assertEqual(out[ID1], "semantic")
        self.assertIsNone(out[ID3])

    def test_merge_requires_matching_modes(self):
        p = montage().append("caption.mode.set", {"caption_ids": [ID1], "mode": "static"})
        with self.assertRaises(ProjectFormatError):
            p.append("caption.merge", {"caption_id": ID1, "next_caption_id": ID2})
        same = p.append("caption.mode.set", {"caption_ids": [ID2], "mode": "static"})
        merged = same.append("caption.merge", {"caption_id": ID1, "next_caption_id": ID2})
        self.assertEqual(source(merged)[ID1]["mode"], "static")

    def test_grouping_never_proposes_a_merge_across_modes(self):
        rows = [timed(ID1, 100, ["Uno"]), timed(ID2, 500, ["due", "tre"])]
        p = montage(rows)
        limits = cg.validate_limits(None)
        self.assertEqual([s["action"] for s in cg.propose(p.view, {A["sha256"]}, p.view.caption_config, limits)
                          ["suggestions"]], ["merge"])
        p = p.append("caption.mode.set", {"caption_ids": [ID1], "mode": "word_focus"})
        self.assertEqual(cg.propose(p.view, {A["sha256"]}, p.view.caption_config, limits)["suggestions"], [])


class ReadinessModes(unittest.TestCase):
    def assess(self, p):
        return mr.assess(p, sources=SOURCES, render=RENDER)

    def codes(self, p, code):
        return [i for i in self.assess(p)["issues"] if i["code"] == code]

    def test_word_focus_on_untimed_cue_warns_and_counts_fallback(self):
        p = montage(style="social").append("caption.mode.set", {"caption_ids": [ID1, ID2], "mode": "word_focus"})
        rows = self.codes(p, "caption_word_focus_untimed")
        self.assertEqual([r["measured"]["caption_id"] for r in rows], [ID2])
        self.assertEqual(rows[0]["severity"], "warning")
        self.assertEqual(rows[0]["candidate_command"], {"type": "caption.mode.set", "target": {"caption_ids": [ID2]}})
        summary = self.assess(p)["measurements"]["caption_modes"]
        self.assertEqual(summary["word_focus_fallbacks"], 1)
        self.assertEqual(summary["explicit"], 2)
        self.assertEqual(summary["requested"], {"semantic": 2, "word_focus": 2})
        self.assertEqual(summary["rendered"], {"semantic": 3, "word_focus": 1})
        self.assertNotIn("Kubernetes", json.dumps(self.assess(p)))  # IDs and numbers only
        self.assertIn("caption_word_focus_untimed", mr.ISSUE_CODES)

    def test_consecutive_word_focus_overuse(self):
        rows = [timed("%032x" % (i + 1), 100 + i * 1200, ["parola", "chiave", "qui"]) for i in range(6)]
        ids = [r["id"] for r in rows]
        p = montage(rows, style="social").append(
            "caption.mode.set", {"caption_ids": ids[:WORD_FOCUS_MAX_CONSECUTIVE], "mode": "word_focus"})
        self.assertEqual(self.codes(p, "caption_word_focus_overuse"), [])
        p = p.append("caption.mode.set", {"caption_ids": ids[:WORD_FOCUS_MAX_CONSECUTIVE + 2], "mode": "word_focus"})
        over = self.codes(p, "caption_word_focus_overuse")
        self.assertEqual(len(over), 1)
        self.assertEqual(over[0]["measured"]["consecutive_cues"], WORD_FOCUS_MAX_CONSECUTIVE + 2)
        self.assertEqual(over[0]["output_range"]["start_ms"], 100)
        # A semantic cue breaks the run.
        broken = p.append("caption.mode.set", {"caption_ids": [ids[2]], "mode": "semantic"})
        self.assertEqual(self.codes(broken, "caption_word_focus_overuse"), [])

    def test_no_captions_no_mode_summary(self):
        p = ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", {"clip_id": "f" * 32, "source": A,
                                                                "start_ms": 0, "end_ms": 4000})
        self.assertIsNone(self.assess(p)["measurements"]["caption_modes"])


class PlacementAndTypography(unittest.TestCase):
    def test_shadow_size_is_opt_in_custom_only_and_bounded(self):
        base = {**default_caption_config("social"), "preset": "custom"}
        self.assertEqual(validate_caption_config({**base, "shadow_size": 2})["shadow_size"], 2)
        for bad in ({**base, "shadow_size": 5}, {**base, "shadow_size": -1}, {**base, "shadow_size": True},
                    {**default_caption_config("social"), "shadow_size": 2}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_caption_config(bad)
        doc = ass_document(cues(), settings={**base, "shadow_size": 3, "outline_size": 2})
        self.assertIn(",1,2,3,5,105,105,0,1\n", doc)  # BorderStyle 1, Outline 2, Shadow 3
        self.assertIn("&H80000000", doc)              # discreet half-transparent shadow colour
        legacy = ass_document(cues(), settings=base)
        self.assertIn(",1,4,1,5,105,105,0,1\n", legacy)
        self.assertIn("&H30000000", legacy)

    def test_profile_placement_preset_hits_the_social_band_on_every_profile(self):
        preset = sp.PLACEMENT_PRESETS["social_safe"]
        for ident in sp.PROFILE_IDS:
            with self.subTest(profile=ident):
                config = sp.caption_config(sp.resolve(ident, 1, preset))
                self.assertTrue(60 <= config["y_pct"] <= 66)
                self.assertTrue(66 <= config["font_size"] <= 72)
                self.assertIn(config["font_weight"], (600, 700))
                self.assertEqual((config["outline_size"], config["shadow_size"]), (2, 2))
                validate_caption_config(config)
        self.assertIn("placement_presets", sp.discovery())
        self.assertNotIn("shadow_size", sp.caption_config(sp.resolve("clean_tech", 1, {})))  # v1 unchanged

    def test_thin_outline_needs_a_shadow_and_bounds_hold(self):
        self.assertEqual(sp.resolve("clean_tech", 1, {"caption.outline_size": 1, "caption.shadow_size": 1})
                         ["caption"]["outline_size"], 1)
        for overrides in ({"caption.outline_size": 1}, {"caption.shadow_size": 5}, {"caption.y_pct": 59},
                          {"caption.font_size": 73}, {"caption.outline_size": 9}):
            with self.subTest(overrides=overrides), self.assertRaises(sp.StyleProfileError):
                sp.resolve("clean_tech", 1, overrides)
        payload = sp.request_payload({"profile_id": "clean_tech", "version": 1,
                                      "overrides": dict(sp.PLACEMENT_PRESETS["social_safe"])})
        p = montage().append("style.profile.apply", payload)
        self.assertEqual(p.view.caption_config["shadow_size"], 2)
        again = ProjectTape.from_dict(json.loads(json.dumps(p.as_dict())))
        self.assertEqual(again.view.caption_config, p.view.caption_config)
        tampered = json.loads(json.dumps(payload))
        tampered["resolved"]["caption"]["shadow_size"] = 3  # disagrees with the stored override
        with self.assertRaises(ProjectFormatError):
            montage().append("style.profile.apply", tampered)

    def test_caption_box_geometry(self):
        config = {**default_caption_config("social"), "preset": "custom", "y_pct": 63, "font_size": 68,
                  "outline_size": 2, "shadow_size": 2}
        box = caption_box(config)
        self.assertEqual(box["anchor"], {"x": 540, "y": 1210, "align": "an5"})
        self.assertEqual(box["rect"], [103, 1122, 979, 1299])
        self.assertEqual((box["width"], box["height"], box["unit"]), (876, 177, "px@1080x1920"))
        self.assertEqual(caption_box(config, lines=1)["height"], 92)
        p = montage().append("caption.configure", {"config": config})
        self.assertEqual(caption_box(p), box)  # tape form reads the current config
        self.assertEqual(caption_box(montage())["anchor"]["y"], round(78 * 1920 / 100))  # kinetic preset default
        with self.assertRaises(ValueError):
            caption_box(config, lines=4)
        rows, _ = montage_layout.elements(p)
        caption = next(r for r in rows if r["kind"] == "caption")
        self.assertLessEqual(caption["rect"][3], box["rect"][3])  # per-cue extent inside the band

    def test_social_safe_limits_preset_targets_three_to_six_words(self):
        limits = cg.validate_limits({"preset": "social_safe"})
        self.assertEqual((limits["min_words"], limits["max_words"], limits["preset"]), (3, 6, "social_safe"))
        self.assertEqual(cg.validate_limits({"preset": "social_safe", "max_words": 5})["max_words"], 5)
        self.assertNotIn("min_words", cg.validate_limits(None))  # default unchanged
        for bad in ({"preset": "tiktok"}, {"preset": 1}, {"min_words": 7}, {"min_words": 5, "max_words": 4}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cg.validate_limits(bad)
        long = timed(ID1, 100, ["uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto"])
        p = montage([long])
        split = cg.propose(p.view, {A["sha256"]}, p.view.caption_config, limits)
        self.assertEqual(len(split["suggestions"]), 1)
        applied = p
        for command in split["commands"]:
            applied = applied.append(command["type"], command["payload"])
        sizes = [len(c["text"].split()) for c in applied.view.source_captions[0]["cues"]]
        self.assertTrue(all(3 <= n <= 6 for n in sizes), sizes)
        # Short two-word fragments merge into a readable block.
        frag = montage([timed(ID1, 100, ["Ciao", "a"]), timed(ID2, 900, ["tutti", "voi", "qui"])])
        merge = cg.propose(frag.view, {A["sha256"]}, frag.view.caption_config, limits)
        self.assertEqual([s["action"] for s in merge["suggestions"]], ["merge"])
        self.assertEqual(cg.propose(frag.view, {A["sha256"]}, frag.view.caption_config,
                                    cg.validate_limits(None))["suggestions"], [])

    def test_mcp_caption_limits_schema_lists_the_preset(self):
        from pausio.mcp_tool_catalog import _CAPTION_LIMITS
        self.assertEqual(_CAPTION_LIMITS["properties"]["preset"]["enum"], ["social_safe"])
        self.assertEqual(_CAPTION_LIMITS["properties"]["min_words"], {"type": "integer", "minimum": 1, "maximum": 6})


class RealLibassShadow(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_shadow_and_thin_outline_burn_through_libass(self):
        from pausio.media import ffmpeg_has_filter
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")
        cue = [{"id": ID1, "start_ms": 0, "end_ms": 1000, "text": "OMBRA"}]
        base = {**default_caption_config("social"), "preset": "custom", "y_pct": 63, "font_size": 68,
                "outline_size": 2, "font_weight": 600}

        def frame(config):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "c.ass").write_text(ass_document(cue, settings=config), encoding="utf-8")
                return subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0x808080:s=1080x1920:d=1", "-vf",
                     "ass=c.ass", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                    cwd=tmp, check=True, capture_output=True, timeout=60).stdout
        flat, shadowed = frame({**base, "shadow_size": 0}), frame({**base, "shadow_size": 4})
        self.assertEqual(len(flat), 1080 * 1920)
        white = sum(1 for v in flat if v > 230)
        self.assertGreater(white, 500)  # glyphs drawn
        darker = sum(1 for a, b in zip(flat, shadowed) if b + 20 < a)
        self.assertGreater(darker, 300)  # the shadow darkens background pixels next to the glyphs
        rows = [i // 1080 for i, (a, b) in enumerate(zip(flat, shadowed)) if a != b]
        self.assertTrue(1100 <= min(rows) and max(rows) <= 1320, (min(rows), max(rows)))  # inside caption_box band
        self.assertEqual(frame({**base, "shadow_size": 4}), shadowed)  # deterministic


if __name__ == "__main__":
    unittest.main()
