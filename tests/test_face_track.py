"""W2-C face-aware placement: per-take face track, output projection, layout, recipes."""
from __future__ import annotations

import http.client
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, quote

from pausio import face_layout as fl
from pausio import face_track as ft
from pausio import montage_layout as ml
from pausio import montage_readiness as mr
from pausio import scene_recipes as sr
from pausio.project_commands import ProjectTape, MULTI_SOURCE_MEDIA

A = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 10000, "has_audio": True}
B = {**A, "sha256": "b" * 64, "filename": "b.mp4"}
OK = {"clips": {}, "composition": {}}
ABSENT = {"kind": "preview", "status": "absent", "revision": None, "report": None, "signal": None}
SECRET = "Testo privato del sottotitolo"


def tape(*clips, cues=None):
    p = ProjectTape(MULTI_SOURCE_MEDIA)
    for ident, source, a, b in clips:
        p = p.append("clip.add", {"clip_id": ident * 32, "source": source, "start_ms": a, "end_ms": b})
    if cues:
        p = p.append("caption.sources.set", {"style": "social", "sources": cues})
    return p


def track(boxes, *, duration=10000, interval=500, aspect=9 / 16):
    """boxes: callable t_ms -> (cx, cy, w, h) | None (normalized display frame)."""
    raw = []
    for t in range(0, duration + 1, interval):
        box = boxes(t)
        raw.append((t, [] if box is None else [(box[0] - box[2] / 2, box[1] - box[3] / 2, box[2], box[3], 20)]))
    return ft.build_track(raw, interval_ms=interval, duration_ms=duration, frame=(360, 640), aspect=aspect,
                          detector_id="test")


def graphic(segment, start, end, x=50, y=30, size=48, ident="9"):
    return {"id": ident * 32, "segment_id": segment, "start_ms": start, "end_ms": end, "text": "Titolo",
            "kind": "headline", "animation": "fade", "x_pct": x, "y_pct": y, "font_size": size, "color": "#FFFFFF"}


# A centred speaker face: box 0.30 x 0.17 of the portrait frame around (0.5, 0.42).
CENTER = (0.5, 0.42, 0.30, 0.17)


class TrackDocument(unittest.TestCase):
    def test_smoothing_gap_fill_coverage_and_privacy(self):
        def boxes(t):
            if t in (2000, 2500):           # short dropout: interpolated
                return None
            if 6000 <= t < 9000:            # long gap: stays empty
                return None
            if t == 4000:                   # single jittery outlier: median-smoothed away
                return (0.9, 0.42, 0.30, 0.17)
            return CENTER
        doc = track(boxes)
        self.assertEqual(doc["format"], "pausio-face-track")
        self.assertEqual(doc["method"], ft.METHOD)
        rows = {r[0]: r for r in doc["samples"]}
        self.assertEqual(rows[2000][6], 1)          # interpolated flag
        self.assertEqual(len(rows[7000]), 1)        # long gap not invented
        self.assertAlmostEqual(rows[4000][1], 0.5, places=3)
        self.assertEqual(doc["summary"]["status"], "ready")
        self.assertEqual(doc["summary"]["interpolated"], 2)
        self.assertLess(doc["summary"]["coverage_pct"], 100)
        self.assertGreater(doc["summary"]["coverage_pct"], 60)
        # No image/identity fields; only numbers and fixed labels.
        self.assertEqual(doc["privacy"], {"images_stored": False, "identity": False, "local_only": True})
        raw = json.dumps(doc)
        self.assertLess(len(raw), 4000)
        for word in ("jpeg", "base64", "data:", "embedding", "png"):
            self.assertNotIn(word, raw.lower())
        self.assertEqual(ft.validate_track(json.loads(raw)), doc)

    def test_multi_face_and_no_face(self):
        raw = [(t, [(0.3, 0.3, 0.2, 0.1, 10), (0.6, 0.3, 0.2, 0.1, 8)]) for t in range(0, 2001, 500)]
        doc = ft.build_track(raw, interval_ms=500, duration_ms=2000, frame=(360, 640), aspect=.5625, detector_id="t")
        self.assertEqual(doc["summary"]["multi_face_samples"], 5)
        empty = ft.build_track([(0, []), (500, [])], interval_ms=500, duration_ms=500, frame=(360, 640),
                               aspect=.5625, detector_id="t")
        self.assertEqual(empty["summary"]["status"], "no_face")
        self.assertIsNone(empty["summary"]["median_box"])

    def test_validation_fails_closed(self):
        doc = track(lambda t: CENTER, duration=1000)
        for mutate in (lambda d: d.update(extra=1), lambda d: d.update(version=99),
                       lambda d: d["samples"].append([0]), lambda d: d["samples"][0].__setitem__(1, 1.5),
                       lambda d: d["frame"].update(aspect=0)):
            bad = json.loads(json.dumps(doc))
            mutate(bad)
            with self.assertRaises(ValueError):
                ft.validate_track(bad)

    def test_bounded_sampling(self):
        self.assertEqual(ft.sample_interval(60_000), 500)
        self.assertEqual(ft.sample_interval(30 * 60 * 1000), 500)
        self.assertEqual(ft.analysis_size(1080, 1920), (360, 640))
        self.assertEqual(ft.analysis_size(1920, 1080), (360, 202))
        self.assertEqual(ft.analysis_size(200, 300), (200, 300))  # never upscaled

    def test_missing_opencv_is_actionable(self):
        import builtins
        real = builtins.__import__

        def fake(name, *args, **kwargs):
            if name == "cv2":
                raise ImportError("no cv2")
            return real(name, *args, **kwargs)
        with patch("builtins.__import__", side_effect=fake):
            with self.assertRaises(ft.FaceTrackUnavailable) as ctx:
                ft.opencv_detector()
        self.assertIn("pausio[face]", str(ctx.exception))


