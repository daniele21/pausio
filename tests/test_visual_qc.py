"""SP-05 visual QC: measured black/frozen frames, layout preflight, contact sheet."""
from __future__ import annotations

import base64
import http.client
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode, quote

from pausio import montage_contact as mc
from pausio import montage_layout as ml
from pausio import montage_readiness as mr
from pausio import montage_signal_qc as sq
from pausio.project_commands import ProjectTape, MULTI_SOURCE_MEDIA
from pausio.scene_templates import catalog

A = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 10000, "has_audio": True}
B = {**A, "sha256": "b" * 64, "filename": "b.mp4"}
MUTE = {**A, "sha256": "c" * 64, "filename": "c.mp4", "has_audio": False}
OK = {"clips": {}, "composition": {}}
SECRET = "Testo privato del sottotitolo"


def clip(source, ident, start, end):
    return {"clip_id": ident * 32, "source": source, "start_ms": start, "end_ms": end}


def tape(*clips):
    p = ProjectTape(MULTI_SOURCE_MEDIA)
    for row in clips:
        p = p.append("clip.add", row)
    return p


def signal(black=(), freeze=(), silence=()):
    return {"black": [list(r) for r in black], "freeze": [list(r) for r in freeze],
            "silence": None if silence is None else [list(r) for r in silence], "truncated": False}


def current(p, sig):
    return {"kind": "preview", "status": "current", "revision": p.revision, "report": None, "signal": sig}


def scene(template, ident, start, duration):
    fmt = next(t for t in catalog() if t["id"] == template)
    return {"id": ident * 32, "template": template, "start_ms": start, "duration_ms": duration, "accent": "mint",
            "content": {f["key"]: f["default"] for f in fmt["fields"]}}


def graphic(segment, ident, start, end, x=50, y=30, size=48, text="Titolo", animation="fade"):
    return {"id": ident * 32, "segment_id": segment, "start_ms": start, "end_ms": end, "text": text,
            "kind": "headline", "animation": animation, "x_pct": x, "y_pct": y, "font_size": size, "color": "#FFFFFF"}


def by_code(result, code):
    return [i for i in result["issues"] if i["code"] == code]


class RangeLoudnormMode(unittest.TestCase):
    def test_linear_vs_dynamic_fallback_prediction(self):
        from pausio.audio_master import loudnorm_mode, LRA_TARGET
        from pausio.project_commands import default_multi_audio
        settings = {**default_multi_audio(), "enabled": True}   # -1.0 dBTP ceiling, 0.7 dB headroom
        def report(level, peak, spread, target=-14.0, method="two-pass-loudnorm"):
            return {"method": method, "settings": settings, "effective_target_lufs": target,
                    "pre_master": {"integrated_lufs": level, "true_peak_dbtp": peak, "loudness_range_lu": spread}}
        self.assertEqual(loudnorm_mode(report(-20.0, -9.0, 5.0)), "linear")             # -9 + 6 = -3 <= -1.7
        self.assertEqual(loudnorm_mode(report(-20.0, -4.0, 5.0)), "dynamic_fallback")   # -4 + 6 = +2 > -1.7
        self.assertEqual(loudnorm_mode(report(-20.0, -9.0, LRA_TARGET + 1)), "dynamic_fallback")
        self.assertEqual(loudnorm_mode(report(None, -9.0, 5.0)), "unknown")
        self.assertEqual(loudnorm_mode(report(-20.0, -9.0, 5.0, method="manual-gain-limiter")), "not_applicable")
        self.assertEqual(loudnorm_mode(None), "not_applicable")


