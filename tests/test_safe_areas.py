"""W2-B platform safe areas: profile data, replay, consumers switching with the profile, Studio/MCP parity."""
from __future__ import annotations

import copy
import json
import re
import shutil
import unittest
from unittest.mock import patch

from pausio import montage_layout as ml
from pausio import montage_readiness as mr
from pausio import safe_areas as sa
from pausio import scene_recipes as sr
from pausio import style_profiles as sp
from pausio.captions import CAPTION_PRESETS
from pausio.montage_batch import REPORT_KEYS, safe_area_changes, style_changes
from pausio.montage_command_catalog import descriptor
from pausio.mcp_tool_catalog import capabilities_report
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape

A = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 10000, "has_audio": True}
OK = {"clips": {}, "composition": {}}
SECRET = "Testo privato del sottotitolo"
CURRENT = None


def base_tape(y_pct=None):
    p = ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", {"clip_id": "1" * 32, "source": A, "start_ms": 0,
                                                            "end_ms": 6000})
    p = p.append("caption.sources.set", {"style": "social", "sources": [{"sha256": A["sha256"], "cues": [
        {"id": "e" * 32, "start_ms": 1000, "end_ms": 3000, "text": SECRET}]}]})
    if y_pct is not None:
        p = p.append("caption.configure", {"config": {**CAPTION_PRESETS["social"], "preset": "custom", "y_pct": y_pct}})
    return p


def target(tape, profile_id, version=1):
    return tape.append("delivery.target.set", sa.request_payload({"profile_id": profile_id, "version": version}))


def render(p):
    return {"kind": "preview", "status": "absent", "revision": None, "report": None, "signal": None}


def zone_hits(p):
    return [(i["measured"]["a_kind"], i["measured"]["b_id"]) for i in ml.preflight(p)[0]
            if i["code"] == "layout_safe_area"]