class Projection(unittest.TestCase):
    def test_projection_through_cuts_and_letterbox(self):
        left = lambda t: (0.3, 0.4, 0.2, 0.1) if t < 5000 else (0.7, 0.4, 0.2, 0.1)  # noqa: E731
        p = tape(("1", A, 6000, 8000), ("2", A, 1000, 3000))
        proj = fl.project(p, {A["sha256"]: track(left)})
        self.assertEqual(proj["summary"]["status"], "computed")
        first = [s for s in proj["samples"] if s["clip_id"] == "1" * 32]
        second = [s for s in proj["samples"] if s["clip_id"] == "2" * 32]
        self.assertEqual((first[0]["start_ms"], first[-1]["end_ms"]), (0, 2000))
        self.assertEqual((second[0]["start_ms"], second[-1]["end_ms"]), (2000, 4000))
        # Clip 1 (source 6-8 s): face on the right; clip 2 (source 1-3 s): face on the left.
        self.assertGreater(first[1]["face"][0], 540)
        self.assertLess(second[1]["face"][2], 540)
        # Portrait 9:16 fills the canvas: x0 of a box at cx=.3,w=.2 = 0.2*1080 minus 10 % padding.
        self.assertAlmostEqual(second[1]["face"][0], 0.2 * 1080 - 0.1 * 0.2 * 1080, delta=1)
        # Landscape source is letterboxed: a centred face lands near the vertical centre band.
        land = fl.project(tape(("1", A, 0, 1000)), {A["sha256"]: track(lambda t: (0.5, 0.5, 0.1, 0.2), aspect=16 / 9)})
        box = land["samples"][0]["face"]
        band = 1080 / (16 / 9)
        self.assertGreater(box[1], (1920 - band) / 2 - 1)
        self.assertLess(box[3], (1920 + band) / 2 + band * 0.2)

    def test_transform_zoom_is_mirrored(self):
        p = tape(("1", A, 0, 4000))
        effect = {"id": "f" * 32, "segment_id": "1" * 32, "start_ms": 1000, "end_ms": 3000, "kind": "punch",
                  "start_scale_pct": 120, "end_scale_pct": 120, "anchor_x_pct": 50, "anchor_y_pct": 50}
        zoomed = p.append("video.transform.add", {"effect": effect})
        tracks = {A["sha256"]: track(lambda t: (0.5, 0.5, 0.2, 0.1))}
        plain = {s["start_ms"]: s for s in fl.project(p, tracks)["samples"]}
        moved = {s["start_ms"]: s for s in fl.project(zoomed, tracks)["samples"]}
        w_plain = plain[1750]["face"][2] - plain[1750]["face"][0]
        w_zoom = moved[1750]["face"][2] - moved[1750]["face"][0]
        self.assertAlmostEqual(w_zoom / w_plain, 1.2, places=2)
        self.assertTrue(moved[1750]["transformed"])
        self.assertEqual(moved[250]["face"], plain[250]["face"])  # outside the effect window
        z, ax, ay = fl.transform_at({**effect, "kind": "slow_push", "start_scale_pct": 100, "end_scale_pct": 130}, 3000)
        self.assertAlmostEqual(z, 1.3, places=2)
        z, _, _ = fl.transform_at({**effect, "kind": "pulse", "start_scale_pct": 100, "end_scale_pct": 120}, 1900)
        self.assertAlmostEqual(z, 1.2, places=3)  # hold phase

    def test_hidden_split_and_untracked(self):
        p = tape(("1", A, 0, 4000), ("2", B, 0, 2000))
        from pausio.scene_templates import catalog
        fmt = next(t for t in catalog() if t["id"] == "metric_spotlight")
        scene = {"id": "5" * 32, "template": "metric_spotlight", "start_ms": 0, "duration_ms": 2000,
                 "accent": "mint", "content": {f["key"]: f["default"] for f in fmt["fields"]}}
        p = p.append("scene.template.add", {"scene": scene})
        proj = fl.project(p, {A["sha256"]: track(lambda t: CENTER)})
        self.assertEqual(proj["summary"]["status"], "partial")
        self.assertEqual(proj["summary"]["reason"], "untracked_clips")
        self.assertEqual(proj["summary"]["untracked_ms"], 2000)
        self.assertGreaterEqual(proj["summary"]["hidden_ms"], 1750)
        unknown = fl.project(p, {})
        self.assertEqual(unknown["summary"]["status"], "unknown")
        self.assertIn("face-track", unknown["summary"]["hint"])