class SignalLogParsing(unittest.TestCase):
    def test_parse_open_intervals_and_edges(self):
        log = ("[blackdetect @ 0x1] black_start:2 black_end:2.966667 black_duration:0.966667\n"
               "[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 1\n"
               "[freezedetect @ 0x2] lavfi.freezedetect.freeze_duration: 1.5\n"
               "[freezedetect @ 0x2] lavfi.freezedetect.freeze_end: 2.5\n"
               "[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 3.9\n"
               "[silencedetect @ 0x3] silence_start: 0\n"
               "[silencedetect @ 0x3] silence_end: 2.2 | silence_duration: 2.2\n")
        out = sq.parse_log(log, 3000, True)
        # The detector stops at the last frame's pts: extended to the end.
        self.assertEqual(out["black"], [[2000, 3000]])
        self.assertEqual(out["freeze"], [[1000, 2500]])   # 3.9 s start is beyond the clip: dropped
        self.assertEqual(out["silence"], [[0, 2200]])
        self.assertIsNone(sq.parse_log(log, 3000, False)["silence"])


class SignalClassification(unittest.TestCase):
    def test_black_at_join_is_engineering_error_inside_clip_is_editorial(self):
        p = tape(clip(A, "1", 0, 3000), clip(B, "2", 0, 3000))
        result = mr.assess(p, sources=OK, render=current(p, signal(black=[(2950, 3300), (4200, 4500)])))
        rows = by_code(result, "black_frames")
        self.assertEqual([(r["severity"], r["output_range"]["start_ms"]) for r in rows],
                         [("error", 2950), ("warning", 4200)])
        self.assertEqual(rows[0]["measured"]["class"], "engineering")
        self.assertTrue(rows[0]["measured"]["at_join"])
        self.assertEqual(rows[1]["measured"]["class"], "editorial")
        self.assertEqual(rows[0]["evidence"], "signal_measured")
        self.assertEqual(result["summary"]["status"], "blocked")
        self.assertEqual(result["measurements"]["black_frames"]["unintended"], 2)
        self.assertNotIn("black_frames_not_measured", [i["code"] for i in result["issues"]])

    def test_intentional_dip_and_dark_scene_are_not_flagged(self):
        p = tape(clip(A, "1", 0, 3000), clip(B, "2", 0, 5000))
        p = p.append("video.transition.add", {"transition": {
            "id": "9" * 32, "left_segment_id": "1" * 32, "right_segment_id": "2" * 32,
            "kind": "dip_black", "duration_ms": 400}})
        p = p.append("scene.template.add", {"scene": scene("stat_reveal", "d", 4500, 2600)})
        sig = signal(black=[(2880, 3120), (4500, 7000)], freeze=[(4600, 7000)])
        result = mr.assess(p, sources=OK, render=current(p, sig))
        self.assertEqual(by_code(result, "black_frames"), [])
        self.assertEqual(by_code(result, "frozen_frames"), [])
        self.assertEqual(result["measurements"]["black_frames"]["intentional"], 2)
        # Black longer than the dip window is still reported (only the remainder).
        wide = mr.assess(p, sources=OK, render=current(p, signal(black=[(2700, 3600)])))
        rest = by_code(wide, "black_frames")
        self.assertEqual([r["output_range"]["start_ms"] for r in rest], [3350])

    def test_tail_freeze_is_error_and_frozen_black_reported_once(self):
        p = tape(clip(A, "1", 0, 3000), clip(B, "2", 0, 3000))
        result = mr.assess(p, sources=OK, render=current(p, signal(black=[(1000, 2200)],
                                                                    freeze=[(1000, 2200), (4800, 6000)])))
        frozen = by_code(result, "frozen_frames")
        self.assertEqual([(r["severity"], r["output_range"]) for r in frozen],
                         [("error", {"start_ms": 4800, "end_ms": 6000})])
        self.assertTrue(frozen[0]["measured"]["at_edge"])
        # A static shot spanning its whole clip is source content: editorial.
        static = mr.assess(p, sources=OK, render=current(p, signal(freeze=[(3000, 6000)])))
        self.assertEqual([r["severity"] for r in by_code(static, "frozen_frames")], ["warning"])
        self.assertEqual(len(by_code(result, "black_frames")), 1)

    def test_long_silence_warning_skips_video_only_clips(self):
        p = tape(clip(A, "1", 0, 3000), clip(MUTE, "2", 0, 3000))
        result = mr.assess(p, sources=OK, render=current(p, signal(silence=[(500, 2900), (3000, 6000)])))
        rows = by_code(result, "audio_silence_long")
        self.assertEqual([r["output_range"]["start_ms"] for r in rows], [500])
        self.assertEqual(rows[0]["severity"], "warning")

    def test_missing_or_stale_render_is_unknown(self):
        p = tape(clip(A, "1", 0, 3000))
        stale = {"kind": "preview", "status": "stale", "revision": None, "report": None,
                 # a stray measurement must never be used for a stale render
                 "signal": signal(black=[(0, 3000)])}
        for render in (stale, {"kind": None, "status": "absent", "revision": None, "report": None}):
            result = mr.assess(p, sources=OK, render=render)
            self.assertEqual(by_code(result, "black_frames"), [])
            issue = by_code(result, "black_frames_not_measured")[0]
            self.assertEqual(issue["severity"], "unknown")
            self.assertEqual(result["measurements"]["black_frames"],
                             {"status": "unknown", "reason": "no_current_render"})
            self.assertEqual(result["measurements"]["frozen_frames"]["status"], "unknown")
        missing = mr.assess(p, sources=OK, render=current(p, None))
        self.assertEqual(by_code(missing, "black_frames_not_measured")[0]["evidence"], "report_unavailable")
        self.assertEqual(missing["measurements"]["black_frames"]["reason"], "not_measured")


