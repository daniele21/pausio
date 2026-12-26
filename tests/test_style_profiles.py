"""SP-03: portable, versioned brand/style profiles applied as typed v11 events.

Synthetic fixtures only (no recordings, network or fonts). Covers strict token
validation (colours, fonts, weights, ranges, contrast, safe area), canonical
payload expansion, replay that never re-reads built-ins, undo/import with
overrides, last-writer-wins with caption commands, unchanged legacy output,
deterministic ASS for one profile on two independent timelines, the D2 dry-run
style preview, render-input parity and MCP discovery.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pausio import style_profiles as sp
from pausio.captions import CAPTION_PRESETS, ass_document, default_caption_config, validate_caption_config
from pausio.graphic_overlays import compose_graphics_ass
from pausio.mcp_tool_catalog import capabilities_report
from pausio.media_library import LibraryError
from pausio.montage_batch import REPORT_KEYS, style_changes
from pausio.montage_command_catalog import descriptor
from pausio.project_commands import (MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape, multi_output_captions,
                                     multi_output_graphics)
from pausio.studio_library import SessionStudio

A = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 20_000, "has_audio": True}
B = {"sha256": "b" * 64, "filename": "b.mp4", "duration_ms": 30_000, "has_audio": True}


def word(text, start, end):
    return {"text": text, "start_ms": start, "end_ms": end}


def timeline(source, clip_id, end, cues, graphic):
    tape = ProjectTape(MULTI_SOURCE_MEDIA).append(
        "clip.add", {"clip_id": clip_id, "source": source, "start_ms": 0, "end_ms": end})
    tape = tape.append("caption.sources.set", {"style": "social", "sources": [{"sha256": source["sha256"], "cues": cues}]})
    return tape.append("graphic.overlay.add", {"graphic": {**graphic, "segment_id": clip_id}})


def video_one():
    cues = [{"id": "c" * 32, "start_ms": 200, "end_ms": 1800, "text": "Ciao a tutti", "emphasis": [2],
             "words": [word("Ciao", 200, 600), word("a", 650, 700), word("tutti", 750, 1700)]}]
    graphic = {"id": "4" * 32, "start_ms": 500, "end_ms": 2500, "text": "Punto chiave", "kind": "headline",
               "animation": "fade", "x_pct": 50, "y_pct": 20, "font_size": 64, "color": "#FFFFFF"}
    return timeline(A, "1" * 32, 6000, cues, graphic)


def video_two():
    cues = [{"id": "d" * 32, "start_ms": 1000, "end_ms": 3000, "text": "Un altro video, altre parole", "emphasis": [0]},
            {"id": "e" * 32, "start_ms": 3200, "end_ms": 5200, "text": "Seconda frase"}]
    graphic = {"id": "5" * 32, "start_ms": 1500, "end_ms": 4000, "text": "42%", "kind": "stat",
               "animation": "pop", "x_pct": 30, "y_pct": 30, "font_size": 80, "color": "#FFCD65"}
    return timeline(B, "2" * 32, 9000, cues, graphic)


def apply(tape, profile_id="clean_tech", version=1, mapping=1, **overrides):
    """SP-03 tests pin the v1 token mapping; SP-04 mapping 2 is covered in test_scene_recipes."""
    return tape.append("style.profile.apply", sp.request_payload(
        {"profile_id": profile_id, "version": version, "overrides": overrides, "graphics_mapping": mapping}))


def render(tape):
    """The exact ASS the renderer burns for a multi-take tape (same args as _render_inputs)."""
    return compose_graphics_ass(multi_output_captions(tape), multi_output_graphics(tape),
                                style=tape.view.caption_style, settings=tape.view.caption_config,
                                graphic_style=sp.graphic_style(tape.view.style_profile))


def styles(ass):
    return [line for line in ass.splitlines() if line.startswith("Style:")]


class ProfileValidation(unittest.TestCase):
    def test_builtins_are_valid_distinct_and_documented(self):
        self.assertEqual(sp.PROFILE_IDS, ("clean_tech", "dynamic_social", "editorial_explainer", "editorial_tech", "ibrida_avorio", "moltisanti_signature"))
        seen = set()
        for (ident, version), entry in sp.BUILTINS.items():
            tokens = sp.validate_tokens(entry["tokens"])
            self.assertTrue(entry["label"] and len(entry["intent"]) > 40, ident)
            self.assertTrue(60 <= tokens["caption"]["font_size"] <= 72)
            seen.add(json.dumps(tokens, sort_keys=True))
        self.assertEqual(len(seen), 6)

    def test_editorial_tech_profile_tokens_and_replay(self):
        tape = apply(video_one(), "editorial_tech", mapping=2)
        stored = tape.view.style_profile
        self.assertEqual((stored["profile_id"], stored["version"], stored["graphics_mapping"]),
                         ("editorial_tech", 1, 2))
        self.assertEqual(stored["resolved"]["palette"], {
            "primary": "#111827", "secondary": "#94A3B8", "accent": "#67E8F9",
            "text": "#F8FAFC", "background": "#111827",
        })
        self.assertEqual(stored["resolved"]["type"]["primary_family"], "Avenir Next")
        self.assertEqual(tape.view.caption_config["emphasis_color"], "#67E8F9")
        self.assertEqual(ProjectTape.from_dict(tape.as_dict()).view.style_profile, stored)

    def bad(self, mutate):
        tokens = copy.deepcopy(sp.BUILTINS[("clean_tech", 1)]["tokens"])
        mutate(tokens)
        with self.assertRaises(sp.StyleProfileError):
            sp.validate_tokens(tokens)

    def test_invalid_colours_fonts_weights_and_ranges_are_rejected(self):
        for value in ("#fff", "#ffffff", "red", "#GGGGGG", None, 0xFFFFFF, "#FFFFFF;"):
            with self.subTest(colour=value):
                self.bad(lambda t: t["palette"].__setitem__("accent", value))
        # No arbitrary font names, paths, ASS delimiters or URLs.
        for value in ("/Library/Fonts/Evil.ttf", "Comic Sans MS", "Arial,Bold", "https://x/font.woff", "arial", ""):
            with self.subTest(font=value):
                self.bad(lambda t: t["type"].__setitem__("primary_family", value))
        for value in (300, 900, 650, "700", True, 700.0):
            with self.subTest(weight=value):
                self.bad(lambda t: t["type"].__setitem__("secondary_weight", value))
        for group, key, value in (("caption", "font_size", 59), ("caption", "font_size", 73), ("caption", "y_pct", 90),
                                  ("motion", "duration_ms", 100), ("density", "max_graphics_per_minute", 7),
                                  ("audio", "target_lufs", -11), ("caption", "font_size", True),
                                  ("caption", "behavior", "bounce"), ("graphics", "anchor", "bottom")):
            with self.subTest(field=f"{group}.{key}", value=value):
                self.bad(lambda t: t[group].__setitem__(key, value))

    def test_shape_contrast_and_safe_area_rules(self):
        self.bad(lambda t: t.__setitem__("extra", {}))
        self.bad(lambda t: t.pop("audio"))
        self.bad(lambda t: t["palette"].__setitem__("logo_url", "#FFFFFF"))
        self.bad(lambda t: t["palette"].__setitem__("text", "#333333"))     # dark text on black outline
        self.bad(lambda t: t["palette"].__setitem__("accent", "#FFFFFF"))   # same as text: emphasis invisible
        self.bad(lambda t: t["palette"].__setitem__("accent", "#202020"))   # accent contrast < 3:1
        self.bad(lambda t: t["caption"].__setitem__("outline_size", 1))     # outline too thin to read
        self.bad(lambda t: t["safe_area"].__setitem__("bottom_pct", 25))    # y 80 > 100-25
        self.bad(lambda t: t["safe_area"].__setitem__("top_pct", 20))       # anchor y 18 < top 20
        self.assertGreater(sp.contrast("#FFFFFF", "#000000"), 20.9)

    def test_overrides_are_flat_allowlisted_and_bounded(self):
        resolved = sp.resolve("editorial_explainer", 1, {"caption.font_size": 60, "palette.accent": "#4DE3FF"})
        self.assertEqual((resolved["caption"]["font_size"], resolved["palette"]["accent"]), (60, "#4DE3FF"))
        for overrides in ({"caption.outline_size": 4}, {"audio.target_lufs": -16}, {"palette": {"accent": "#FFFFFF"}},
                          {"caption.font_size": 80}, {"type.primary_family": "../../font.ttf"},
                          {"caption.font_size": "66"}, [], None):
            with self.subTest(overrides=overrides), self.assertRaises(sp.StyleProfileError):
                sp.resolve("clean_tech", 1, overrides)
        for ident, version in (("clean_tech", 2), ("neon", 1), ("clean_tech", "1"), (None, 1)):
            with self.subTest(profile=(ident, version)), self.assertRaises(sp.StyleProfileError):
                sp.resolve(ident, version, {})

    def test_request_payload_is_canonical_and_rejects_client_resolved(self):
        payload = sp.request_payload({"profile_id": "dynamic_social", "version": 1, "overrides": {}})
        # SP-04: new applications default to graphics_mapping 2; 1 keeps the SP-03 canonical shape.
        self.assertEqual(set(payload), {"profile_id", "version", "overrides", "resolved", "graphics_mapping"})
        v1 = sp.request_payload({"profile_id": "dynamic_social", "version": 1, "overrides": {}, "graphics_mapping": 1})
        self.assertEqual(set(v1), {"profile_id", "version", "overrides", "resolved"})
        with self.assertRaises(sp.StyleProfileError):
            sp.request_payload({**payload})  # clients never send resolved tokens
        with self.assertRaises(sp.StyleProfileError):
            sp.request_payload({"profile_id": "clean_tech", "version": 1})


class TypedEventsAndReplay(unittest.TestCase):
    def test_apply_sets_custom_caption_config_and_persists_resolved_tokens(self):
        tape = apply(video_one(), "dynamic_social", **{"caption.font_size": 68})
        view = tape.view
        self.assertEqual(view.style_profile["profile_id"], "dynamic_social")
        self.assertEqual(view.style_profile["overrides"], {"caption.font_size": 68})
        self.assertEqual(view.caption_style, "custom")
        self.assertEqual(view.caption_config, {
            "preset": "custom", "x_pct": 50, "y_pct": 76, "font_size": 68, "font_family": "Avenir Next",
            "text_color": "#FFFFFF", "outline_color": "#000000", "outline_size": 5, "background": False,
            "background_color": "#000000", "behavior": "kinetic", "emphasis_color": "#FFE14D", "font_weight": 800})
        self.assertEqual(validate_caption_config(view.caption_config), view.caption_config)
        stored = tape.as_dict()["commands"][-1]["payload"]
        self.assertEqual(stored["resolved"]["caption"]["font_size"], 68)
        self.assertFalse(view.approved)

    def test_replay_never_depends_on_future_builtin_changes(self):
        tape = apply(video_one(), "clean_tech", **{"palette.accent": "#FFCD65"})
        document = json.loads(json.dumps(tape.as_dict()))
        changed = copy.deepcopy(sp.BUILTINS)
        changed[("clean_tech", 1)]["tokens"]["caption"]["font_size"] = 72
        del changed[("editorial_explainer", 1)]
        with patch.dict(sp.BUILTINS, changed, clear=True):
            replayed = ProjectTape.from_dict(document)
        self.assertEqual(replayed.view, tape.view)
        self.assertEqual(replayed.view.caption_config["font_size"], 62)
        self.assertEqual(render(replayed), render(tape))

    def test_tampered_or_inconsistent_canonical_payloads_fail_closed(self):
        good = sp.request_payload({"profile_id": "clean_tech", "version": 1, "overrides": {"caption.font_size": 66}})
        base = video_one()
        cases = {
            "resolved disagrees with override": lambda p: p["resolved"]["caption"].__setitem__("font_size", 64),
            "missing resolved": lambda p: p.pop("resolved"),
            "unknown field": lambda p: p.__setitem__("css", "body{}"),
            "font path in resolved": lambda p: p["resolved"]["type"].__setitem__("primary_family", "/tmp/x.ttf"),
            "bad id": lambda p: p.__setitem__("profile_id", "../clean"),
            "bad version": lambda p: p.__setitem__("version", 0),
            "unknown override": lambda p: p["overrides"].__setitem__("caption.outline_size", 3),
        }
        for label, mutate in cases.items():
            payload = copy.deepcopy(good)
            mutate(payload)
            with self.subTest(label), self.assertRaises(ProjectFormatError):
                base.append("style.profile.apply", payload)

    def test_undo_redo_and_import_keep_overrides(self):
        before = video_one()
        tape = apply(before, "editorial_explainer", **{"caption.font_size": 60, "type.primary_family": "Georgia"})
        undone = tape.undo()
        self.assertIsNone(undone.view.style_profile)
        self.assertEqual(undone.view.caption_config, before.view.caption_config)
        self.assertEqual(render(undone), render(before))
        redone = undone.redo()
        self.assertEqual(redone.view, tape.view)
        imported = ProjectTape.from_dict(json.loads(json.dumps(redone.as_dict())))
        self.assertEqual(imported.view.style_profile["overrides"],
                         {"caption.font_size": 60, "type.primary_family": "Georgia"})
        self.assertEqual(render(imported), render(tape))
        # A cut after the style keeps the style (style is not anchored to clips).
        trimmed = imported.append("clip.trim", {"clip_id": "1" * 32, "start_ms": 0, "end_ms": 5000})
        self.assertEqual(trimmed.view.style_profile, imported.view.style_profile)

    def test_last_writer_wins_with_caption_commands(self):
        tape = apply(video_one())
        self.assertTrue(sp.caption_matches(tape.view.style_profile, tape.view.caption_config))
        restyled = tape.append("caption.style", {"style": "boxed"})
        self.assertEqual(restyled.view.caption_config, default_caption_config("boxed"))
        self.assertIsNotNone(restyled.view.style_profile)  # graphic tokens still apply
        self.assertFalse(sp.caption_matches(restyled.view.style_profile, restyled.view.caption_config))
        self.assertIsNone(sp.caption_matches(None, restyled.view.caption_config))

    def test_apply_without_captions_or_graphics_is_a_graceful_fallback(self):
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append(
            "clip.add", {"clip_id": "1" * 32, "source": {**A, "has_audio": False}, "start_ms": 0, "end_ms": 3000})
        styled = apply(tape, "dynamic_social")
        self.assertEqual(multi_output_captions(styled), [])
        self.assertEqual(styled.view.caption_config["behavior"], "kinetic")
        report = style_changes(tape, styled, duration_ms=3000)
        self.assertEqual(report["fallbacks"], ["no_captions_tokens_stored", "no_graphics_defaults_for_new_cards"])

    def test_v10_single_source_does_not_accept_the_command(self):
        media = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 5000, "has_audio": True}
        with self.assertRaises(ProjectFormatError):
            ProjectTape(media).append("style.profile.apply", sp.request_payload(
                {"profile_id": "clean_tech", "version": 1, "overrides": {}}))


class RendererParity(unittest.TestCase):
    def test_no_profile_keeps_legacy_output_exactly(self):
        tape = video_one()
        legacy = compose_graphics_ass(multi_output_captions(tape), multi_output_graphics(tape),
                                      style=tape.view.caption_style, settings=tape.view.caption_config)
        self.assertEqual(render(tape), legacy)
        self.assertIn("Style: Caption,Arial,64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H30000000,-1,", legacy)
        self.assertIn("Style: GraphicStat,Impact,64,", legacy)
        self.assertIn(r"\fad(180,160)", legacy)
        # Named presets still drive behaviour (kinetic entrance) with no new keys.
        kinetic = ass_document([{"id": "c" * 32, "start_ms": 0, "end_ms": 900, "text": "Ciao"}], style="kinetic")
        self.assertIn(r"\fscx86", kinetic)
        for preset, config in CAPTION_PRESETS.items():
            with self.subTest(preset=preset), self.assertRaises(ValueError):
                validate_caption_config({**config, "emphasis_color": "#FFCD65"})  # opt-in keys need custom

    def test_same_profile_on_two_timelines_yields_same_typography_colours_spacing(self):
        for ident in sp.PROFILE_IDS:
            with self.subTest(profile=ident):
                one, two = render(apply(video_one(), ident)), render(apply(video_two(), ident))
                self.assertEqual(styles(one), styles(two))
                self.assertEqual(render(apply(video_one(), ident)), one)  # deterministic
                tokens = sp.BUILTINS[(ident, 1)]["tokens"]
                caption = next(s for s in styles(one) if s.startswith("Style: Caption,"))
                weight = tokens["type"]["primary_weight"]
                bold = "-1" if weight == 700 else "0" if weight == 400 else str(weight)
                self.assertTrue(caption.startswith(
                    f"Style: Caption,{tokens['type']['primary_family']},{tokens['caption']['font_size']},"), caption)
                self.assertIn(f",{bold},0,0,0,100,100,", caption)
                accent = tokens["palette"]["accent"]
                key = f"&H00{accent[5:7]}{accent[3:5]}{accent[1:3]}"
                for ass in (one, two):  # emphasized words use the profile accent on both videos
                    self.assertIn("\\c" + key, ass)
                y = round(tokens["caption"]["y_pct"] * 1920 / 100)
                self.assertIn(f"\\pos(540,{y})", one)
                self.assertIn(f"\\pos(540,{y})", two)
                headline = next(s for s in styles(one) if s.startswith("Style: GraphicHeadline,"))
                self.assertTrue(headline.startswith(f"Style: GraphicHeadline,{tokens['type']['secondary_family']},"))
                m = tokens["motion"]["duration_ms"]
                self.assertIn(f"\\fad({m},{round(m * 0.9)})", one)                 # fade card on video one
                self.assertIn(f"\\fad({round(m * 0.55)},{round(m * 0.72)})", two)  # pop card on video two

    def test_dynamic_social_pulse_only_on_verified_timing(self):
        one = render(apply(video_one(), "dynamic_social"))
        two = render(apply(video_two(), "dynamic_social"))
        self.assertIn(r"\blur2", one)      # verified emphasized word -> kinetic pulse
        self.assertNotIn(r"\blur2", two)   # untimed cues: static colour only
        self.assertIn(r"\fscx86", two)     # phrase entrance is not a word clock

    def test_render_inputs_carry_the_profile_for_preview_export_and_range(self):
        tape = apply(video_one(), "editorial_explainer")
        _, _, options = SessionStudio._render_inputs(tape, {A["sha256"]: Path("/nonexistent/a.mp4")})
        self.assertEqual(options["graphic_style"], sp.graphic_style(tape.view.style_profile))
        self.assertEqual(options["caption_config"], tape.view.caption_config)
        _, _, legacy = SessionStudio._render_inputs(video_one(), {A["sha256"]: Path("/nonexistent/a.mp4")})
        self.assertIsNone(legacy["graphic_style"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_ffmpeg_libass_burns_profile_accent_and_numeric_weights(self):
        from pausio.media import ffmpeg_has_filter
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")
        cue = {"id": "c" * 32, "start_ms": 0, "end_ms": 1000, "text": "KEY WORD", "emphasis": [0]}
        counts = {}
        for ident in ("dynamic_social", "clean_tech"):  # weights 800 and 600 (numeric ASS Bold)
            config = sp.caption_config(sp.BUILTINS[(ident, 1)]["tokens"])
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "c.ass").write_text(ass_document([cue], settings=config), encoding="utf-8")
                frame = subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=1080x1920:d=1", "-vf", "ass=c.ass",
                     "-ss", "0.5", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                    cwd=tmp, check=True, capture_output=True, timeout=60).stdout
            pixels = [frame[i:i + 3] for i in range(0, len(frame), 3)]
            counts[ident] = (sum(1 for r, g, b in pixels if r > 230 and 200 < g < 240 and b < 120),   # #FFE14D
                             sum(1 for r, g, b in pixels if r < 140 and g > 180 and b > 200),         # #4DE3FF
                             sum(1 for r, g, b in pixels if r > 230 and g > 230 and b > 230))
        self.assertGreater(counts["dynamic_social"][0], 500)
        self.assertLess(counts["dynamic_social"][1], 50)
        self.assertGreater(counts["clean_tech"][1], 500)
        for ident, (_, _, white) in counts.items():
            self.assertGreater(white, 500, ident)  # "WORD" stays the profile text colour

    def test_renderer_rejects_unallowlisted_graphic_style(self):
        style = sp.graphic_style(apply(video_one()).view.style_profile)
        for bad in ({**style, "font_family": "/x.ttf"}, {**style, "font_weight": 900}, {**style, "motion_ms": 5},
                    {**style, "panel_color": "red"}, {**style, "extra": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compose_graphics_ass([], [], graphic_style=bad)


class PreviewAndDiscovery(unittest.TestCase):
    def test_dry_run_style_changes_are_text_free_and_complete(self):
        base = video_one()
        candidate = apply(base, "editorial_explainer", **{"caption.font_size": 60})
        report = style_changes(base, candidate, duration_ms=6000)
        self.assertEqual(report["profile"], {"before": None, "after": {
            "profile_id": "editorial_explainer", "version": 1, "overrides": {"caption.font_size": 60},
            "graphics_mapping": 1}})
        fields = {row["field"]: (row["before"], row["after"]) for row in report["fields"]}
        self.assertEqual(fields["caption.font_size"], (64, 60))
        self.assertEqual(fields["caption.background"], (False, True))
        self.assertEqual(fields["graphic.font_family"], (None, "Georgia"))
        self.assertEqual(report["density"]["graphics"], 1)
        self.assertEqual(report["fallbacks"], [])
        raw = json.dumps(report)
        for text in ("Ciao", "tutti", "Punto chiave"):
            self.assertNotIn(text, raw)
        self.assertIsNone(style_changes(base, base.append("caption.style", {"style": "boxed"}), duration_ms=6000))
        self.assertIn("style_changes", REPORT_KEYS)

    def test_edit_tape_expands_requests_and_rejects_client_resolved(self):
        studio = SessionStudio(None)
        base = video_one()
        with patch.object(SessionStudio, "_check_sources", return_value=None):
            tape = studio.edit_tape(None, "s", base, "style.profile.apply",
                                    {"profile_id": "clean_tech", "version": 1, "overrides": {}})
            self.assertEqual(tape.view.style_profile["resolved"], sp.BUILTINS[("clean_tech", 1)]["tokens"])
            for payload in ({**tape.as_dict()["commands"][-1]["payload"]},
                            {"profile_id": "clean_tech", "version": 1, "overrides": {"caption.font_size": 99}},
                            {"profile_id": "clean_tech", "version": 1, "overrides": {}, "html": "<b>"}):
                with self.subTest(payload=sorted(payload)), self.assertRaises(LibraryError):
                    studio.edit_tape(None, "s", base, "style.profile.apply", payload)

    def test_capabilities_expose_profiles_versions_overrides_and_bounds(self):
        report = capabilities_report()
        self.assertEqual(report["feature_flags"]["style_profiles"], {"available": True, "requires": ["studio_grant.edit"]})
        summary = report["multi_take"]["command_discovery"]["style_profiles"]
        self.assertEqual([(p["profile_id"], p["version"]) for p in summary["profiles"]],
                         [("clean_tech", 1), ("dynamic_social", 1), ("editorial_explainer", 1), ("editorial_tech", 1), ("ibrida_avorio", 1), ("moltisanti_signature", 1)])
        self.assertEqual(summary["overridable"]["caption.font_size"], [60, 72])
        self.assertEqual(set(summary["overridable"]), set(sp.OVERRIDABLE))
        d = descriptor("style.profile.apply")
        self.assertEqual(d["consent"], [])
        self.assertEqual(set(d["payload"]["properties"]["overrides"]["properties"]), set(sp.OVERRIDABLE))
        tokens = d["payload"]["properties"]["profile_id"]["x-profiles"]
        self.assertEqual(tokens["clean_tech@1"], sp.BUILTINS[("clean_tech", 1)]["tokens"])
        self.assertIn("style.profile.apply", report["multi_take"]["commands"])
        self.assertFalse(re.search(r"/Users/|\.ttf|\.otf|https?://", json.dumps(summary) + json.dumps(d)))


if __name__ == "__main__":
    unittest.main()