class LayoutAndPlacement(unittest.TestCase):
    def setUp(self):
        self.tracks = {A["sha256"]: track(lambda t: CENTER)}

    def test_graphic_over_face_and_caption_below(self):
        cues = [{"sha256": A["sha256"], "cues": [{"id": "c" * 32, "start_ms": 0, "end_ms": 3000, "text": SECRET}]}]
        p = tape(("1", A, 0, 4000), cues=cues)
        # Face region ~ y 653..1001 px (34-52 %): a card at y 40 % covers it.
        p = p.append("graphic.overlay.add", {"graphic": graphic("1" * 32, 500, 2500, y=40)})
        face = fl.project(p, self.tracks)
        issues, summary = ml.preflight(p, None, face)
        hits = [i for i in issues if i["code"] == "layout_face_overlap"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["measured"]["a_kind"], "graphic")
        self.assertEqual(hits[0]["measured"]["b_kind"], "face")
        self.assertEqual(hits[0]["command"], "graphic.overlay.update")
        self.assertEqual((hits[0]["start"], hits[0]["end"]), (500, 2500))
        self.assertEqual(summary["face_clearance"], "overlap")
        self.assertNotIn(SECRET, json.dumps(issues))
        # Caption at the default 80 % stays below the chin: no caption face issue.
        self.assertFalse([i for i in hits if i["measured"]["a_kind"] == "caption"])
        clean = tape(("1", A, 0, 4000), cues=cues)
        self.assertEqual(ml.preflight(clean, None, fl.project(clean, self.tracks))[1]["face_clearance"], "clear")
        self.assertEqual(ml.preflight(clean)[1]["face_clearance"], "unknown")

    def test_caption_over_mouth_reports_mouth_chin(self):
        cues = [{"sha256": A["sha256"], "cues": [{"id": "c" * 32, "start_ms": 0, "end_ms": 3000, "text": "Ciao"}]}]
        p = tape(("1", A, 0, 4000), cues=cues)
        config = {**p.view.caption_config, "preset": "custom", "y_pct": 50}
        p = p.append("caption.configure", {"config": config})
        issues, _ = ml.preflight(p, None, fl.project(p, self.tracks))
        hit = next(i for i in issues if i["code"] == "layout_face_overlap")
        self.assertEqual((hit["measured"]["a_kind"], hit["measured"]["b_id"]), ("caption", "mouth_chin"))
        self.assertEqual(hit["command"], "caption.configure")

    def test_caption_placement_bounds_and_candidate(self):
        cues = [{"sha256": A["sha256"], "cues": [{"id": "c" * 32, "start_ms": 0, "end_ms": 4000, "text": "Ciao"}]}]
        p = tape(("1", A, 0, 4000), cues=cues)
        result = fl.caption_placement(p, fl.project(p, self.tracks))
        self.assertEqual(result["status"], "suggested")
        self.assertTrue(60 <= result["y_pct"] <= 66)
        self.assertGreaterEqual(result["clear_pct"], fl.CAPTION_CLEAR_PCT)
        self.assertFalse(result["auto_applied"])
        cmd = result["candidate_command"]
        self.assertEqual(cmd["type"], "caption.configure")
        applied = p.append(cmd["type"], cmd["payload"])  # a valid, replayable command
        self.assertEqual(applied.view.caption_config["y_pct"], result["y_pct"])
        # Highest position: one percent higher would cover the mouth/chin more often.
        if result["y_pct"] > 60:
            rect = fl.caption_rect(p.view.caption_config, result["y_pct"] - 1)
            faces = [s for s in fl.project(p, self.tracks)["samples"] if s["state"] == "face"]
            self.assertLess(fl._clear_share(faces, rect), fl.CAPTION_CLEAR_PCT)
        # A low face (mouth inside the band) leaves no clear position in 60–66 %.
        low = {A["sha256"]: track(lambda t: (0.5, 0.55, 0.30, 0.17))}
        blocked = fl.caption_placement(p, fl.project(p, low))
        self.assertEqual(blocked["status"], "no_position_in_band")
        self.assertIsNone(blocked["candidate_command"])
        self.assertTrue(60 <= blocked["best_y_pct"] <= 66)
        self.assertEqual(fl.caption_placement(p, fl.project(p, {}))["status"], "unknown")

    def test_readiness_face_measurements_and_region_consent(self):
        cues = [{"sha256": A["sha256"], "cues": [{"id": "c" * 32, "start_ms": 0, "end_ms": 3000, "text": SECRET}]}]
        p = tape(("1", A, 0, 4000), cues=cues)
        p = p.append("graphic.overlay.add", {"graphic": graphic("1" * 32, 500, 2500, y=40)})
        face = fl.project(p, self.tracks)
        hidden = mr.assess(p, sources=OK, render=ABSENT, face=face, face_regions=False)
        shown = mr.assess(p, sources=OK, render=ABSENT, face=face, face_regions=True)
        self.assertIn("layout_face_overlap", [i["code"] for i in hidden["issues"]])
        self.assertIsNone(hidden["measurements"]["face"]["regions"])
        self.assertFalse(hidden["measurements"]["face"]["regions_included"])
        regions = shown["measurements"]["face"]["regions"]
        self.assertTrue(regions)
        self.assertEqual(set(regions[0]), {"start_ms", "end_ms", "clip_id", "face", "mouth_chin"})
        self.assertEqual(hidden["measurements"]["layout"]["face_clearance"], "overlap")
        # Captions at the default 80 % sit below the band: the suggestion moves them up into 60–66 %.
        self.assertEqual(hidden["measurements"]["face"]["caption_placement"]["status"], "suggested")
        self.assertNotIn(SECRET, json.dumps(shown))
        none = mr.assess(p, sources=OK, render=ABSENT)
        self.assertEqual(none["measurements"]["face"]["status"], "unknown")
        self.assertEqual(none["measurements"]["layout"]["face_clearance"], "unknown")