class LayoutPreflight(unittest.TestCase):
    def base(self):
        p = tape(clip(A, "1", 0, 6000))
        return p.append("caption.sources.set", {"style": "social", "sources": [{"sha256": A["sha256"], "cues": [
            {"id": "e" * 32, "start_ms": 1000, "end_ms": 3000, "text": SECRET}]}]})

    def test_caption_vs_lower_third_overlap_with_ids_and_range(self):
        p = self.base().append("graphic.overlay.add", {"graphic": graphic("1" * 32, "f", 2000, 4000, y=62, size=96,
                                                                          text="Una scritta in basso molto lunga")})
        # Captions sit at y 80 %: move the lower third down to it via a custom caption position.
        from pausio.captions import CAPTION_PRESETS
        p = p.append("caption.configure", {"config": {**CAPTION_PRESETS["social"], "preset": "custom", "y_pct": 66}})
        result = mr.assess(p, sources=OK, render=current(p, None))
        rows = by_code(result, "layout_overlap")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["output_range"], {"start_ms": 2000, "end_ms": 3000})
        self.assertEqual({row["measured"]["a_kind"], row["measured"]["b_kind"]}, {"caption", "graphic"})
        self.assertEqual({row["measured"]["a_id"], row["measured"]["b_id"]}, {"e" * 32, "f" * 32})
        self.assertNotIn(SECRET, json.dumps(result))
        self.assertEqual(result["measurements"]["layout"]["overlaps"], 1)
        self.assertEqual(result["measurements"]["layout"]["face_clearance"], "unknown")

    def test_style_profile_card_font_is_used_for_graphic_extents(self):
        # Integration SP-03 x SP-05: the renderer draws non-code cards in the profile's
        # secondary family, so the layout estimate must use the same family.
        from pausio import style_profiles as sp
        p = self.base().append("graphic.overlay.add", {"graphic": graphic("1" * 32, "f", 2000, 4000, size=64,
                                                                          text="Titolo abbastanza lungo")})
        p = p.append("graphic.overlay.add", {"graphic": {**graphic("1" * 32, "c", 2000, 4000, y=50, size=48,
                                                                   text="x = 1"), "kind": "code"}})
        def rects(t):
            return {r["id"]: r["rect"] for r in ml.elements(t)[0] if r["kind"] == "graphic"}
        overrides = {"type.secondary_family": "Verdana", "type.secondary_weight": 700}
        styled = p.append("style.profile.apply", sp.request_payload(
            {"profile_id": "clean_tech", "version": 1, "overrides": overrides, "graphics_mapping": 1}))
        before, after = rects(p), rects(styled)
        width = lambda r: r[2] - r[0]
        self.assertGreater(width(after["f" * 32]), width(before["f" * 32]))   # Verdana bold wider than Arial bold
        self.assertEqual(after["c" * 32], before["c" * 32])                   # code cards keep Courier New
        # SP-04 graphics_mapping 2: boxed kinds are measured as the renderer's rounded panel.
        from pausio import graphic_overlays as go
        v2 = p.append("style.profile.apply", sp.request_payload(
            {"profile_id": "clean_tech", "version": 1, "overrides": overrides}))
        gs = go._graphic_style(sp.graphic_style(v2.view.style_profile))
        w, h = go.card_box("x = 1", "code", 48, gs)
        self.assertEqual(rects(v2)["c" * 32], (540 - w / 2, 960 - h / 2, 540 + w / 2, 960 + h / 2))
        self.assertEqual(rects(v2)["f" * 32], after["f" * 32])                # headline: no panel, same text box

    def test_safe_area_violation_and_clean_layout(self):
        p = self.base()
        clean = mr.assess(p, sources=OK, render=current(p, None))
        self.assertEqual([i for i in clean["issues"] if i["code"].startswith("layout_")], [])
        self.assertEqual(clean["measurements"]["layout"]["status"], "computed")
        top = p.append("graphic.overlay.add", {"graphic": graphic("1" * 32, "f", 4000, 5000, y=8, size=80)})
        rows = by_code(mr.assess(top, sources=OK, render=current(top, None)), "layout_safe_area")
        self.assertEqual([(r["measured"]["b_id"], r["measured"]["a_id"]) for r in rows], [("safe_top", "f" * 32)])
        self.assertEqual(rows[0]["candidate_command"], {"type": "graphic.overlay.update", "target": {"graphic_id": "f" * 32}})
        # Same time, different place: no overlap is inferred from timing alone.
        apart = p.append("graphic.overlay.add", {"graphic": graphic("1" * 32, "f", 1000, 3000, y=30)})
        self.assertEqual(by_code(mr.assess(apart, sources=OK, render=current(apart, None)), "layout_overlap"), [])

    def test_graphic_under_scene_card_is_occluded_and_caption_over_fullscreen_is_fine(self):
        p = self.base()
        p = p.append("scene.template.add", {"scene": scene("floating_insight", "d", 3500, 2000)})
        p = p.append("graphic.overlay.add", {"graphic": graphic("1" * 32, "f", 3600, 5000, y=20)})
        rows = by_code(mr.assess(p, sources=OK, render=current(p, None)), "layout_occluded")
        self.assertEqual([(r["measured"]["a_kind"], r["measured"]["b_kind"]) for r in rows], [("graphic", "scene_card")])
        full = self.base().append("scene.template.add", {"scene": scene("stat_reveal", "d", 1000, 2600)})
        self.assertEqual([i for i in mr.assess(full, sources=OK, render=current(full, None))["issues"]
                          if i["code"] in ("layout_overlap", "layout_occluded")], [])

    def test_pip_geometry_uses_asset_dimensions_or_stays_conservative(self):
        p = self.base().append("image.overlay.add", {"image": {
            "id": "b" * 32, "asset_sha256": "d" * 64, "filename": "x.png", "start_ms": 1500, "duration_ms": 1000,
            "x_pct": 50, "y_pct": 50, "width_pct": 70}})
        conservative = ml.preflight(p)
        self.assertEqual(conservative[1]["conservative_elements"], 1)
        self.assertTrue(any(r["code"] == "layout_overlap" for r in conservative[0]))   # 58 % tall box reaches captions
        wide = ml.preflight(p, {"d" * 64: (1600, 900)})                                # a 16:9 still is short
        self.assertEqual(wide[1]["conservative_elements"], 0)
        self.assertFalse(any(r["code"] == "layout_overlap" for r in wide[0]))

    def test_unknown_template_geometry_is_unknown(self):
        p = self.base()
        original = dict(ml._SCENE_RECTS)
        p = p.append("scene.template.add", {"scene": scene("floating_insight", "d", 3500, 2000)})
        try:
            del ml._SCENE_RECTS["floating_insight"]
            issues, summary = ml.preflight(p)
        finally:
            ml._SCENE_RECTS.clear(); ml._SCENE_RECTS.update(original)
        self.assertEqual([i["code"] for i in issues], ["layout_geometry_unknown"])
        self.assertEqual(summary["status"], "partial")

    def test_editorial_tech_overlay_templates_have_known_geometry(self):
        for kind, expected in (
            ("comparison_card", (64, 156, 1016, 644)),
            ("process_flow", (64, 156, 1016, 584)),
            ("takeaway_card", (64, 156, 1016, 544)),
        ):
            with self.subTest(kind=kind):
                p = self.base().append("scene.template.add", {"scene": scene(kind, "e", 3500, 2000)})
                row = next(r for r in ml.elements(p)[0] if r["kind"] == "scene_card")
                self.assertEqual(row["geometry"], "template")
                self.assertEqual(row["rect"], expected)