class ProfileData(unittest.TestCase):
    def test_every_profile_is_valid_versioned_and_has_provenance(self):
        self.assertEqual(set(sa.PROFILE_IDS), {"social_9x16_v1", "meta_reels_conservative", "youtube_shorts",
                                               "tiktok", "multi_platform_prudent"})
        for (ident, version), entry in sa.PROFILES.items():
            with self.subTest(ident):
                self.assertRegex(ident, r"^[a-z][a-z0-9_]{1,39}$")
                self.assertIsInstance(version, int)
                geometry = sa.validate_geometry({"edges_px": entry["edges_px"], "rails": entry["rails"]})
                self.assertEqual(geometry["edges_px"], entry["edges_px"])
                self.assertIn(entry["basis"], ("published_guidance", "assumption", "derived"))
                self.assertGreater(len(entry["provenance"]), 40)
                self.assertTrue({"top", "bottom"} <= set(entry["models"]))
                self.assertIs(entry["verified"], False)   # nothing re-checked offline on a device
        # Shorts/TikTok are labelled assumptions, never official numbers.
        for ident in ("youtube_shorts", "tiktok"):
            entry = sa.PROFILES[(ident, 1)]
            self.assertEqual(entry["basis"], "assumption")
            self.assertIn("ASSUMPTION", entry["provenance"])
            self.assertIn("rails", entry["models"])
        self.assertFalse(re.search(r"https?://", json.dumps(sa.catalog())))

    def test_meta_reels_is_14_35_6_percent_rounded_up(self):
        e = sa.PROFILES[("meta_reels_conservative", 1)]["edges_px"]
        self.assertEqual(e, {"top": 269, "bottom": 672, "left": 65, "right": 65})
        self.assertGreaterEqual(e["top"], 0.14 * 1920)
        self.assertGreaterEqual(e["bottom"], 0.35 * 1920)
        self.assertGreaterEqual(e["left"], 0.06 * 1080)

    def test_social_default_keeps_the_historic_rectangles(self):
        self.assertEqual(ml.SAFE_AREAS, {"safe_top": (0, 0, 1080, 192), "safe_bottom": (0, 1600, 1080, 1920),
                                         "safe_right_rail": (960, 960, 1080, 1600), "safe_left": (0, 192, 48, 1600)})
        self.assertEqual(ml.SAFE_AREA_PROFILE, "social_9x16_v1")
        self.assertEqual(sa.safe_rect(None), (48, 192, 960, 1600))
        self.assertEqual(sa.margins(None), {"top": 192, "bottom": 320, "left": 48, "right": 120})

    def test_multi_platform_is_the_most_restrictive_union(self):
        multi = {"edges_px": sa.PROFILES[("multi_platform_prudent", 1)]["edges_px"],
                 "rails": sa.PROFILES[("multi_platform_prudent", 1)]["rails"]}
        multi_zones = sa._zones(multi)

        def covered(x, y):
            return any(z["rect"][0] <= x < z["rect"][2] and z["rect"][1] <= y < z["rect"][3] for z in multi_zones)
        for ident in ("meta_reels_conservative", "youtube_shorts", "tiktok"):
            entry = sa.PROFILES[(ident, 1)]
            for key in ("top", "bottom", "left", "right"):
                self.assertGreaterEqual(multi["edges_px"][key], entry["edges_px"][key], (ident, key))
            for zone in sa._zones(entry):
                x0, y0, x1, y1 = zone["rect"]
                for x in range(x0, x1, 12):
                    for y in range(y0, y1, 12):
                        self.assertTrue(covered(x, y), (ident, zone["id"], x, y))
        a, b = sa.safe_rect(target(base_tape(), "multi_platform_prudent")), None
        for ident in ("meta_reels_conservative", "youtube_shorts", "tiktok"):
            b = sa.safe_rect(target(base_tape(), ident))
            self.assertTrue(a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3], (ident, a, b))

    def test_geometry_validation_fails_closed(self):
        good = sa.resolve("tiktok", 1)
        bad = [{**good, "extra": 1}, {"edges_px": {**good["edges_px"], "top": -1}, "rails": []},
               {"edges_px": {**good["edges_px"], "top": 1.5}, "rails": []},
               {"edges_px": {k: v for k, v in good["edges_px"].items() if k != "left"}, "rails": []},
               {"edges_px": good["edges_px"], "rails": [{"id": "safe_x", "rect": [0, 0, 2000, 10]}]},
               {"edges_px": good["edges_px"], "rails": [{"id": "../x", "rect": [0, 0, 10, 10]}]},
               {"edges_px": good["edges_px"], "rails": [{"id": "safe_top", "rect": [0, 0, 10, 10]}]},
               {"edges_px": good["edges_px"], "rails": [{"id": "safe_a", "rect": [0, 0, 10, 10]}] * 2},
               {"edges_px": good["edges_px"], "rails": [{"id": f"safe_r{c}", "rect": [0, 0, 10, 10]} for c in "abcde"]},
               {"edges_px": {"top": 720, "bottom": 960, "left": 0, "right": 0}, "rails": [{"id": "safe_a", "rect": [0, 0, 10, 10]}]}]
        for raw in bad:
            with self.subTest(raw=raw), self.assertRaises(sa.SafeAreaError):
                sa.validate_geometry(raw)
        for raw in ({"profile_id": "tiktok"}, {"profile_id": "tiktok", "version": 2},
                    {"profile_id": "unknown", "version": 1}, {"profile_id": "tiktok", "version": 1, "resolved": good},
                    {"profile_id": "tiktok", "version": True}):
            with self.subTest(request=raw), self.assertRaises(sa.SafeAreaError):
                sa.request_payload(raw)