class Recipes(unittest.TestCase):
    REQUEST = {"recipe_version": 1, "layout": "speaker_only", "beat": "hook", "start_ms": 0, "duration_ms": 2500,
               "slots": {"title": "Tre errori"}}

    def test_card_avoids_face_when_data_exists(self):
        p = tape(("1", A, 0, 4000))
        blind = sr.expand(self.REQUEST, sr.context(p))
        self.assertEqual(blind["geometry"]["face"], {"status": "unknown", "reason": "no_face_data"})
        y0 = blind["commands"][0]["payload"]["graphic"]["y_pct"]
        # A face whose region covers the default card anchor.
        face_cy = y0 / 100
        tracks = {A["sha256"]: track(lambda t: (0.5, face_cy, 0.30, 0.10))}
        facts = fl.recipe_facts(fl.project(p, tracks))
        aware = sr.expand(self.REQUEST, sr.context(p, face=facts))
        y1 = aware["commands"][0]["payload"]["graphic"]["y_pct"]
        self.assertNotEqual(y1, y0)
        self.assertIn("anchor_adjusted_to_face", aware["fallbacks"])
        self.assertEqual(aware["geometry"]["face"]["status"], "checked")
        self.assertEqual(aware["geometry"]["face"]["overlapping_command_indexes"], [])
        # Deterministic: same request + same facts -> same commands.
        self.assertEqual(aware["commands"], sr.expand(self.REQUEST, sr.context(p, face=facts))["commands"])