class ContactPlan(unittest.TestCase):
    def test_bounded_instants_with_reasons_and_provenance(self):
        clips = [clip(A if i % 2 else B, str(i), 0, 900) for i in range(1, 10)]
        p = tape(*clips).append("caption.sources.set", {"style": "social", "sources": [{"sha256": A["sha256"], "cues": [
            {"id": "e" * 32, "start_ms": 100, "end_ms": 800, "text": SECRET}]}]})
        issue = {"code": "black_frames", "severity": "error", "output_range": {"start_ms": 4000, "end_ms": 4400}}
        out = mc.plan(p, [issue])
        rows = out["instants"]
        self.assertLessEqual(len(rows), mc.MAX_FRAMES)
        self.assertGreater(out["omitted"], 0)
        reasons = [r for row in rows for r in row["reasons"]]
        for wanted in ("hook", "ending", "longest_caption", "issue:black_frames", "join_before", "join_after"):
            self.assertIn(wanted, reasons)
        self.assertEqual([r["at_ms"] for r in rows], sorted(r["at_ms"] for r in rows))
        total = 9 * 900
        for row in rows:
            self.assertTrue(0 <= row["at_ms"] < total)
            self.assertEqual(set(row), {"at_ms", "reasons", "clip_id", "asset_id", "source_ms"})
        self.assertNotIn(SECRET, json.dumps(out))
        self.assertEqual(len(mc.plan(p, [issue], max_frames=3)["instants"]), 3)
        for bad in (0, 13, "4"):
            with self.assertRaises(Exception):
                mc.plan(p, [], max_frames=bad)


