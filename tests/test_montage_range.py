"""Multi-take range previews (#65): pure plan, renderer contract and real FFmpeg/HTTP/MCP E2E."""
from __future__ import annotations

import array
import http.client
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, quote

from pausio.domain import Interval
from pausio.media import MediaError, render
from pausio.preview_window import clip_frames, clip_starts, plan_range, range_window


class RangePlan(unittest.TestCase):
    def test_rendered_clock_follows_frame_rounding_and_concat(self):
        # trim=duration keeps round(span*30) frames; concat restarts after the
        # longer of video and exact-span audio (microseconds).
        self.assertEqual([clip_frames(s) for s in (2010, 2050, 2520, 100)], [60, 62, 76, 3])
        self.assertEqual(clip_starts([2010, 2520, 2730], True), [0, 2010000, 4543333, 7276666])
        self.assertEqual(clip_starts([2010, 2520], False), [0, 2000000, 4533333])

    def test_pieces_cover_window_with_frame_aligned_heads(self):
        spans = [2010, 2520, 2730]
        for has_audio in (True, False):
            starts = clip_starts(spans, has_audio)
            for start in range(0, sum(spans) - 500, 300):
                for duration in (500, 2600, 8000):
                    if start + duration > sum(spans):
                        continue
                    plan = plan_range(spans, (start, duration), has_audio=has_audio)
                    indices = [p[0] for p in plan["pieces"]]
                    self.assertEqual(indices, list(range(indices[0], indices[-1] + 1)))
                    for index, head, tail, frame, sample in plan["pieces"]:
                        self.assertEqual(head % 100, 0)
                        self.assertGreaterEqual(tail - head, 100)
                        self.assertLessEqual(tail, spans[index])
                        # Absolute clock position of the piece start (rounded half up).
                        self.assertEqual(frame, (starts[index] * 60 + 1_000_000) // 2_000_000 + head * 3 // 100)
                        self.assertEqual(sample, (starts[index] * 96 + 1000) // 2000 + head * 48)
                    self.assertLessEqual(plan["frame_offset"] * 1000 / 30, start)
                    self.assertLessEqual(plan["sample_offset"] / 48, start)
                    # Pre-roll for stateful audio unless the window starts the timeline.
                    self.assertTrue(plan["pre_roll_ms"] >= 400 or start < 500, (start, plan))
        plan = plan_range(spans, (3800, 2400), has_audio=True)
        self.assertEqual(plan["pieces"], [(1, 1200, 2520, 96, 154080), (2, 0, 1957, 136, 218080)])

    def test_window_validation_and_quantization(self):
        self.assertEqual(range_window(1234, 2549, 7260), (1200, 2500))
        self.assertEqual(range_window(6900, 5000, 7260), (2200, 5000))   # clamped to the end
        self.assertEqual(range_window(0, 8000, 2050), (0, 2000))
        for bad in ((-1, 1000, 7000), (0, 499, 7000), (0, 8001, 7000), (7000, 1000, 7000),
                    (0, 1000, 450), ("0", 1000, 7000), (0, True, 7000), (0.0, 1000, 7000)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                range_window(*bad)
        for bad in ((150, 1000), (0, 1050), (0, 400), (0, 8100), (-100, 1000), (7000, 800)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan_range([2010, 2520, 2730], bad, has_audio=True)


class RangeCatalog(unittest.TestCase):
    def test_declared_shapes_and_flag_agree(self):
        from pausio.mcp_tool_catalog import TOOLS, capabilities_report
        tools = {t["name"]: t["inputSchema"] for t in TOOLS}
        self.assertEqual(len(TOOLS), 84)  # 69 legacy + 15 v3 proposal-tree tools during the transition
        prepare = tools["pausio_prepare_montage_preview"]
        self.assertEqual(prepare["properties"]["kind"]["enum"], ["preview", "review", "range"])
        self.assertEqual(prepare["required"], ["scope", "variant", "revision", "kind"])
        self.assertEqual((prepare["properties"]["duration_ms"]["minimum"], prepare["properties"]["duration_ms"]["maximum"]), (500, 8000))
        for name in ("pausio_get_montage_frame", "pausio_get_montage_audio"):
            self.assertEqual(tools[name]["properties"]["render"]["enum"], ["preview", "range", "natural", "balanced", "tight"])
            self.assertNotIn("render", tools[name]["required"])
        flag = capabilities_report()["feature_flags"]["range_preview"]
        self.assertEqual(flag, {"available": True, "requires": ["studio_grant.prepare"]})


class RangeRenderContract(unittest.TestCase):
    def test_range_render_requires_multisource_and_exact_window(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "a.mp4"
            source.touch()
            with patch("pausio.media.require_binary", return_value="ffmpeg"):
                with self.assertRaises(MediaError):
                    render(source, Path(td) / "r.mp4", (Interval(0, 2000),), has_audio=False,
                           dry_run=True, range_window=(0, 1000))
                common = dict(has_audio=True, dry_run=True, size=(540, 960),
                              clip_sources=((source, True), (source, True)))
                segs = (Interval(0, 2010), Interval(500, 3020))
                for window in ((50, 1000), (0, 1050), [0, 1000], (4400, 500)):
                    with self.subTest(window=window), self.assertRaises(MediaError):
                        render(source, Path(td) / "r.mp4", segs, range_window=window, **common)
                with self.assertRaises(MediaError):
                    render(source, Path(td) / "r.mp4", segs, range_window=(0, 1000), output_window=(0, 1000), **common)
                with self.assertRaises(MediaError):
                    render(source, Path(td) / "r.mp4", segs, range_window=(0, 1000), audio_report={}, **common)
                cmd = render(source, Path(td) / "r.mp4", segs, range_window=(2700, 1000), **common)
        graph = cmd[cmd.index("-filter_complex") + 1]
        # Only the second clip is decoded, from a 100 ms aligned head (pre-roll
        # reaches 2200 ms; the clip starts at 2010 ms on the rendered clock),
        # and the result is cut on that clock: frame 60 + 3, sample 2010*48 + 4800.
        self.assertEqual(cmd.count("-i"), 1)
        self.assertEqual(cmd[cmd.index("-ss") + 1], "0.600")
        self.assertIn("settb=1/30,setpts=PTS+63,fps=30", graph)
        self.assertIn("[outv]trim=start=2.7:end=3.7,setpts=PTS-STARTPTS[rangev]", graph)
        self.assertIn("atrim=start_sample=28320:end_sample=76320", graph)
        self.assertNotIn("concat=", graph)


def _fixtures(folder: Path):
    a, b = folder / "first.mp4", folder / "second.mp4"
    # Every frame differs (testsrc counters) so an off-by-one frame is detectable.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=330:beep_factor=3:sample_rate=48000:duration=6",
                    "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(a)],
                   check=True, timeout=60)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=240x320:r=25:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=550:sample_rate=44100:duration=6",
                    "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(b)],
                   check=True, timeout=60)
    return a, b


def _frame(path, at_s):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", f"{at_s:.4f}", "-i", str(path), "-frames:v", "1",
                                   "-vf", "scale=135:240", "-pix_fmt", "gray", "-f", "rawvideo", "-"], timeout=30)
    return raw


def _pcm(path, at_s, duration_s=0.2):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", f"{at_s:.4f}", "-i", str(path), "-t", str(duration_s),
                                   "-ac", "1", "-ar", "48000", "-f", "s16le", "-"], timeout=30)
    samples = array.array("h")
    samples.frombytes(raw[:len(raw) // 2 * 2])
    return samples


def _mad(x, y):
    return sum(abs(p - q) for p, q in zip(x, y)) / max(1, min(len(x), len(y)))


def _rms(values):
    values = list(values)
    return math.sqrt(sum(v * v for v in values) / max(1, len(values)))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class MontageRangeStudio(unittest.TestCase):
    def setUp(self):
        from pausio.media import ffmpeg_has_filter
        from pausio.studio import StudioWorkspace, create_server
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.lib = self.root / "library"
        self.a, self.b = _fixtures(self.root)
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=self.lib)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = f"127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        if self.server.library_studio.worker:
            self.server.library_studio.worker.join(timeout=60)
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace.close()
        self.temp.cleanup()

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection(self.host, timeout=60)
        headers = {"X-Pausio-Client": "studio", **(headers or {})}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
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

    def command(self, p, kind, payload, expected=200):
        return self.post("command", {"session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                     "type": kind, "payload": payload}, expected)

    def upload(self, path):
        status, raw = self.req("POST", "/api/library/upload", path.read_bytes(),
                               {"Content-Type": "application/octet-stream", "X-Pausio-Session": "shoot",
                                "X-Filename": quote(path.name)})
        self.assertEqual(status, 200, raw)
        return json.loads(raw)["asset_id"]

    def wait_job(self, ok=True):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            state = self.state()
            if state["job"]["status"] != "running":
                if ok:
                    self.assertEqual(state["job"]["status"], "done", state["job"])
                return state
            time.sleep(.15)
        self.fail("job did not finish")

    def range_job(self, p, start, duration, expected=202):
        return self.post("job", {"kind": "range", "session": "shoot", "variant": "angle-a", "revision": p["revision"],
                                 "start_ms": start, "duration_ms": duration}, expected)

    def range_file(self, p, window):
        status, raw = self.req("GET", "/api/library/media?" + urlencode(
            {"session": "shoot", "variant": "angle-a", "kind": "range", "revision": p["revision"],
             "start_ms": window["start_ms"], "duration_ms": window["duration_ms"]}))
        return status, raw

    def build(self):
        from pausio.project_commands import default_multi_audio
        from pausio.scene_templates import catalog
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        a, b = self.upload(self.a), self.upload(self.b)
        p = self.state()["project"]
        for asset, start, end in ((a, 250, 2260), (b, 500, 3020), (a, 1000, 3730)):
            p = self.command(p, "clip.add", {"asset_id": asset, "start_ms": start, "end_ms": end})["project"]
        first, second, third = p["clips"]
        p = self.command(p, "caption.sources.set", {"style": "social", "sources": [{"sha256": a, "cues": [
            {"id": "a" * 32, "start_ms": 300, "end_ms": 1100, "text": "Prima frase"},
            {"id": "b" * 32, "start_ms": 1300, "end_ms": 3500, "text": "Taglio con sottotitolo"}]}]})["project"]
        p = self.command(p, "graphic.overlay.add", {"graphic": {
            "id": "c" * 32, "segment_id": second["clip_id"], "start_ms": 600, "end_ms": 2800, "text": "Grafica",
            "kind": "headline", "animation": "slide", "x_pct": 50, "y_pct": 20, "font_size": 64,
            "color": "#FFFFFF"}})["project"]
        fmt = next(t for t in catalog() if t["id"] == "floating_insight")
        p = self.command(p, "scene.template.add", {"scene": {
            "id": "d" * 32, "template": fmt["id"], "start_ms": 3900, "duration_ms": 2000, "accent": "mint",
            "content": {f["key"]: f["default"] for f in fmt["fields"]}}})["project"]
        p = self.command(p, "video.transform.add", {"effect": {
            "id": "e" * 32, "segment_id": second["clip_id"], "kind": "slow_push", "start_ms": 700, "end_ms": 2900,
            "start_scale_pct": 100, "end_scale_pct": 125, "anchor_x_pct": 50, "anchor_y_pct": 40}})["project"]
        p = self.command(p, "video.transform.add", {"effect": {
            "id": "f" * 32, "segment_id": third["clip_id"], "kind": "punch", "start_ms": 1200, "end_ms": 2400,
            "start_scale_pct": 118, "end_scale_pct": 118, "anchor_x_pct": 40, "anchor_y_pct": 50}})["project"]
        p = self.command(p, "video.transition.add", {"transition": {
            "id": "9" * 32, "left_segment_id": first["clip_id"], "right_segment_id": second["clip_id"],
            "kind": "dip_black", "duration_ms": 400}})["project"]
        p = self.command(p, "audio.master.configure", {**default_multi_audio(), "enabled": True})["project"]
        return a, b, p

    def preview_path(self, p):
        status, raw = self.req("GET", "/api/library/media?" + urlencode(
            {"session": "shoot", "variant": "angle-a", "kind": "preview", "revision": p["revision"]}))
        self.assertEqual(status, 200)
        path = self.root / f"full-{p['revision']}.mp4"
        path.write_bytes(raw)
        return path

    def test_range_matches_full_render_caches_and_invalidates(self):
        from pausio import montage_range
        _, _, p = self.build()
        # Readiness, compare and the measurement ledger never see a range.
        self.range_job(p, 1700, 2600)
        state = self.wait_job()
        rng = state["job"]["range"]
        self.assertEqual((rng["start_ms"], rng["duration_ms"], rng["revision"]), (1700, 2600, p["revision"]))
        self.assertEqual(rng["audio_master"], "full_timeline_plan")
        self.assertFalse(rng["loudness_measured"])
        self.assertFalse(state["project"]["preview_ready"])
        self.assertIsNone(state["project"]["preview_audio"])
        self.assertEqual([r["start_ms"] for r in state["project"]["preview_ranges"]], [1700])
        variant_dir = self.lib / "assemblies" / "shoot" / "angle-a"
        self.assertEqual(list(variant_dir.glob("preview-*")) + list(variant_dir.glob("review-*")), [])
        self.assertFalse((variant_dir / "measurements").exists())
        readiness = self.post("montage-readiness", {"session": "shoot", "variant": "angle-a", "revision": p["revision"]})
        self.assertEqual(readiness["render"]["status"], "absent")
        self.assertIn("render_absent", {i["code"] for i in readiness["issues"]})
        compare = self.post("montage-compare", {"session": "shoot", "variant": "angle-a", "revision": p["revision"]})
        self.assertEqual(compare["candidate"]["loudness"]["status"], "unknown")

        # Full preview of the same revision, then a second range across the other cut.
        self.post("job", {"kind": "preview", "session": "shoot", "variant": "angle-a", "revision": p["revision"]}, 202)
        state = self.wait_job()
        self.assertTrue(state["project"]["preview_ready"])
        self.range_job(p, 3700, 2400)
        state = self.wait_job()
        self.assertEqual(len(state["project"]["preview_ranges"]), 2)
        full = self.preview_path(p)
        windows = {(r["start_ms"], r["duration_ms"]): r for r in state["project"]["preview_ranges"]}
        for start, duration in windows:
            status, raw = self.range_file(p, {"start_ms": start, "duration_ms": duration})
            self.assertEqual(status, 200)
            path = self.root / f"range-{start}.mp4"
            path.write_bytes(raw)
            for tau in (0.05, 0.4, 0.8, 1.3, 1.9, 2.3):
                if tau * 1000 >= duration - 50:
                    continue
                with self.subTest(window=start, tau=tau):
                    expected, actual = _frame(full, start / 1000 + tau), _frame(path, tau)
                    self.assertEqual(len(expected), len(actual))
                    self.assertLess(_mad(expected, actual), 3.0)
            # The oracle discriminates: the same comparison 100 ms off is clearly worse.
            matched = _mad(_frame(full, start / 1000 + 0.8), _frame(path, 0.8))
            self.assertGreater(_mad(_frame(full, start / 1000 + 0.9), _frame(path, 0.8)), max(4.0, 3 * matched))
            for tau in (0.1, 0.9, 1.6):
                with self.subTest(window=start, audio=tau):
                    expected, actual = _pcm(full, start / 1000 + tau), _pcm(path, tau)
                    n = min(len(expected), len(actual))
                    self.assertGreater(n, 9000)
                    self.assertGreater(_rms(expected[:n]), 300)
                    self.assertLess(_rms(expected[i] - actual[i] for i in range(n)), 0.12 * _rms(expected[:n]))
        # Full-preview measurement is untouched by range renders.
        self.assertEqual(len(list((variant_dir / "measurements").glob("*.json"))), 1)
        self.assertEqual(self.post("montage-readiness", {"session": "shoot", "variant": "angle-a",
                                                         "revision": p["revision"]})["render"]["status"], "current")

        # Cache reuse: same fingerprint returns at once without any render.
        video = next((variant_dir / "ranges").glob("range-*.mp4"))
        with patch("pausio.montage_range.render", side_effect=AssertionError("re-rendered")):
            job = self.range_job(p, 1750, 2580)   # quantizes to the cached (1700, 2600)
            self.assertEqual(job["status"], "done")
            self.assertTrue(job["range"]["reused"])
            self.assertEqual((job["range"]["start_ms"], job["range"]["duration_ms"]), (1700, 2600))
        self.assertTrue(video.exists())

        # Bounds and shape errors fail closed; nothing is started.
        for start, duration in ((-1, 1000), (0, 400), (0, 9000), (8000, 1000), ("0", 1000), (0, 1000.0)):
            with self.subTest(start=start, duration=duration):
                self.range_job(p, start, duration, 400)
        self.post("job", {"kind": "range", "session": "shoot", "variant": "angle-a", "revision": p["revision"],
                          "start_ms": 0}, 400)
        self.post("job", {"kind": "range", "session": "shoot", "variant": "angle-a", "revision": p["revision"] - 1,
                          "start_ms": 0, "duration_ms": 1000}, 409)   # stale revision
        clamped = self.range_job(p, 7000, 3000)
        self.assertEqual(clamped["window"], {"start_ms": 4200, "duration_ms": 3000})
        self.wait_job()

        # Undo makes every range stale: not listed, not served, not observable.
        old = dict(p)
        p = self.command(p, "history.undo", {})["project"]
        self.assertEqual(p["preview_ranges"], [])
        self.assertFalse(p["preview_ready"])
        self.assertEqual(self.range_file(old, {"start_ms": 1700, "duration_ms": 2600})[0], 400)
        self.assertEqual(self.range_file(p, {"start_ms": 1700, "duration_ms": 2600})[0], 400)
        p = self.command(p, "history.redo", {})["project"]
        self.assertEqual(p["preview_ranges"], [])   # new revision, new document digest
        # Bounded cache per variant.
        self.assertLessEqual(len(list((variant_dir / "ranges").glob("range-*.mp4"))), montage_range.RANGE_KEEP)

    def test_range_matches_full_render_with_music_pip_and_manual_gain(self):
        self.post("create", {"session": "shoot", "title": "Shoot"})
        self.post("variant", {"session": "shoot", "variant": "angle-a"})
        a, b = self.upload(self.a), self.upload(self.b)
        p = self.state()["project"]
        for asset, start, end in ((a, 250, 2260), (b, 500, 3020)):
            p = self.command(p, "clip.add", {"asset_id": asset, "start_ms": start, "end_ms": end})["project"]
        wav, png = self.root / "music.wav", self.root / "picture.png"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=880:beep_factor=2:duration=4",
                        "-c:a", "pcm_s16le", str(wav)], check=True, timeout=30)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=lime:s=96x96", "-frames:v", "1",
                        "-threads", "1", str(png)], check=True, timeout=30)
        origin = {"Origin": "http://" + self.host}

        def asset(path, role):
            status, raw = self.req("POST", "/api/library/composition-upload", path.read_bytes(),
                                   {"Content-Type": "application/octet-stream", "X-Pausio-Session": "shoot",
                                    "X-Filename": path.name, "X-Pausio-Role": role, **origin})
            self.assertEqual(status, 200, raw)
            return json.loads(raw)

        music, picture = asset(wav, "music"), asset(png, "image")
        p = self.command(p, "audio.add", {"clip": {"id": "a" * 32, "asset_sha256": music["sha256"], "filename": music["filename"],
                                                   "start_ms": 600, "duration_ms": 3400, "gain_db": -8, "muted": False}})["project"]
        p = self.command(p, "image.overlay.add", {"image": {"id": "b" * 32, "asset_sha256": picture["sha256"],
                                                            "filename": picture["filename"], "start_ms": 1500,
                                                            "duration_ms": 2500, "x_pct": 50, "y_pct": 50, "width_pct": 50}})["project"]
        p = self.command(p, "clip.audio.gain", {"clip_id": p["clips"][0]["clip_id"], "gain_db": -3})["project"]
        p = self.command(p, "audio.mixer.configure", {"voice_gain_db": -4, "voice_muted": False,
                                                      "fx_gain_db": -2, "fx_muted": False})["project"]
        self.post("job", {"kind": "preview", "session": "shoot", "variant": "angle-a", "revision": p["revision"]}, 202)
        self.assertTrue(self.wait_job()["project"]["preview_ready"])
        self.range_job(p, 2200, 2000)
        state = self.wait_job()
        self.assertEqual(state["job"]["range"]["audio_master"], "not_requested")
        full = self.preview_path(p)
        status, raw = self.range_file(p, {"start_ms": 2200, "duration_ms": 2000})
        self.assertEqual(status, 200)
        path = self.root / "range.mp4"
        path.write_bytes(raw)
        for tau in (0.05, 0.5, 1.0, 1.7):
            with self.subTest(tau=tau):
                self.assertLess(_mad(_frame(full, 2.2 + tau), _frame(path, tau)), 3.0)
        for tau in (0.1, 0.8, 1.5):
            with self.subTest(audio=tau):
                expected, actual = _pcm(full, 2.2 + tau), _pcm(path, tau)
                n = min(len(expected), len(actual))
                self.assertGreater(_rms(expected[:n]), 300)
                self.assertLess(_rms(expected[i] - actual[i] for i in range(n)), 0.12 * _rms(expected[:n]))

    def test_mcp_range_parity_consent_and_staleness(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool, response_for
        from pausio.media_observation import frame_jpeg
        a, b, p = self.build()
        client = StudioClient(self.server.server_port)
        origin = {"Origin": "http://" + self.host}
        body = dict(session="shoot", assets=[a, b], text=True, prepare=True, variant="angle-a", edit=True)

        def grant(**kw):
            self.assertEqual(self.req("POST", "/api/library/grant-session", {**body, **kw}, origin)[0], 200)
            return {"scope": call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"], "variant": "angle-a"}

        args = grant(director={"frames": False, "audio": False})

        def call(name, **kw):
            return call_tool("pausio_" + name, {**args, **kw}, client)

        rev = p["revision"]
        for bad in (dict(kind="range"), dict(kind="range", start_ms=0), dict(kind="preview", start_ms=0, duration_ms=1000),
                    dict(kind="range", start_ms=0, duration_ms=200), dict(kind="export")):
            with self.subTest(bad=bad), self.assertRaises(MCPToolError):
                call("prepare_montage_preview", revision=rev, **bad)
        accepted = call("prepare_montage_preview", revision=rev, kind="range", start_ms=2333, duration_ms=2000)
        self.assertEqual(accepted["window"], {"start_ms": 2300, "duration_ms": 2000})
        self.assertFalse(accepted["shared_media"])
        self.wait_job()
        job = call("get_montage_job")["job"]
        self.assertEqual((job["kind"], job["status"]), ("range", "done"))
        studio_ranges = self.state()["project"]["preview_ranges"]
        self.assertEqual(job["range"], {**studio_ranges[0], "reused": False})
        self.assertEqual(call("get_montage")["preview_ranges"], studio_ranges)
        # Same consent as the full preview: no modality, no samples.
        with self.assertRaises(MCPToolError):
            call("get_montage_frame", revision=rev, at_ms=2500, render="range")
        args.update(grant(director={"frames": True, "audio": True}))

        def sample(name, kind, **kw):
            result = response_for({"id": 1, "method": "tools/call", "params": {
                "name": "pausio_" + name, "arguments": {**args, "revision": rev, **kw}}}, client)["result"]
            self.assertFalse(result["isError"], result.get("content", [])[:1])
            self.assertEqual(result["content"][-1]["type"], kind)
            return result

        image = sample("get_montage_frame", "image", at_ms=2900, render="range")
        meta = image["structuredContent"]
        self.assertEqual((meta["render"], meta["timebase"], meta["project_revision"]), ("range", "edited_output", rev))
        self.assertEqual(meta["range"]["start_ms"], 2300)
        status, raw = self.range_file(p, {"start_ms": 2300, "duration_ms": 2000})
        self.assertEqual(status, 200)
        local = self.root / "served.mp4"
        local.write_bytes(raw)
        import base64
        self.assertEqual(base64.b64decode(image["content"][-1]["data"]), frame_jpeg(local, 600, library_input=True))
        audio = sample("get_montage_audio", "audio", start_ms=2400, duration_ms=1500, render="range")
        self.assertEqual(audio["structuredContent"]["render"], "range")
        for kw in (dict(at_ms=2200), dict(at_ms=4300), dict(at_ms=2500, render="final")):
            with self.subTest(kw=kw), self.assertRaises(MCPToolError):
                call("get_montage_frame", revision=rev, **kw)
        with self.assertRaises(MCPToolError):   # excerpt must fit inside the range
            call("get_montage_audio", revision=rev, start_ms=3500, duration_ms=1000, render="range")
        with self.assertRaises(MCPToolError):   # no full preview exists yet
            call("get_montage_frame", revision=rev, at_ms=2500)
        # Re-request under the current grant: served from cache, no render.
        again = call("prepare_montage_preview", revision=rev, kind="range", start_ms=2300, duration_ms=2000)
        self.assertEqual((again["status"], again["range"]["reused"]), ("done", True))
        # A stale range is never reported, observed or served after an edit.
        new = call("apply_montage_edits", revision=rev, commands=[{"type": "history.undo", "payload": {}}])["revision"]
        job = call("get_montage_job")["job"]
        self.assertEqual(job["kind"], "range")
        self.assertNotIn("range", job)
        self.assertEqual(call("get_montage")["preview_ranges"], [])
        for revision in (rev, new):
            with self.assertRaises(MCPToolError):
                call_tool("pausio_get_montage_frame", {**args, "revision": revision, "at_ms": 2900, "render": "range"}, client)


if __name__ == "__main__":
    unittest.main()