class ReplayAndReducer(unittest.TestCase):
    def test_no_target_keeps_default_and_target_is_stored_resolved(self):
        p = base_tape()
        self.assertIsNone(p.view.delivery_target)
        self.assertEqual(sa.active(p)["source"], "default")
        q = target(p, "meta_reels_conservative")
        self.assertEqual(q.as_dict()["commands"][-1]["payload"],
                         {"profile_id": "meta_reels_conservative", "version": 1,
                          "resolved": {"edges_px": {"top": 269, "bottom": 672, "left": 65, "right": 65}, "rails": []}})
        self.assertEqual(sa.active(q)["source"], "project")
        self.assertEqual(q.undo().view.delivery_target, None)
        self.assertEqual(q.undo().redo().view, q.view)

    def test_target_keeps_approval_and_never_changes_render_inputs(self):
        from pausio.studio_library import SessionStudio  # noqa: F401  (import cost only)
        p = base_tape().append("timeline.approve", {})
        self.assertTrue(p.view.approved)
        q = target(p, "tiktok")
        self.assertTrue(q.view.approved)
        self.assertEqual({k: v for k, v in vars(q.view).items() if k != "delivery_target"},
                         {k: v for k, v in vars(p.view).items() if k != "delivery_target"})

    def test_replay_never_depends_on_future_registry_changes(self):
        q = target(base_tape(), "youtube_shorts")
        document = json.loads(json.dumps(q.as_dict()))
        changed = copy.deepcopy(sa.PROFILES)
        changed[("youtube_shorts", 1)]["edges_px"]["bottom"] = 900
        del changed[("tiktok", 1)]
        with patch.dict(sa.PROFILES, changed, clear=True):
            replayed = ProjectTape.from_dict(document)
            self.assertEqual(replayed.view, q.view)
            self.assertEqual(sa.active(replayed)["edges_px"]["bottom"], 576)   # stored, not today's value
            self.assertFalse(sa.active(replayed)["known"])
        self.assertTrue(sa.active(q)["known"])

    def test_tampered_payloads_fail_closed(self):
        p = base_tape()
        good = sa.request_payload({"profile_id": "tiktok", "version": 1})
        for payload in ({k: v for k, v in good.items() if k != "resolved"}, {**good, "html": "<b>"},
                        {**good, "profile_id": "Bad Id"}, {**good, "version": 0},
                        {**good, "resolved": {**good["resolved"], "edges_px": {**good["resolved"]["edges_px"], "top": 9999}}}):
            with self.subTest(payload=sorted(payload)), self.assertRaises(ProjectFormatError):
                p.append("delivery.target.set", payload)

    def test_v10_single_source_does_not_accept_the_command(self):
        from pausio.project_commands import ProjectTape as PT
        single = PT({"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 4000, "has_audio": True})
        with self.assertRaises(ProjectFormatError):
            single.append("delivery.target.set", sa.request_payload({"profile_id": "tiktok", "version": 1}))


class ConsumersSwitchWithTheProfile(unittest.TestCase):
    def test_caption_at_80_fails_meta_passes_social(self):
        p = base_tape(80)
        self.assertEqual(zone_hits(p), [])
        self.assertEqual(sa.caption_check(p)["status"], "clear")
        meta = target(p, "meta_reels_conservative")
        self.assertEqual(zone_hits(meta), [("caption", "safe_bottom")])
        check = sa.caption_check(meta)
        self.assertEqual((check["status"], check["zones"]), ("enters_zone", ["safe_bottom"]))
        self.assertLess(check["max_clear_y_pct"], 66)
        clear = target(base_tape(check["max_clear_y_pct"]), "meta_reels_conservative")
        self.assertEqual(zone_hits(clear), [])
        # Explicitly choosing the historic profile behaves like no choice at all.
        self.assertEqual(zone_hits(target(p, "social_9x16_v1")), [])

    def test_readiness_names_the_active_profile_and_layout_reports_it(self):
        p = base_tape(80)
        rows = [i for i in mr.assess(p, sources=OK, render=render(p))["issues"] if i["code"] == "safe_area_profile"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "info")
        self.assertEqual(rows[0]["measured"]["profile_id"], "social_9x16_v1")
        self.assertEqual(rows[0]["measured"]["source"], "default")
        self.assertEqual(rows[0]["candidate_command"], {"type": "delivery.target.set", "target": {}})
        meta = target(p, "meta_reels_conservative")
        result = mr.assess(meta, sources=OK, render=render(meta))
        info = next(i for i in result["issues"] if i["code"] == "safe_area_profile")
        self.assertEqual((info["measured"]["profile_id"], info["measured"]["source"], info["measured"]["basis"]),
                         ("meta_reels_conservative", "project", "published_guidance"))
        self.assertIsNone(info["candidate_command"])
        layout = result["measurements"]["layout"]
        self.assertEqual((layout["safe_area_profile"], layout["safe_area_source"], layout["safe_area"]),
                         ("meta_reels_conservative", "project", 1))
        safe = next(i for i in result["issues"] if i["code"] == "layout_safe_area")
        self.assertEqual(safe["measured"]["profile"], "meta_reels_conservative")
        self.assertNotIn(SECRET, json.dumps(result))

    def test_right_rail_only_flags_where_it_exists(self):
        graphic = {"id": "f" * 32, "segment_id": "1" * 32, "start_ms": 1000, "end_ms": 2000, "text": "Box lungo",
                   "kind": "headline", "animation": "fade", "x_pct": 85, "y_pct": 55, "font_size": 64,
                   "color": "#FFFFFF"}
        p = base_tape(50).append("graphic.overlay.add", {"graphic": graphic})
        self.assertIn(("graphic", "safe_right_rail"), zone_hits(target(p, "tiktok")))
        self.assertIn(("graphic", "safe_right"), zone_hits(target(p, "meta_reels_conservative")))
        upper = base_tape(50).append("graphic.overlay.add", {"graphic": {**graphic, "y_pct": 20}})
        self.assertNotIn("safe_right_rail", [z for _, z in zone_hits(target(upper, "tiktok"))])

    def test_recipe_geometry_reads_the_delivery_target(self):
        p = base_tape(80)
        request = {"recipe_version": 1, "layout": "speaker_only", "beat": "hook", "start_ms": 200,
                   "duration_ms": 2200, "slots": {"title": "Il rischio è nei permessi"}}
        legacy = sr.expand(request, sr.context(p))
        self.assertEqual(legacy["geometry"]["safe_area_source"], "default")
        self.assertNotIn("safe_area_profile", legacy["geometry"])
        meta = sr.expand(request, sr.context(target(p, "meta_reels_conservative")))
        self.assertEqual(meta["geometry"]["safe_area_source"], "delivery_target")
        self.assertEqual(meta["geometry"]["safe_area_px"], {"top_px": 269, "bottom_px": 1248, "side_px": 65})
        self.assertEqual(meta["geometry"]["safe_area_profile"]["profile_id"], "meta_reels_conservative")
        self.assertEqual(legacy["geometry"]["safe_area_px"]["top_px"], 154)   # historic default (8 %)
        box = meta["layers"][0]["box_px"]
        self.assertGreaterEqual(box["y"], 269 - 1)
        self.assertEqual(meta["commands"][0]["payload"]["graphic"]["id"], legacy["commands"][0]["payload"]["graphic"]["id"])
        # Without a target the style profile safe area keeps working exactly as before.
        styled = p.append("style.profile.apply", sp.request_payload({"profile_id": "dynamic_social", "version": 1,
                                                                    "overrides": {}}))
        self.assertEqual(sr.expand(request, sr.context(styled))["geometry"]["safe_area_source"], "style_profile")

    def test_recipe_card_entering_a_rail_is_outside_the_safe_area(self):
        p = base_tape(80)
        request = {"recipe_version": 1, "layout": "speaker_only", "beat": "keyword", "start_ms": 200,
                   "duration_ms": 1600, "slots": {"keyword": "Permessi"}}
        ctx = sr.context(target(p, "tiktok"))
        plan = sr._Plan(sr.validate_request(request), ctx)
        plan.graphic("Permessi molto lunghi qui", "keyword" if "keyword" in sr.PANEL_KINDS else "headline", "fade",
                     y_pct=48, x_pct=80)
        geometry = sr._geometry(plan)
        self.assertEqual(geometry["safe_area_source"], "delivery_target")
        self.assertIn("outside_safe_area", [i["code"] for i in plan.issues])

    def test_style_changes_check_caption_position_only_with_a_target(self):
        p = base_tape()
        apply = {"profile_id": "clean_tech", "version": 1, "overrides": {}}
        legacy = style_changes(p, p.append("style.profile.apply", sp.request_payload(apply)), duration_ms=6000)
        self.assertNotIn("caption_safe_area", legacy)
        meta = target(p, "meta_reels_conservative")
        report = style_changes(meta, meta.append("style.profile.apply", sp.request_payload(apply)), duration_ms=6000)
        self.assertEqual(report["caption_safe_area"]["status"], "enters_zone")   # clean_tech captions at 80 %
        self.assertEqual(report["caption_safe_area"]["y_pct"], 80)

    def test_dry_run_reports_safe_area_changes(self):
        self.assertIn("safe_area_changes", REPORT_KEYS)
        p = base_tape(80)
        self.assertIsNone(safe_area_changes(p, p.append("caption.style", {"style": "boxed"})))
        change = safe_area_changes(p, target(p, "meta_reels_conservative"))
        self.assertEqual((change["before"]["profile_id"], change["before"]["layout_safe_area"]), ("social_9x16_v1", 0))
        self.assertEqual((change["after"]["profile_id"], change["after"]["layout_safe_area"]),
                         ("meta_reels_conservative", 1))
        self.assertEqual(change["caption"]["status"], "enters_zone")
        self.assertFalse(change["renders_differently"])
        self.assertNotIn(SECRET, json.dumps(change))

    def test_helpers_for_other_packages(self):
        tiktok = target(base_tape(), "tiktok")
        self.assertEqual(sa.safe_rect(tiktok), (60, 208, 944, 1440))
        self.assertEqual(sa.clear_span(tiktok, 300, 400), (60, 1080))     # above the rail: full width
        self.assertEqual(sa.clear_span(tiktok, 1100, 1200), (60, 944))    # beside the rail
        self.assertIsNone(sa.clear_span(tiktok, 1400, 1500))              # enters the bottom zone
        self.assertEqual(sa.violations(tiktok, (100, 300, 900, 400)), [])
        self.assertEqual(sa.violations(tiktok, (100, 1100, 1000, 1200)), ["safe_right_rail"])
        box = sa.caption_box({**CAPTION_PRESETS["social"], "y_pct": 63}, lines=2)
        self.assertEqual(box[0], 105)


class Discovery(unittest.TestCase):
    def test_capabilities_list_profiles_compactly_and_descriptor_has_zones(self):
        report = capabilities_report()
        self.assertEqual(report["feature_flags"]["platform_safe_areas"],
                         {"available": True, "requires": ["studio_grant.edit"]})
        summary = report["multi_take"]["command_discovery"]["safe_area_profiles"]
        self.assertEqual([p["profile_id"] for p in summary["profiles"]], list(sa.PROFILE_IDS))
        self.assertLess(len(json.dumps(summary)), 1600)
        self.assertIn("delivery.target.set", report["multi_take"]["commands"])
        d = descriptor("delivery.target.set")
        self.assertEqual(d["consent"], [])
        zones = d["payload"]["properties"]["profile_id"]["x-profiles"]
        self.assertEqual(zones["tiktok@1"]["edges_px"], sa.PROFILES[("tiktok", 1)]["edges_px"])
        self.assertIs(zones["youtube_shorts@1"]["verified"], False)
        self.assertEqual(d["payload"]["required"], ["profile_id", "version"])
        self.assertFalse(d["payload"]["additionalProperties"])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class StudioMCPParity(unittest.TestCase):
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

    def test_studio_and_mcp_share_dry_run_apply_and_readiness(self):
        from pausio.local_mcp import StudioClient, call_tool
        body = {"session": "shoot", "variant": "angle-a"}
        state = self.state()["project"]
        self.assertEqual(state["safe_area"]["source"], "default")
        self.assertEqual([p["profile_id"] for p in state["safe_area_catalog"]["profiles"]], list(sa.PROFILE_IDS))
        request = {"profile_id": "multi_platform_prudent", "version": 1}
        command = {"type": "delivery.target.set", "payload": request}
        studio_dry = self.post("command-dry-run", {**body, "revision": self.p["revision"], "commands": [command]})
        self.assertTrue(studio_dry["ok"], studio_dry)
        self.assertEqual(studio_dry["safe_area_changes"]["after"]["profile_id"], "multi_platform_prudent")
        # Clients never send geometry.
        bad = {"type": "delivery.target.set", "payload": {**request, "resolved": sa.resolve("tiktok", 1)}}
        self.assertFalse(self.post("command-dry-run", {**body, "revision": self.p["revision"], "commands": [bad]})["ok"])

        client = StudioClient(self.server.server_port)
        grant = dict(session="shoot", assets=[self.ta, self.tb], text=True, prepare=True, variant="angle-a",
                     edit=True, director={"frames": False, "audio": False})
        status, raw = self.req("POST", "/api/library/grant-session", grant, {"Origin": "http://" + self.host})
        self.assertEqual(status, 200, raw)
        scope = call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        args = {"scope": scope, "variant": "angle-a"}
        mcp_dry = call_tool("pausio_validate_montage_edits", {**args, "revision": self.p["revision"],
                                                              "commands": [command]}, client)
        self.assertEqual(mcp_dry["safe_area_changes"], studio_dry["safe_area_changes"])
        applied = call_tool("pausio_apply_montage_edits", {**args, "revision": self.p["revision"],
                                                           "commands": [command]}, client)
        montage = call_tool("pausio_get_montage", {**args}, client)
        self.assertEqual(montage["safe_area"]["profile_id"], "multi_platform_prudent")
        self.assertEqual(montage["delivery_target"]["resolved"], sa.resolve("multi_platform_prudent", 1))
        state = self.state()["project"]
        self.assertEqual(state["delivery_target"], montage["delivery_target"])
        self.assertEqual(state["safe_area"]["source"], "project")
        revision = applied["revision"]
        studio_ready = self.post("montage-readiness", {**body, "revision": revision})
        mcp_ready = call_tool("pausio_get_montage_readiness", {**args, "revision": revision}, client)
        pick = lambda r: next(i for i in r["issues"] if i["code"] == "safe_area_profile")
        self.assertEqual(pick(studio_ready), pick(mcp_ready))
        self.assertEqual(pick(mcp_ready)["measured"]["profile_id"], "multi_platform_prudent")
        self.assertEqual(studio_ready["measurements"]["layout"], mcp_ready["measurements"]["layout"])


if __name__ == "__main__":
    unittest.main()
