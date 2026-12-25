"""SP-04: bounded editorial recipes, geometry-first checks and profile-token rendering.

Synthetic fixtures only. Covers deterministic recipe -> existing-command
expansion for every layout x beat, strict request validation, geometry and
fit errors, caption clearance, missing media fallback, replay/undo/import of
the expanded commands, SP-03 token rendering (graphics_mapping 2) with a
byte-identical legacy oracle, calibrated text width against real libass,
real FFmpeg frames at entry/mid/exit and the Studio/MCP dry-run surfaces.
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from pausio import scene_recipes as sr
from pausio import style_profiles as sp
from pausio.graphic_overlays import compose_graphics_ass
from pausio.project_commands import (MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape, multi_output_captions,
                                     multi_output_graphics)
from pausio.scene_templates import TEMPLATES
from pausio.text_fit import text_width

A = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 20_000, "has_audio": True}
B = {"sha256": "b" * 64, "filename": "b.mp4", "duration_ms": 20_000, "has_audio": True}
IMAGE = {"sha256": "f" * 64, "filename": "chart.png", "label": "chart.png", "role": "image", "width": 1200, "height": 800}
CUE = {"id": "c" * 32, "start_ms": 0, "end_ms": 9000, "text": "Una frase di prova abbastanza lunga"}
# Legacy oracle: SHA-256 of the ASS for every template x accent and graphic kind, without a
# profile and with each built-in profile at the SP-03 v1 mapping, computed on the SP-03 base
# commit (9cc87a2) before any SP-04 change. Must never change (saved histories).
LEGACY_DIGEST = "37a0c42d2a1cee1bbcbee7b747516dfeff756f24b1b4996b92517c64a061ebf3"


def tape(profile=None, mapping=2, captions=True, caption_y=None, second_clip=False):
    t = ProjectTape(MULTI_SOURCE_MEDIA).append(
        "clip.add", {"clip_id": "1" * 32, "source": A, "start_ms": 0, "end_ms": 10_000})
    if second_clip:
        t = t.append("clip.add", {"clip_id": "2" * 32, "source": B, "start_ms": 0, "end_ms": 5000})
    if captions:
        t = t.append("caption.sources.set", {"style": "social", "sources": [{"sha256": A["sha256"], "cues": [CUE]}]})
    if profile:
        t = t.append("style.profile.apply", sp.request_payload(
            {"profile_id": profile, "version": 1, "overrides": {}, "graphics_mapping": mapping}))
    if caption_y is not None:
        config = {**t.view.caption_config, "preset": "custom", "y_pct": caption_y}
        t = t.append("caption.configure", {"config": config})
    return t


def req(layout, beat, slots, start=1000, duration=None, motion=None):
    spec = sr.BEATS[beat]
    duration = duration or max(spec["recommended_ms"], sr.LAYOUTS[layout].get("min_duration_ms", 0))
    duration = min(duration, sr.LAYOUTS[layout].get("max_duration_ms", duration))
    body = {"recipe_version": 1, "layout": layout, "beat": beat, "start_ms": start, "duration_ms": duration,
            "slots": slots}
    if motion:
        body["motion"] = motion
    return body


SLOTS = {
    "hook": {"title": "Il rischio è nei permessi"},
    "keyword": {"keyword": "Permessi"},
    "lower_third": {"name": "Ada Rossi", "role": "Ricercatrice di sicurezza"},
    "takeaway": {"text": "Controlla cosa autorizzi"},
    "concept_comparison": {"left_label": "PRIMA", "left_text": "Scrivere codice",
                           "right_label": "OGGI", "right_text": "Progettare e verificare"},
    "process": {"heading": "COME FUNZIONA", "step_one": "Requisiti",
                "step_two": "Codice", "step_three": "Verifica"},
    "evidence": {"source": "Rapporto annuale", "date": "2024-03", "claim": "Segreti in repo pubblici"},
    "stat": {"value": "1.379", "unit": "segreti", "source": "Rapporto annuale", "date": "2024"},
    "comparison": {"left_label": "2023", "left_value": "312", "right_label": "2024", "right_value": "1.379",
                   "source": "Rapporto annuale", "date": "2024"},
}
SPLIT = {"value": "70%", "unit": "Copertura", "context": "Come funziona davvero", "point_one": "Apri il progetto",
         "point_two": "Analizza i dati", "point_three": "Controlla", "source": "Report", "date": "2024"}


def combos():
    for layout, spec in sr.LAYOUTS.items():
        for beat in spec["beats"]:
            slots = dict(SLOTS[beat])
            if layout == "intentional_split":
                slots = dict(SPLIT)
            elif layout == "fullframe_evidence_then_speaker" and beat == "stat":
                slots["context"] = "Cosa ha trovato la ricerca"
            yield layout, beat, slots


def apply_all(t, commands):
    for c in commands:
        t = t.append(c["type"], copy.deepcopy(c["payload"]))
    return t


def render(t):
    return compose_graphics_ass(multi_output_captions(t), multi_output_graphics(t), style=t.view.caption_style,
                                settings=t.view.caption_config, scenes=list(t.view.scene_templates),
                                output_ms=sum(c["end_ms"] - c["start_ms"] for c in t.view.clips),
                                graphic_style=sp.graphic_style(t.view.style_profile))


class RecipeExpansion(unittest.TestCase):
    def test_every_layout_and_beat_is_deterministic_and_replays(self):
        for profile in (None, "clean_tech", "editorial_explainer"):
            base = tape(profile)
            ctx = sr.context(base, assets=[IMAGE])
            for layout, beat, slots in combos():
                with self.subTest(profile=profile, layout=layout, beat=beat):
                    one = sr.expand(req(layout, beat, slots), ctx)
                    two = sr.expand(req(layout, beat, slots), sr.context(tape(profile), assets=[IMAGE]))
                    self.assertEqual(one, two)
                    self.assertTrue(one["commands"])
                    self.assertEqual(json.loads(json.dumps(one)), one)  # plain JSON
                    self.assertTrue(set(c["type"] for c in one["commands"])
                                    <= {"graphic.overlay.add", "scene.template.add", "image.overlay.add"})
                    errors = [i for i in one["issues"] if i["severity"] == "error"]
                    self.assertEqual(errors, [], one["issues"])
                    edited = apply_all(base, one["commands"])
                    # Replay, import and undo are those of the ordinary commands.
                    self.assertEqual(ProjectTape.from_dict(json.loads(json.dumps(edited.as_dict()))).view, edited.view)
                    undone = edited
                    for _ in one["commands"]:
                        undone = undone.undo()
                    self.assertEqual(undone.view, base.view)
                    render(edited)  # renderer accepts every generated row

    def test_expected_command_shapes_per_layout(self):
        ctx = sr.context(tape("dynamic_social"), assets=[IMAGE])
        kinds = {}
        for layout, beat, slots in combos():
            kinds[(layout, beat)] = [c["type"] for c in sr.expand(req(layout, beat, slots), ctx)["commands"]]
        self.assertEqual(kinds[("speaker_only", "hook")], ["graphic.overlay.add"])
        self.assertEqual(kinds[("speaker_only", "lower_third")], ["graphic.overlay.add"] * 2)
        self.assertEqual(kinds[("fullframe_evidence_then_speaker", "stat")], ["scene.template.add"])
        self.assertEqual(kinds[("intentional_split", "stat")], ["scene.template.add"])
        with_image = sr.expand(req("speaker_corner_evidence", "evidence", {**SLOTS["evidence"], "image": IMAGE["sha256"]}),
                               ctx)
        self.assertEqual([c["type"] for c in with_image["commands"]],
                         ["image.overlay.add", "graphic.overlay.add", "graphic.overlay.add"])
        split = sr.expand(req("intentional_split", "stat", SPLIT), ctx)
        scene = split["commands"][0]["payload"]["scene"]
        self.assertEqual((scene["template"], scene["accent"], scene["content"]["progress_pct"]), ("dashboard_split", "profile", 70))
        self.assertIn("split_crops_speaker", [i["code"] for i in split["issues"]])
        full = sr.expand(req("fullframe_evidence_then_speaker", "stat",
                             {**SLOTS["stat"], "context": "Cosa ha trovato la ricerca"}), ctx)
        content = full["commands"][0]["payload"]["scene"]["content"]
        self.assertEqual((content["number"], content["detail"], content["source_note"]),
                         ("1.379", "Fonte: Rapporto annuale", "Data: 2024"))

    def test_static_fallback_and_layer_order(self):
        ctx = sr.context(tape("clean_tech"))
        moving = sr.expand(req("speaker_only", "keyword", SLOTS["keyword"]), ctx)
        still = sr.expand(req("speaker_only", "keyword", SLOTS["keyword"], motion="static"), ctx)
        self.assertEqual(moving["commands"][0]["payload"]["graphic"]["animation"], "pop")
        self.assertEqual(still["commands"][0]["payload"]["graphic"]["animation"], "fade")
        self.assertTrue(still["static_fallback"])
        self.assertEqual(moving["layer_order"]["bottom_to_top"],
                         ["speaker_video", "image_overlay", "captions", "graphic_overlay"])
        scene = sr.expand(req("fullframe_evidence_then_speaker", "stat",
                              {**SLOTS["stat"], "context": "Contesto"}, duration=3000), ctx)
        self.assertTrue(scene["layer_order"]["captions_above_graphics"])
        timing = moving["geometry"]["timing"]
        self.assertEqual(timing["entrance_ms"], 220)  # clean_tech motion.duration_ms
        self.assertEqual(timing["entrance_ms"] + timing["hold_ms"] + timing["exit_ms"], moving["request"]["duration_ms"])

    def test_strict_requests_fail_closed(self):
        ctx = sr.context(tape())
        bad = [
            req("speaker_only", "hook", {"title": "x", "script": "rm"}),          # unknown slot
            req("speaker_only", "evidence", SLOTS["evidence"]),                    # beat not in layout
            req("speaker_corner_evidence", "evidence", {"source": "x"}),            # date required
            req("speaker_corner_evidence", "evidence", {"source": "x", "date": "ieri"}),
            req("speaker_corner_evidence", "evidence", {"source": "x", "date": "2024", "image": "../a.png"}),
            req("intentional_split", "stat", {**SPLIT, "value": "1.379"}),          # split needs a percent
            req("speaker_corner_evidence", "stat", {**SLOTS["stat"], "point_one": "x"}),
            req("speaker_only", "hook", {"title": "a\nb"}),
            req("speaker_only", "hook", SLOTS["hook"], duration=60_000),
            {**req("speaker_only", "hook", SLOTS["hook"]), "html": "<b>"},
            {**req("speaker_only", "hook", SLOTS["hook"]), "recipe_version": 2},
            req("fullframe_evidence_then_speaker", "stat", SLOTS["stat"]),          # context required
        ]
        for body in bad:
            with self.subTest(body=body), self.assertRaises(sr.RecipeError):
                sr.expand(body, ctx)


class Geometry(unittest.TestCase):
    def codes(self, result):
        return {i["code"]: i["severity"] for i in result["issues"]}

    def test_text_fit_shrinks_then_reports_overflow(self):
        ctx = sr.context(tape("dynamic_social"))
        long = sr.expand(req("speaker_only", "hook", {"title": "Il permesso persistente è il vero rischio"}), ctx)
        fit = long["geometry"]["text_fit"][0]
        self.assertLessEqual(fit["width_px"], fit["max_width_px"])
        self.assertIn("text_shrunk_to_fit", long["fallbacks"])
        self.assertLess(long["commands"][0]["payload"]["graphic"]["font_size"], 79)
        wide = sr.expand(req("speaker_only", "hook", {"title": "W" * 42}), ctx)
        self.assertEqual(self.codes(wide)["text_overflow"], "error")
        self.assertFalse(wide["ok"])
        number = sr.expand(req("fullframe_evidence_then_speaker", "stat",
                               {**SLOTS["stat"], "value": "1.379.000.000", "context": "Contesto"}), ctx)
        self.assertEqual(self.codes(number)["text_overflow"], "error")
        self.assertIn("number", [f["field"] for f in number["geometry"]["text_fit"] if f["status"] == "overflow"])

    def test_safe_area_comes_from_the_profile(self):
        default = sr.expand(req("speaker_only", "hook", SLOTS["hook"]), sr.context(tape()))
        social = sr.expand(req("speaker_only", "hook", SLOTS["hook"]), sr.context(tape("dynamic_social")))
        self.assertEqual(default["geometry"]["safe_area_source"], "default")
        self.assertEqual(social["geometry"]["safe_area_source"], "style_profile")
        self.assertEqual(social["geometry"]["safe_area_px"]["bottom_px"], round(1920 * 0.82))
        for result in (default, social):
            layer = result["layers"][0]
            self.assertGreaterEqual(layer["box_px"]["y"], result["geometry"]["safe_area_px"]["top_px"])
            self.assertGreaterEqual(layer["box_px"]["x"], result["geometry"]["safe_area_px"]["side_px"])
            self.assertEqual(result["geometry"]["face"], {"status": "unknown", "reason": "no_face_data"})

    def test_caption_clearance_uses_the_caption_config(self):
        lower = req("speaker_only", "lower_third", SLOTS["lower_third"])
        clear = sr.expand(lower, sr.context(tape("clean_tech")))
        self.assertEqual(clear["geometry"]["captions"]["status"], "checked")
        self.assertEqual(clear["geometry"]["captions"]["overlapping_command_indexes"], [])
        raised = sr.expand(lower, sr.context(tape("clean_tech", caption_y=62)))
        self.assertEqual(self.codes(raised)["caption_overlap"], "error")
        self.assertFalse(raised["ok"])
        self.assertEqual(sr.validation_errors(raised)[0]["code"], "recipe_caption_overlap")
        none = sr.expand(lower, sr.context(tape("clean_tech", captions=False)))
        self.assertEqual(none["geometry"]["captions"]["status"], "no_captions")
        later = sr.expand(req("speaker_only", "hook", SLOTS["hook"], start=9200, duration=1200),
                          sr.context(tape("clean_tech")))
        self.assertEqual(later["geometry"]["captions"]["status"], "no_cues_in_window")
        # Full-screen template text under the caption band is a warning (captions draw on top).
        full = sr.expand(req("fullframe_evidence_then_speaker", "stat", {**SLOTS["stat"], "context": "Contesto"}),
                         sr.context(tape("clean_tech", caption_y=68)))
        self.assertEqual(self.codes(full).get("caption_over_scene_text"), "warning")

    def test_missing_media_fallback_and_image_box(self):
        slots = {**SLOTS["evidence"], "image": "e" * 64}
        missing = sr.expand(req("speaker_corner_evidence", "evidence", slots), sr.context(tape("clean_tech"), assets=[]))
        self.assertIn("missing_media_text_card", missing["fallbacks"])
        self.assertNotIn("image.overlay.add", [c["type"] for c in missing["commands"]])
        texts = [c["payload"]["graphic"]["text"] for c in missing["commands"]]
        self.assertIn("Fonte: Rapporto annuale · 2024-03", texts)
        self.assertFalse(any("screenshot" in t.lower() or "schermata" in t.lower() for t in texts))
        present = sr.expand(req("speaker_corner_evidence", "evidence", {**slots, "image": IMAGE["sha256"]}),
                            sr.context(tape("clean_tech"), assets=[IMAGE]))
        box = present["layers"][0]["box_px"]
        safe = present["geometry"]["safe_area_px"]
        self.assertEqual(present["layers"][0]["layer"], "image_overlay")
        self.assertEqual((box["w"], box["h"]), (432, 288))
        self.assertGreaterEqual(box["y"], safe["top_px"])
        self.assertLessEqual(box["x"] + box["w"], 1080 - safe["side_px"])
        self.assertNotIn("outside_safe_area", self.codes(present))
        self.assertTrue(present["ok"], present["issues"])

    def test_cut_crossing_scene_overlap_and_motion_cap(self):
        t = tape("clean_tech", second_clip=True)
        crossing = sr.expand(req("speaker_only", "hook", SLOTS["hook"], start=9000), sr.context(t))
        self.assertEqual(self.codes(crossing)["beat_crosses_cut"], "error")
        scene = sr.expand(req("fullframe_evidence_then_speaker", "stat", {**SLOTS["stat"], "context": "C"}), sr.context(t))
        busy = apply_all(t, scene["commands"])
        again = sr.expand(req("fullframe_evidence_then_speaker", "stat", {**SLOTS["stat"], "context": "D"}, start=2000),
                          sr.context(busy))
        self.assertEqual(self.codes(again)["scene_overlap"], "error")
        zoomed = t.append("video.transform.add", {"effect": {
            "id": "9" * 32, "segment_id": "1" * 32, "start_ms": 500, "end_ms": 3000, "kind": "slow_push",
            "start_scale_pct": 100, "end_scale_pct": 110, "anchor_x_pct": 50, "anchor_y_pct": 40}})
        motion = sr.expand(req("speaker_only", "keyword", SLOTS["keyword"]), sr.context(zoomed))
        self.assertEqual(self.codes(motion)["motion_overlap"], "warning")
        self.assertEqual(motion["geometry"]["motion_overlaps"], 1)

    def test_applying_twice_is_rejected_by_the_reducer(self):
        t = tape("clean_tech")
        result = sr.expand(req("speaker_only", "hook", SLOTS["hook"]), sr.context(t))
        once = apply_all(t, result["commands"])
        with self.assertRaises(ProjectFormatError):  # stable IDs: a duplicate apply fails closed
            apply_all(once, result["commands"])


class ProfileTokenRendering(unittest.TestCase):
    @staticmethod
    def legacy_documents():
        cue = [{"id": "c" * 32, "start_ms": 0, "end_ms": 4000, "text": "Una frase di prova"}]
        out, styles = {}, {"none": None}
        legacy_profiles = ("clean_tech", "dynamic_social", "editorial_explainer")
        legacy_templates = ("code_highlight", "code_inspector", "dashboard_split", "floating_insight",
                            "metric_spotlight", "permission_dialog", "permission_mock", "stat_reveal")
        for ident in legacy_profiles:
            styles[ident] = sp.graphic_style({"resolved": sp.resolve(ident, 1, {})})
        for sname, style in styles.items():
            kw = {"graphic_style": style} if style else {}
            for i, name in enumerate(legacy_templates):
                spec = TEMPLATES[name]
                for accent in ("mint", "orange"):
                    scene = {"id": f"{i:032x}", "template": name, "start_ms": 0,
                             "duration_ms": max(spec.get("min_duration_ms", 2500), 3000), "accent": accent,
                             "content": {f["key"]: f["default"] for f in spec["fields"]}}
                    out[f"{sname}/{name}/{accent}"] = compose_graphics_ass(cue, [], scenes=[scene], output_ms=4000, **kw)
            for kind, anim in (("headline", "fade"), ("stat", "pop"), ("code", "slide"), ("tip", "fade")):
                g = {"id": "b" * 32, "segment_id": "e" * 32, "start_ms": 0, "end_ms": 2500, "text": "Testo 1.379",
                     "kind": kind, "animation": anim, "x_pct": 50, "y_pct": 24, "font_size": 64, "color": "#FFC69F"}
                out[f"{sname}/graphic/{kind}"] = compose_graphics_ass(cue, [g], **kw)
        return out

    def test_editorial_tech_recipes_emit_overlay_scenes(self):
        t = tape("editorial_tech")
        ctx = sr.context(t)
        comp = sr.expand(req("speaker_only", "concept_comparison", SLOTS["concept_comparison"]), ctx)
        self.assertTrue(comp["ok"], comp["issues"])
        self.assertEqual(comp["commands"][0]["type"], "scene.template.add")
        self.assertEqual(comp["commands"][0]["payload"]["scene"]["template"], "comparison_card")
        self.assertEqual(comp["layers"][0]["box_px"], {"x": 64, "y": 156, "w": 952, "h": 460})
        proc = sr.expand(req("speaker_only", "process", SLOTS["process"]), ctx)
        self.assertTrue(proc["ok"], proc["issues"])
        self.assertEqual(proc["commands"][0]["payload"]["scene"]["template"], "process_flow")
        self.assertEqual(proc["layers"][0]["box_px"], {"x": 64, "y": 156, "w": 952, "h": 400})
        structured = sr.expand(req("speaker_only", "takeaway", {
            "text": "Progetta. Verifica.", "kicker": "DA RICORDARE",
            "subline": "Il valore non è scrivere più codice"}), ctx)
        self.assertTrue(structured["ok"], structured["issues"])
        self.assertEqual(structured["commands"][0]["payload"]["scene"]["template"], "takeaway_card")
        self.assertEqual(structured["layers"][0]["box_px"], {"x": 64, "y": 156, "w": 952, "h": 360})
        too_long = sr.expand(req("speaker_only", "takeaway", {
            "text": "A" * 45, "kicker": "DA RICORDARE"}), ctx)
        self.assertFalse(too_long["ok"])
        self.assertTrue(any(i["code"] == "slot_too_long" for i in too_long["issues"]))
        plain = sr.expand(req("speaker_only", "takeaway", SLOTS["takeaway"]), ctx)
        self.assertEqual(plain["commands"][0]["type"], "graphic.overlay.add")

    def test_modular_placement_and_fit_are_shared_and_replayed(self):
        from pausio import montage_layout as ml
        base = tape("editorial_tech", captions=False)
        slots = {**SLOTS["concept_comparison"], "y_offset_pct": 35, "scale_pct": 85}
        result = sr.expand(req("speaker_only", "concept_comparison", slots), sr.context(base))
        self.assertTrue(result["ok"], result["issues"])
        scene = result["commands"][0]["payload"]["scene"]
        self.assertEqual(scene["content"]["y_offset_pct"], 35)
        self.assertEqual(scene["content"]["scale_pct"], 85)
        edited = apply_all(base, result["commands"])
        self.assertEqual(ProjectTape.from_dict(edited.as_dict()).view, edited.view)
        box = result["layers"][0]["box_px"]
        self.assertEqual(box["y"], 828)
        row = next(r for r in ml.elements(edited)[0] if r["kind"] == "scene_card")
        self.assertEqual(row["rect"], (box["x"], box["y"], box["x"]+box["w"], box["y"]+box["h"]+28))
        self.assertEqual({x["field"] for x in result["geometry"]["text_fit"]},
                         {"left_label", "left_text", "right_label", "right_text"})
        self.assertNotEqual(render(edited), render(apply_all(base, sr.expand(
            req("speaker_only", "concept_comparison", SLOTS["concept_comparison"]),
            sr.context(base))["commands"])))
        for key, bad in (("scale_pct", 79), ("y_offset_pct", 46), ("scale_pct", True)):
            with self.assertRaises(sr.RecipeError):
                sr.expand(req("speaker_only", "concept_comparison", {**slots, key: bad}), sr.context(base))

    def test_long_unbreakable_modular_text_is_reported_in_dry_run_and_readiness(self):
        from pausio import montage_layout as ml
        t = tape("editorial_tech", captions=False)
        s = {**SLOTS["concept_comparison"], "left_text": "W"*34}
        result = sr.expand(req("speaker_only", "concept_comparison", s), sr.context(t))
        self.assertFalse(result["ok"])
        self.assertTrue(any(i["code"] == "text_overflow" for i in result["issues"]))
        # A manually authored scene still receives the same D3 numeric diagnostic.
        edited = apply_all(t, result["commands"])
        warnings, summary = ml.preflight(edited)
        self.assertEqual(summary["text_overflow"], 1)
        self.assertNotIn("W"*34, json.dumps(warnings))
        self.assertTrue(any(i["code"] == "layout_text_overflow" for i in warnings))

    def test_takeaway_does_not_repeat_the_title_when_subline_is_omitted(self):
        t = tape("editorial_tech")
        result = sr.expand(req("speaker_only", "takeaway", {
            "text": "Progetta. Verifica.", "kicker": "DA RICORDARE"}), sr.context(t))
        self.assertTrue(result["ok"], result["issues"])
        content = result["commands"][0]["payload"]["scene"]["content"]
        self.assertNotIn("subline", content)
        self.assertEqual(render(apply_all(t, result["commands"])).count("Progetta. Verifica."), 1)

    def test_no_profile_and_v1_profiles_are_byte_identical_to_sp03(self):
        digest = hashlib.sha256(json.dumps(self.legacy_documents(), sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest, LEGACY_DIGEST)

    def test_stored_v1_event_keeps_v1_mapping_on_replay(self):
        v1 = tape("clean_tech", mapping=1)
        self.assertNotIn("graphics_mapping", v1.as_dict()["commands"][-1]["payload"])
        self.assertNotIn("mapping", sp.graphic_style(v1.view.style_profile))
        replayed = ProjectTape.from_dict(json.loads(json.dumps(v1.as_dict())))
        self.assertEqual(sp.graphic_style(replayed.view.style_profile), sp.graphic_style(v1.view.style_profile))
        v2 = tape("clean_tech")
        self.assertEqual(v2.as_dict()["commands"][-1]["payload"]["graphics_mapping"], 2)
        style = sp.graphic_style(v2.view.style_profile)
        self.assertEqual((style["easing"], style["corner_radius_px"], style["spacing_px"], style["accent_color"]),
                         ("ease_out", 12, 16, "#4DE3FF"))
        for bad in (1, 3, "2", True):
            payload = {**v2.as_dict()["commands"][-1]["payload"], "graphics_mapping": bad}
            with self.subTest(bad=bad), self.assertRaises(ProjectFormatError):
                tape().append("style.profile.apply", payload)

    def test_same_recipe_under_two_profiles_differs_only_in_tokens(self):
        body = req("speaker_corner_evidence", "stat", SLOTS["stat"])
        token_keys = {"x_pct", "y_pct", "font_size", "color"}
        results = {p: sr.expand(body, sr.context(tape(p))) for p in ("clean_tech", "dynamic_social")}
        stripped = [[{k: v for k, v in c["payload"]["graphic"].items() if k not in token_keys}
                     for c in r["commands"]] for r in results.values()]
        self.assertEqual(stripped[0], stripped[1])  # same IDs, text, kind, animation, timing, anchoring
        colours = [[c["payload"]["graphic"]["color"] for c in r["commands"]] for r in results.values()]
        self.assertEqual(colours, [["#FFFFFF", "#4DE3FF"], ["#FFFFFF", "#FFE14D"]])  # text, then accent
        ass = {p: render(apply_all(tape(p), r["commands"])) for p, r in results.items()}
        self.assertNotEqual(ass["clean_tech"], ass["dynamic_social"])
        for profile, document in ass.items():
            tokens = sp.BUILTINS[(profile, 1)]["tokens"]
            self.assertIn(r"\p1", document)                              # rounded panel drawing
            r = tokens["layout"]["corner_radius_px"]
            self.assertIn(f"m {r} 0 l", document)                       # corner radius token
            self.assertIn(r"\1a&HFF&\t(0,", document)                   # eased panel fade-in
            self.assertIn(f"\\fn{tokens['type']['secondary_family']}", document)

    def test_scene_accent_profile_follows_the_palette(self):
        body = req("fullframe_evidence_then_speaker", "stat", {**SLOTS["stat"], "context": "Contesto"})
        documents = {}
        for profile in ("clean_tech", "dynamic_social"):
            t = tape(profile)
            commands = sr.expand(body, sr.context(t))["commands"]
            self.assertEqual(commands[0]["payload"]["scene"]["accent"], "profile")
            documents[profile] = render(apply_all(t, commands))
            accent = sp.BUILTINS[(profile, 1)]["tokens"]["palette"]["accent"]
            self.assertIn("&H00" + accent[5:7] + accent[3:5] + accent[1:3], documents[profile])
        # No profile: "profile" falls back to mint; v1 profile: recipes emit mint.
        legacy = sr.expand(body, sr.context(tape("clean_tech", mapping=1)))
        self.assertEqual(legacy["commands"][0]["payload"]["scene"]["accent"], "mint")
        self.assertIn("profile_accent_needs_graphics_mapping_2", legacy["fallbacks"])
        # v10 single-take keeps the strict mint/orange enum.
        single = ProjectTape({"filename": "a.mp4", "sha256": "d" * 64, "duration_ms": 10_000, "has_audio": True})
        single = single.append("timeline.keep_all", {})
        scene = {"id": "a" * 32, "template": "floating_insight", "start_ms": 0, "duration_ms": 1500, "accent": "profile",
                 "content": {f["key"]: f["default"] for f in TEMPLATES["floating_insight"]["fields"]}}
        with self.assertRaises(ProjectFormatError):
            single.append("scene.template.add", {"scene": scene})


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
class RealFrames(unittest.TestCase):
    FIX = "color=c=0x55606B:s=1080x1920:d=6"

    def setUp(self):
        from pausio.media import ffmpeg_has_filter
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")

    def frame(self, ass, seconds):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.ass").write_text(ass, encoding="utf-8")
            raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", self.FIX, "-vf", "ass=a.ass",
                                  "-ss", f"{seconds:.3f}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                 cwd=tmp, check=True, capture_output=True, timeout=60).stdout
        return [raw[i:i + 3] for i in range(0, len(raw), 3)]

    @staticmethod
    def count(pixels, color, tolerance=40, rows=None):
        r0, g0, b0 = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        lo, hi = rows or (0, 1920)
        return sum(1 for n, (r, g, b) in enumerate(pixels[lo * 1080:hi * 1080])
                   if abs(r - r0) < tolerance and abs(g - g0) < tolerance and abs(b - b0) < tolerance)

    def test_corner_stat_recipe_entry_mid_exit(self):
        t = tape("dynamic_social")
        result = sr.expand(req("speaker_corner_evidence", "stat", SLOTS["stat"], start=1000, duration=2800), sr.context(t))
        ass = render(apply_all(t, result["commands"]))
        accent = "#FFE14D"
        before = self.count(self.frame(ass, 0.5), accent, rows=(150, 700))
        entry = self.count(self.frame(ass, 1.06), accent, rows=(150, 700))
        mid = self.count(self.frame(ass, 2.4), accent, rows=(150, 700))
        exit_ = self.count(self.frame(ass, 3.78), accent, rows=(150, 700))
        after = self.count(self.frame(ass, 4.2), accent, rows=(150, 700))
        self.assertGreater(mid, 800)            # accent number visible in the upper band
        self.assertLess(entry, mid)             # still fading in
        self.assertLess(exit_, mid)             # fading out
        self.assertEqual((before, after), (0, 0))
        mid_frame = self.frame(ass, 2.4)
        panel = sp.BUILTINS[("dynamic_social", 1)]["tokens"]["palette"]["background"]
        self.assertGreater(self.count(mid_frame, panel, tolerance=24, rows=(150, 700)), 2000)  # profile panel

    def test_fullframe_metric_recipe_entry_mid_exit(self):
        t = tape("editorial_explainer")
        result = sr.expand(req("fullframe_evidence_then_speaker", "stat", {**SLOTS["stat"], "context": "Cosa ha trovato"},
                               start=1000, duration=3000), sr.context(t))
        ass = render(apply_all(t, result["commands"]))
        paper = "#F4F2ED"
        mid = self.frame(ass, 2.5)
        self.assertGreater(self.count(mid, paper, tolerance=12), 1080 * 1920 * 0.6)  # takeover is on
        self.assertGreater(self.count(mid, "#FFCD65", tolerance=30, rows=(100, 140)), 2000)  # profile accent bar
        self.assertLess(self.count(self.frame(ass, 1.03), paper, tolerance=12), 1080 * 1920 * 0.6)  # fading in
        # Back to the speaker: only caption anti-aliasing can be near-white, never the paper backdrop.
        self.assertLess(self.count(self.frame(ass, 4.3), paper, tolerance=12), 1080 * 1920 * 0.01)
        self.assertGreater(len({bytes(p) for p in mid[::997]}), 3)  # not a flat/black frame

    def test_text_width_estimate_is_conservative_against_libass(self):
        from pausio.captions import CAPTION_FONTS
        sample = "Il rischio è nei PERMESSI 1.379"

        def measure(family, bold):
            ass = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n[V4+ Styles]\n"
                       "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                       "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                       "Alignment, MarginL, MarginR, MarginV, Encoding\n"
                       f"Style: S,{family},48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,{bold},0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n"
                       "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                       f"Dialogue: 0,0:00:00.00,0:00:06.00,S,,0,0,0,,{{\\pos(20,900)}}{sample}\n")
            pixels = self.frame(ass, 0.5)
            cols = {n % 1080 for n, (r, g, b) in enumerate(pixels) if r > 200 and g > 200 and b > 200}
            return max(cols) - min(cols) + 1

        # The table is calibrated on the macOS system fonts Pausio renders with.
        # Where libass substitutes a family (e.g. Linux CI without Avenir Next),
        # the drawn glyphs are another font's, so only resolved families are checked.
        substitute = {bold: measure("PausioNoSuchFontFamily", bold) for bold in ("0", "-1")}
        checked = 0
        for family in CAPTION_FONTS:
            for weight, bold in ((400, "0"), (700, "-1")):
                actual = measure(family, bold)
                with self.subTest(family=family, weight=weight):
                    if actual == substitute[bold]:
                        self.skipTest(f"{family} is not installed here; libass substitutes it")
                    estimate = text_width(sample, family, 48, weight=weight)
                    self.assertGreaterEqual(estimate, actual)
                    self.assertLessEqual(estimate, actual * 1.3)
                    checked += 1
        self.assertGreater(checked, 0, "no allowlisted font is resolved by libass on this machine")


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class DryRunSurfaces(unittest.TestCase):
    """Studio command-dry-run {recipe} and MCP pausio_validate_montage_edits {recipe}."""

    def setUp(self):
        try:
            from test_studio_command_editor import StudioCommandDryRun
        except ModuleNotFoundError:
            from tests.test_studio_command_editor import StudioCommandDryRun
        for name in ("req", "post", "state", "upload", "command", "tape"):
            setattr(self, name, getattr(StudioCommandDryRun, name).__get__(self))
        self._base = StudioCommandDryRun
        StudioCommandDryRun.setUp(self)

    def tearDown(self):
        self._base.tearDown(self)

    def body(self, recipe):
        return {"session": "shoot", "variant": "angle-a", "revision": self.p["revision"], "recipe": recipe}

    def test_studio_dry_run_expands_validates_and_applies_unchanged(self):
        before = self.tape()
        state = self.state()["project"]
        self.assertEqual(state["recipe_catalog"]["format"], sr.FORMAT)
        result = self.post("command-dry-run", self.body(req("speaker_only", "hook", SLOTS["hook"], start=200,
                                                            duration=1200)))
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["persisted"])
        self.assertEqual(result["commands"], 1)
        self.assertEqual(result["recipe"]["commands"][0]["type"], "graphic.overlay.add")
        self.assertEqual(self.tape(), before)  # nothing persisted
        applied = self.post("command-batch", {"session": "shoot", "variant": "angle-a", "revision": self.p["revision"],
                                              "commands": result["recipe"]["commands"]})["project"]
        self.assertEqual(applied["graphic_overlays"], [result["recipe"]["commands"][0]["payload"]["graphic"]])
        undone = self.command(applied, "history.undo", {})
        self.assertEqual(undone["graphic_overlays"], [])

    def test_recipe_dry_run_keeps_speech_integrity_and_style_changes(self):
        # Integration SP-01/SP-03/SP-04: one REPORT_KEYS set; recipe requests get the same facts.
        from pausio.montage_batch import REPORT_KEYS
        self.assertTrue({"speech_integrity", "style_changes", "recipe"} <= set(REPORT_KEYS))
        result = self.post("command-dry-run", self.body(req("speaker_only", "hook", SLOTS["hook"], start=200,
                                                            duration=1200)))
        self.assertTrue(result["ok"], result)
        self.assertIsInstance(result["speech_integrity"], dict)
        self.assertIn("style_changes", result)  # null: the recipe changes no style profile
        plain = self.post("command-dry-run", {"session": "shoot", "variant": "angle-a", "revision": self.p["revision"],
                                              "commands": result["recipe"]["commands"]})
        self.assertIsNone(plain["recipe"])
        self.assertEqual(plain["speech_integrity"], result["speech_integrity"])
        crossing = self.post("command-dry-run", self.body(req("speaker_only", "hook", SLOTS["hook"], start=1000,
                                                              duration=1200)))
        self.assertFalse(crossing["ok"])
        self.assertIsInstance(crossing["recipe"], dict)  # geometry issues stay visible next to the facts

    def test_geometry_errors_join_errors_and_bad_requests_fail(self):
        crossing = self.post("command-dry-run", self.body(req("speaker_only", "hook", SLOTS["hook"], start=1000,
                                                              duration=1200)))
        self.assertFalse(crossing["ok"])
        self.assertIn("recipe_beat_crosses_cut", [e["code"] for e in crossing["errors"]])
        self.post("command-dry-run", self.body({"layout": "speaker_only"}), expected=400)
        both = {**self.body(req("speaker_only", "hook", SLOTS["hook"])), "commands": []}
        self.post("command-dry-run", both, expected=400)

    def test_mcp_validate_accepts_a_recipe_under_the_grant(self):
        from pausio.local_mcp import StudioClient, call_tool
        client = StudioClient(self.server.server_port)
        grant = dict(session="shoot", assets=[self.ta, self.tb], text=True, prepare=False, variant="angle-a", edit=True)
        status, raw = self.req("POST", "/api/library/grant-session", grant, {"Origin": "http://" + self.host})
        self.assertEqual(status, 200, raw)
        scope = call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        templates = call_tool("pausio_get_scene_templates", {}, client)
        self.assertEqual(templates["recipes"]["recipe_version"], 1)
        recipe = req("speaker_only", "keyword", SLOTS["keyword"], start=100, duration=1200)
        result = call_tool("pausio_validate_montage_edits",
                           {"scope": scope, "variant": "angle-a", "revision": self.p["revision"], "recipe": recipe}, client)
        self.assertTrue(result["ok"], result)
        studio = self.post("command-dry-run", self.body(recipe))
        self.assertEqual(result["recipe"], studio["recipe"])  # same expansion for UI and MCP
        staged = call_tool("pausio_stage_montage_edits", {"scope": scope, "variant": "angle-a",
                                                          "revision": self.p["revision"],
                                                          "commands": result["recipe"]["commands"]}, client)
        self.assertFalse(staged["applied"])


if __name__ == "__main__":
    unittest.main()