def face_png(path: Path, cx: int, cy: int, size: int, frame=(360, 640)):
    import cv2
    import numpy as np
    img = np.full((frame[1], frame[0], 3), (90, 110, 90), np.uint8)
    s = size
    cv2.ellipse(img, (cx, cy), (int(s * .5), int(s * .66)), 0, 0, 360, (170, 190, 225), -1)
    ey = cy - int(s * .12)
    for dx in (-1, 1):
        ex = cx + dx * int(s * .2)
        cv2.ellipse(img, (ex, ey - int(s * .1)), (int(s * .13), int(s * .03)), 0, 0, 360, (40, 40, 60), -1)
        cv2.ellipse(img, (ex, ey), (int(s * .1), int(s * .05)), 0, 0, 360, (255, 255, 255), -1)
        cv2.circle(img, (ex, ey), int(s * .045), (30, 30, 30), -1)
    cv2.line(img, (cx, ey + int(s * .05)), (cx - int(s * .04), cy + int(s * .15)), (120, 140, 175), max(1, s // 40))
    cv2.ellipse(img, (cx, cy + int(s * .32)), (int(s * .18), int(s * .05)), 0, 0, 360, (60, 60, 150), -1)
    cv2.imwrite(str(path), img)


def face_video(folder: Path) -> Path:
    """3 s synthetic portrait take: a drawn face Haar detects, centred at y = 35 %."""
    png = folder / "face.png"
    face_png(png, 180, 224, 140)
    out = folder / "face.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=44100:duration=3", "-t", "3", "-r", "30", "-c:v", "libx264",
                    "-threads", "1", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True, timeout=60)
    return out


def _cv2():
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(_cv2() and shutil.which("ffmpeg") and shutil.which("ffprobe"), "OpenCV + FFmpeg required")
class RealDetectorStudioMCP(unittest.TestCase):
    def setUp(self):
        from pausio.studio import StudioWorkspace, create_server
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.video = face_video(self.root)
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=self.root / "library")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = f"127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        if self.server.library_studio.worker:
            self.server.library_studio.worker.join(timeout=60)
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.workspace.close(); self.temp.cleanup()

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection(self.host, timeout=30)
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

    def wait_job(self):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            state = self.state()
            if state["job"]["status"] != "running":
                self.assertEqual(state["job"]["status"], "done", state["job"])
                return state
            time.sleep(.2)
        self.fail("job did not finish")

    def test_real_haar_track_studio_mcp_parity_and_privacy(self):
        from pausio.local_mcp import StudioClient, call_tool
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        status, raw = self.req("POST", "/api/library/upload", self.video.read_bytes(), {
            "Content-Type": "application/octet-stream", "X-Pausio-Session": "shoot", "X-Filename": quote("face.mp4")})
        self.assertEqual(status, 200, raw)
        asset = json.loads(raw)["asset_id"]
        p = self.state()["project"]
        p = self.post("command", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                  "type": "clip.add", "payload": {"asset_id": asset, "start_ms": 0, "end_ms": 2500}})["project"]
        clip_id = p["clips"][0]["clip_id"]
        p = self.post("command", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                  "type": "graphic.overlay.add",
                                  "payload": {"graphic": graphic(clip_id, 200, 2200, y=35, size=64)}})["project"]
        client = StudioClient(self.server.server_port)
        grant = dict(session="shoot", assets=[asset], text=False, prepare=True, variant="angle-a", edit=True)
        self.assertEqual(self.req("POST", "/api/library/grant-session", grant, {"Origin": "http://" + self.host})[0], 200)
        scope = call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"]
        before = call_tool("pausio_get_montage_readiness", {"scope": scope, "variant": "angle-a",
                                                            "revision": p["revision"]}, client)
        self.assertEqual(before["measurements"]["face"]["status"], "unknown")
        # MCP starts the same take preparation the Studio "Rileva volto" button queues.
        call_tool("pausio_prepare_takes", {"scope": scope, "assets": [asset], "kind": "face-track"}, client)
        self.wait_job()
        takes = call_tool("pausio_list_takes", {"scope": scope}, client)["takes"]
        self.assertIn("face-track", takes[0]["ready"])
        evidence = call_tool("pausio_get_take_evidence", {"scope": scope, "asset_id": asset,
                                                          "include_transcript": False}, client)
        summary = evidence["face_track"]
        self.assertEqual(summary["status"], "ready")
        self.assertGreater(summary["coverage_pct"], 80)
        self.assertEqual(set(summary), {"status", "coverage_pct", "samples", "multi_face_pct", "method", "version",
                                        "sample_interval_ms"})
        self.assertFalse(any(isinstance(v, (list, dict)) for v in summary.values()))  # no per-sample boxes
        # Cached boxes only: the derived JSON holds numbers, no image bytes.
        derived = [d for d in self.state()["takes"][0]["derived"] if d["kind"] == "face-track"]
        self.assertEqual(len(derived), 1)
        self.assertLess(derived[0]["size_bytes"], 4096)
        self.assertNotIn("samples", derived[0]["metadata"])
        args = {"session": "shoot", "variant": "angle-a", "revision": p["revision"]}
        local = self.post("montage-readiness", args)
        remote = call_tool("pausio_get_montage_readiness", {"scope": scope, "variant": "angle-a",
                                                            "revision": p["revision"]}, client)
        face_local, face_remote = local["measurements"]["face"], remote["measurements"]["face"]
        self.assertEqual(face_local["status"], "computed")
        self.assertTrue(face_local["regions"])
        self.assertIsNone(face_remote["regions"])  # no frame consent in this grant
        for key in ("status", "coverage_pct", "face_clearance", "face_overlaps", "caption_placement"):
            self.assertEqual(face_local[key], face_remote[key], key)
        # The synthetic face is centred at y 35 %: the card at 35 % covers it.
        hit = [i for i in remote["issues"] if i["code"] == "layout_face_overlap"]
        self.assertTrue(hit)
        self.assertEqual(hit[0]["candidate_command"]["type"], "graphic.overlay.update")
        region = face_local["regions"][0]["face"]
        self.assertLess(region[1], 0.35 * 1920)
        self.assertGreater(region[3], 0.35 * 1920)
        # Readiness is read-only: nothing applied.
        self.assertEqual(self.state()["project"]["revision"], p["revision"])

    def test_missing_opencv_fails_the_item_with_hint(self):
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        status, raw = self.req("POST", "/api/library/upload", self.video.read_bytes(), {
            "Content-Type": "application/octet-stream", "X-Pausio-Session": "shoot", "X-Filename": quote("face.mp4")})
        asset = json.loads(raw)["asset_id"]
        with patch("pausio.face_track.opencv_detector", side_effect=ft.FaceTrackUnavailable(ft.INSTALL_HINT)):
            self.post("job", {"kind": "face-track", "session": "shoot", "assets": [asset]}, 202)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and self.state()["job"]["status"] == "running":
                time.sleep(.1)
        job = self.state()["job"]
        self.assertEqual(job["failed"], 1)
        self.assertIn("pausio[face]", job["results"][0]["error"])