def _jpeg_size(raw):
    i = 2
    while i < len(raw):
        marker, length = raw[i + 1], struct.unpack(">H", raw[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC2):
            h, w = struct.unpack(">HH", raw[i + 5:i + 9])
            return w, h
        i += 2 + length
    raise AssertionError("no SOF")


def _video(path, source, seconds, audio=True):
    sep = ":" if "=" in source else "="
    args = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{source}{sep}s=320x568:r=30:d={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=330:sample_rate=48000:duration={seconds}", "-c:a", "aac", "-shortest"]
    subprocess.run(args + ["-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class VisualQCStudioMCP(unittest.TestCase):
    def setUp(self):
        from pausio.media import ffmpeg_has_filter
        from pausio.studio import StudioWorkspace, create_server
        if not ffmpeg_has_filter("subtitles"):
            self.skipTest("libass unavailable")
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.moving, self.black = self.root / "moving.mp4", self.root / "black.mp4"
        _video(self.moving, "testsrc2", 4)
        _video(self.black, "color=c=black", 2)
        self.workspace = StudioWorkspace()
        self.lib = self.root / "library"
        self.server = create_server(port=0, workspace=self.workspace, library_directory=self.lib)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = f"127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        if self.server.library_studio.worker:
            self.server.library_studio.worker.join(timeout=60)
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.workspace.close(); self.temp.cleanup()

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection(self.host, timeout=60)
        headers = {"X-Pausio-Client": "studio", **(headers or {})}
        if isinstance(body, dict):
            body = json.dumps(body).encode(); headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def post(self, action, body, expected=200):
        status, raw = self.req("POST", "/api/library/" + action, body)
        self.assertEqual(status, expected, raw.decode(errors="replace"))
        return json.loads(raw)

    def state(self):
        status, raw = self.req("GET", "/api/library/state?" + urlencode({"session": "shoot", "variant": "angle-a"}))
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def command(self, p, kind, payload):
        return self.post("command", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                     "type": kind, "payload": payload})["project"]

    def upload(self, path):
        status, raw = self.req("POST", "/api/library/upload", path.read_bytes(), {
            "Content-Type": "application/octet-stream", "X-Pausio-Session": "shoot", "X-Filename": quote(path.name)})
        self.assertEqual(status, 200, raw)
        return json.loads(raw)["asset_id"]

    def render(self, p):
        self.post("job", {"kind": "preview", "session": "shoot", "variant": "angle-a", "revision": p["revision"]}, 202)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            state = self.state()
            if state["job"]["status"] != "running":
                self.assertEqual(state["job"]["status"], "done", state["job"])
                return state["project"]
            time.sleep(.15)
        self.fail("render did not finish")

    def readiness(self, p):
        return self.post("montage-readiness", {"session": "shoot", "variant": "angle-a", "revision": p["revision"]})

    def test_measured_black_dip_stale_contact_sheet_and_mcp_parity(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool, response_for
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        moving, black = self.upload(self.moving), self.upload(self.black)
        p = self.state()["project"]
        for asset, a, b in ((moving, 0, 2000), (black, 0, 1000), (moving, 2000, 4000)):
            p = self.command(p, "clip.add", {"asset_id": asset, "start_ms": a, "end_ms": b})
        # No preview yet: unknown, never guessed.
        self.assertEqual(self.readiness(p)["measurements"]["black_frames"]["status"], "unknown")
        with self.subTest("contact sheet needs a current preview"):
            self.post("montage-contact-sheet", {"session": "shoot", "variant": "angle-a", "revision": p["revision"]}, 400)
        p = self.render(p)
        variant_dir = self.lib / "assemblies" / "shoot" / "angle-a"
        sidecars = list((variant_dir / "signal").glob("preview-*.json"))
        self.assertEqual(len(sidecars), 1)
        result = self.readiness(p)
        black_rows = by_code(result, "black_frames")
        self.assertEqual(len(black_rows), 1, result["issues"])
        rng = black_rows[0]["output_range"]
        self.assertLessEqual(abs(rng["start_ms"] - 2000), 100)
        self.assertLessEqual(abs(rng["end_ms"] - 3000), 100)
        self.assertEqual(black_rows[0]["severity"], "error")
        self.assertEqual(by_code(result, "frozen_frames"), [])   # the black stretch is reported once
        self.assertEqual(result["measurements"]["black_frames"]["status"], "measured")
        self.assertNotIn("black_frames_not_measured", [i["code"] for i in result["issues"]])

        # Studio contact sheet: bounded, current digest, provenance, small JPEGs.
        sheet = self.post("montage-contact-sheet", {"session": "shoot", "variant": "angle-a", "revision": p["revision"]})
        self.assertLessEqual(len(sheet["frames"]), 12)
        self.assertEqual(sheet["render"], "preview")
        from pausio.montage_range import tape_digest
        from pausio.project_commands import ProjectTape as PT
        with self.server.library_studio.library() as lib:
            tape_now = self.server.library_studio._tape(lib, "shoot", "angle-a")
        self.assertEqual(sheet["digest"], tape_digest(tape_now))
        reasons = {r for f in sheet["frames"] for r in f["reasons"]}
        self.assertTrue({"hook", "ending", "join_before", "join_after", "issue:black_frames"} <= reasons, reasons)
        for frame in sheet["frames"]:
            w, h = _jpeg_size(base64.b64decode(frame["data_base64"]))
            self.assertLessEqual((w, h), (270, 480))
            self.assertIn(frame["asset_id"], (moving, black))
        self.post("montage-contact-sheet", {"session": "shoot", "variant": "angle-a", "revision": p["revision"] - 1}, 409)
        self.post("montage-contact-sheet", {"session": "shoot", "variant": "angle-a", "revision": p["revision"], "x": 1}, 400)

        # MCP: same service, same frame consent and quota (one unit per thumbnail).
        client = StudioClient(self.server.server_port)
        origin = {"Origin": "http://" + self.host}
        body = dict(session="shoot", assets=[moving, black], text=True, prepare=True, variant="angle-a", edit=True)

        def grant(**kw):
            status, raw = self.req("POST", "/api/library/grant-session", {**body, **kw}, origin)
            self.assertEqual(status, 200, raw)
            return {"scope": call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"],
                    "variant": "angle-a", "revision": p["revision"]}

        args = grant(director={"frames": False, "audio": False})
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_montage_frame", {**args, "contact_sheet": True}, client)
        args = grant(director={"frames": True, "audio": False})
        for bad in ({"contact_sheet": False}, {"contact_sheet": True, "at_ms": 0}, {"contact_sheet": True, "render": "range"}, {}):
            with self.subTest(bad=bad), self.assertRaises(MCPToolError):
                call_tool("pausio_get_montage_frame", {**args, **bad}, client)
        reply = response_for({"id": 1, "method": "tools/call", "params": {
            "name": "pausio_get_montage_frame", "arguments": {**args, "contact_sheet": True}}}, client)["result"]
        self.assertFalse(reply["isError"])
        meta = reply["structuredContent"]
        self.assertEqual(meta["digest"], sheet["digest"])
        self.assertEqual([f["at_ms"] for f in meta["frames"]], [f["at_ms"] for f in sheet["frames"]])
        self.assertEqual(sum(c["type"] == "image" for c in reply["content"]), len(sheet["frames"]))
        self.assertNotIn("data_base64", json.dumps(meta))
        with self.assertRaises(MCPToolError):   # 12 frames/min: a second sheet does not fit
            call_tool("pausio_get_montage_frame", {**args, "contact_sheet": True}, client)
        mcp_ready = call_tool("pausio_get_montage_readiness", {k: args[k] for k in ("scope", "variant", "revision")}, client)
        self.assertEqual(mcp_ready["measurements"]["black_frames"], result["measurements"]["black_frames"])

        # A record bound to another file signature or other thresholds is never trusted.
        import os
        video = next(variant_dir.glob("preview-*.mp4"))
        stamp = video.stat().st_mtime_ns
        os.utime(video, ns=(stamp + 10**9, stamp + 10**9))
        self.assertEqual(self.readiness(p)["measurements"]["black_frames"]["reason"], "not_measured")
        os.utime(video, ns=(stamp, stamp))
        original = sidecars[0].read_text()
        sidecars[0].write_text(original.replace('"freeze_min_ms": 1000', '"freeze_min_ms": 5000'))
        self.assertEqual(self.readiness(p)["measurements"]["black_frames"]["reason"], "not_measured")
        sidecars[0].write_text(original)
        self.assertEqual(self.readiness(p)["measurements"]["black_frames"]["status"], "measured")

        # Edit -> stale: the old measurement is never reused.
        p = self.command(p, "clip.remove", {"clip_id": p["clips"][1]["clip_id"]})
        stale = self.readiness(p)
        self.assertEqual(stale["render"]["status"], "stale")
        self.assertEqual(stale["measurements"]["black_frames"], {"status": "unknown", "reason": "no_current_render"})
        self.assertEqual(by_code(stale, "black_frames"), [])

        # Intentional dip at the remaining cut: measured, not flagged.
        first, second = p["clips"]
        p = self.command(p, "video.transition.add", {"transition": {
            "id": "9" * 32, "left_segment_id": first["clip_id"], "right_segment_id": second["clip_id"],
            "kind": "dip_black", "duration_ms": 600}})
        p = self.render(p)
        dipped = self.readiness(p)
        self.assertEqual(dipped["measurements"]["black_frames"]["status"], "measured")
        self.assertEqual(by_code(dipped, "black_frames"), [])
        # A 600 ms dip yields only a few near-black frames around the cut; any
        # black the detector finds there is inside the exception window.
        self.assertEqual(dipped["measurements"]["black_frames"]["unintended"], 0)
        self.assertEqual(len(list((variant_dir / "signal").glob("preview-*.json"))), 1)


if __name__ == "__main__":
    unittest.main()
