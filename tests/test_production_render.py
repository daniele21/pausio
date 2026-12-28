"""Track B (render): path composition, digest, render queue integration, compare, readiness, media.

Real FFmpeg on tiny synthetic takes. Track A's store (``load_node``/``load_path``)
is stubbed with in-memory node dicts that follow the documented keys.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pausio import production_render as pr
from pausio import production_tree_store as tree_store
from pausio import render_queue as rq
from pausio.media import probe
from pausio.production_contract import ProductionError
from pausio.project_commands import multi_output_captions, multi_output_clips
from pausio.studio_library import SessionStudio

SESSION = "shoot"
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas/pausio-production-tree-v3.schema.json").read_text())


def schema_errors(definition: str, value) -> list[str]:
    """Validate against a frozen v3 schema definition (same subset validator as the contract test)."""
    try:
        from test_production_contract import check
    except ImportError:  # python -m unittest tests.test_production_render
        from tests.test_production_contract import check
    return check(SCHEMA["$defs"][definition], value)


def make_video(path: Path, duration_s: float, freq: int = 440) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=240x320:r=24:d={duration_s}",
         "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={duration_s}",
         "-t", str(duration_s), "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(path)],
        check=True, timeout=60)


def make_wav(path: Path, duration_s: float, freq: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency={freq}:duration={duration_s}:sample_rate=48000",
                    "-c:a", "pcm_s16le", str(path)], check=True, timeout=30)


class FakeStore:
    """In-memory stand-in for track A's production_tree_store (documented keys)."""

    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.clock = 1_798_416_000

    def add(self, node_id, stage, parent_id, payload, *, title="", rank=1, status="kept"):
        self.clock += 1
        self.nodes[node_id] = {
            "node_id": node_id, "stage": stage, "parent_id": parent_id, "derived_from": None,
            "origin": "director", "actor": "mcp", "title": title or node_id, "summary": "", "rank": rank,
            "recommended": False, "status": status, "status_version": 1, "created_at": self.clock,
            "payload": payload, "payload_digest": "0" * 64, "brief_fp": None, "takes_fp": None,
            "answers_request_id": None, "rationale": "", "tradeoffs": "", "limitations": "", "metrics": {},
        }
        return node_id

    def load_node(self, db, session, node_id):
        node = self.nodes.get(node_id)
        return None if node is None else json.loads(json.dumps(node))

    def load_path(self, db, session, node_id):
        path = []
        current = node_id
        while current is not None:
            node = self.load_node(db, session, current)
            if node is None:
                raise ProductionError("not_found", "Proposta non trovata.")
            path.insert(0, node)
            current = node["parent_id"]
        return path


def drain(studio, timeout=120.0):
    queue = rq.queue_if_any(studio)
    if queue is None:
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with queue.lock:
            idle = queue.worker is None and not queue.queued and queue.active is None
        if idle:
            return
        time.sleep(0.05)
    raise AssertionError("render queue did not drain")


class V3Fixture(unittest.TestCase):
    """Library + Studio with two synthetic takes and a stubbed proposal store."""

    take_seconds = (4, 3)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.studio = SessionStudio(self.root / "library")
        self.studio.mutate("create", {"session": SESSION, "title": "Prova v3"})
        self.takes = []
        for index, seconds in enumerate(self.take_seconds):
            path = self.root / f"take-{index}.mp4"
            make_video(path, seconds, 330 + 110 * index)
            with path.open("rb") as f:
                self.takes.append(self.studio.import_stream(SESSION, path.name, f, path.stat().st_size)["asset_id"])
        self.store = FakeStore()
        for name in ("load_node", "load_path"):
            patcher = mock.patch.object(tree_store, name, getattr(self.store, name))
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        drain(self.studio)
        self.studio.close()
        self.tmp.cleanup()

    def reopen(self):
        """Simulate a Studio restart on the same private library."""
        drain(self.studio)
        self.studio.close()
        self.studio = SessionStudio(self.root / "library")

    # ---- tree helpers
    def clip(self, take, start, end, **extra):
        return {"asset_id": self.takes[take], "start_ms": start, "end_ms": end, "reason": "test", **extra}

    def basic_tree(self):
        s = self.store
        s.add("st-a", "story", None, {"clips": [self.clip(0, 0, 1800), self.clip(1, 300, 2700)]}, rank=1, title="Storia A")
        s.add("cu-nat", "cut", "st-a", {"clips": [self.clip(0, 0, 1800), self.clip(1, 300, 2700)]}, title="Naturale")
        s.add("cu-ser", "cut", "st-a", {"clips": [self.clip(0, 200, 1500), self.clip(1, 600, 2400)]}, rank=2, title="Serrato")
        s.add("lk-min", "look", "cu-nat", {"direction": {"id": "min", "label": "Minimale"},
                                           "style_profile": "clean_tech", "commands": []}, title="Minimale")
        s.add("so-sob", "sound", "lk-min", {"settings": {"music": None, "intensity": "off"}, "commands": []},
              title="Sobrio")

    def compose(self, node_id):
        with self.studio.library() as lib:
            path = tree_store.load_path(lib.db, SESSION, node_id)
            return pr.compose(self.studio, lib, SESSION, path)

    def wait_ready(self, result):
        drain(self.studio)
        return result


def _normalize(tape):
    """Timeline content without the (random or deterministic) clip/event IDs."""
    view = tape.view
    clips = [{k: v for k, v in c.items() if k != "clip_id"} for c in multi_output_clips(tape)]
    return {"clips": clips, "captions": multi_output_captions(tape), "audio": list(view.audio_clips),
            "images": list(view.image_overlays), "videos": list(view.video_overlays),
            "graphics": list(view.graphic_overlays), "scenes": list(view.scene_templates),
            "style": view.style_profile, "caption_config": view.caption_config,
            "caption_style": view.caption_style, "multi_audio": view.multi_audio, "mix": view.audio_mix,
            "approved": view.approved}


class ComposeTests(V3Fixture):
    def _music(self):
        from pausio import composition_assets
        wav = self.root / "bed.wav"
        make_wav(wav, 3.0, 220)
        with self.studio.library() as lib, wav.open("rb") as f:
            return composition_assets.ingest(lib, SESSION, "bed.wav", f, wav.stat().st_size, "music")

    def test_composed_tape_equals_v2_video_materialization(self):
        from pausio import editorial_workflow_service as wf
        music = self._music()
        self.studio.mutate("variant", {"session": SESSION, "variant": "draft-a"})
        base = {"session": SESSION, "variant": "draft-a", "revision": 0}
        state = wf.save_brief(self.studio, {**base, "workflow_version": 0,
                                            "brief": {"audience": "Team", "thesis": "Test"}})
        story_clips = [self.clip(0, 0, 3000), self.clip(1, 200, 2800)]
        cut_clips = [self.clip(0, 0, 1200), self.clip(0, 1700, 3000, speed_pct=125), self.clip(1, 200, 2600)]
        audio_cmds = [{"type": "audio.add", "payload": {"clip": {
            "id": "a" * 32, "asset_sha256": music["sha256"], "filename": music["filename"], "start_ms": 0,
            "duration_ms": 2500, "gain_db": -12, "bus": "music", "fade_in_ms": 200, "fade_out_ms": 400}}}]
        look_cmds = [{"type": "scene.template.add", "payload": {"scene": {
            "id": "c" * 32, "template": "floating_insight", "start_ms": 900, "duration_ms": 1000,
            "accent": "mint", "content": {"title": "Punto chiave", "detail": "Spiegazione sintetica"}}}},
            {"type": "style.outro.set", "payload": {"template": "A", "text": "Il dato resta sul dispositivo."}}]
        state = wf.save_analysis(self.studio, {
            **base, "workflow_version": state["workflow_version"], "phase": "content", "summary": "Storia",
            "take_coverage": [{"asset_id": t, "status": "included", "reason": "ok"} for t in self.takes],
            "alternatives": [{"alternative_id": "c1", "rank": 1, "title": "C1", "rationale": "r",
                              "tradeoffs": "t", "clips": story_clips}]})
        state = wf.select_alternative(self.studio, {
            **base, "workflow_version": state["workflow_version"], "phase": "content",
            "analysis_id": state["phases"]["content"]["analysis"]["analysis_id"], "alternative_id": "c1",
            "reason": "ok"})
        state = wf.save_analysis(self.studio, {
            **base, "workflow_version": state["workflow_version"], "phase": "audio", "summary": "Ritmo",
            "alternatives": [{"alternative_id": "a1", "rank": 1, "title": "A1", "rationale": "r", "tradeoffs": "t",
                              "clips": cut_clips, "vad_profile": "natural", "pause_removed_ms": 500,
                              "joins_count": 2, "protected_words_ok": True, "uncertain_edges": [],
                              "commands": audio_cmds}]})
        state = wf.select_alternative(self.studio, {
            **base, "workflow_version": state["workflow_version"], "phase": "audio",
            "analysis_id": state["phases"]["audio"]["analysis"]["analysis_id"], "alternative_id": "a1",
            "reason": "ok"})
        state = wf.save_analysis(self.studio, {
            **base, "workflow_version": state["workflow_version"], "phase": "video", "summary": "Grafica",
            "alternatives": [{"alternative_id": "v1", "rank": 1, "title": "V1", "rationale": "r", "tradeoffs": "t",
                              "direction_label": "Minimale", "style_profile": "ibrida_avorio",
                              "commands": look_cmds}]})
        video = state["phases"]["video"]["analysis"]
        with self.studio.library() as lib:
            tape = self.studio._tape(lib, SESSION, "draft-a")
            computed = wf._compute_state(self.studio, lib, SESSION, "draft-a", tape, lib.list_media(SESSION))
            v2, _ = wf.build_candidate_tape(self.studio, lib, SESSION, "draft-a", tape, computed, "video",
                                            video["analysis_id"], "v1")
        saved_look = video["alternatives"][0]
        s = self.store
        s.add("st", "story", None, {"clips": story_clips})
        s.add("cu", "cut", "st", {"clips": cut_clips, "audio_commands": audio_cmds})
        s.add("lk", "look", "cu", {"direction": {"id": "min", "label": "Minimale"},
                                   "style_profile": saved_look["style_profile"], "commands": saved_look["commands"]})
        s.add("so", "sound", "lk", {"settings": {"music": "bed", "intensity": "minimal"},
                                    "commands": [{"type": "audio.clip.mix", "payload": {
                                        "clip_id": "a" * 32, "gain_db": -14, "muted": False}}]})
        look = self.compose("lk")
        self.assertEqual(_normalize(look.tape), _normalize(v2))
        self.assertTrue(v2.view.style_profile["outro"]["text"])
        self.assertEqual([c.get("speed_pct", 100) for c in look.tape.view.clips], [100, 125, 100])
        leaf = self.compose("so")
        self.assertEqual(leaf.tape.view.audio_clips[0]["gain_db"], -14)
        self.assertNotEqual(leaf.digest, look.digest)
        # Nothing was saved: the draft tape is untouched and no assembly was created.
        with self.studio.library() as lib:
            self.assertEqual(self.studio._tape(lib, SESSION, "draft-a").revision, 0)
            names = [r["variant"] for r in lib.db.execute("SELECT variant FROM assemblies")]
        self.assertEqual(names, ["draft-a"])

    def test_digest_is_stable_and_content_addressed(self):
        self.basic_tree()
        first, again = self.compose("so-sob"), self.compose("so-sob")
        self.assertEqual(first.digest, again.digest)
        self.assertEqual([c["clip_id"] for c in first.tape.view.clips], [c["clip_id"] for c in again.tape.view.clips])
        # Same content under other ids and another story with the same effective cut: same digest.
        s = self.store
        s.add("st-x", "story", None, {"clips": [self.clip(0, 0, 2000), self.clip(1, 300, 2700)]}, rank=3)
        s.add("cu-x", "cut", "st-x", {"clips": [self.clip(0, 0, 1800), self.clip(1, 300, 2700)]})
        s.add("lk-x", "look", "cu-x", {"style_profile": "clean_tech", "commands": []})
        s.add("so-x", "sound", "lk-x", {"settings": {}, "commands": []})
        self.assertEqual(self.compose("so-x").digest, first.digest)
        # An empty sound composes exactly like its look.
        self.assertEqual(self.compose("lk-min").digest, first.digest)
        s.add("lk-y", "look", "cu-nat", {"style_profile": "ibrida_avorio", "commands": []})
        self.assertNotEqual(self.compose("lk-y").digest, first.digest)
        self.assertNotEqual(self.compose("cu-ser").digest, self.compose("cu-nat").digest)
        # compose_tape (frozen) returns the same pair.
        with self.studio.library() as lib:
            tape, digest = pr.compose_tape(self.studio, lib, SESSION,
                                           tree_store.load_path(lib.db, SESSION, "so-sob"))
        self.assertEqual(digest, first.digest)
        self.assertFalse(tape.view.approved)

    def test_composition_uses_the_reducer_allowlist(self):
        self.basic_tree()
        s = self.store
        bad = {
            "approve": ("look", {"commands": [{"type": "timeline.approve", "payload": {}}]}),
            "undo": ("look", {"commands": [{"type": "history.undo", "payload": {}}]}),
            "audio-in-look": ("look", {"commands": [{"type": "audio.remove", "payload": {"clip_id": "a" * 32}}]}),
            "clip-in-sound": ("sound", {"commands": [{"type": "clip.remove", "payload": {"clip_id": "a" * 32}}]}),
            "unknown": ("look", {"commands": [{"type": "caption.nope", "payload": {}}]}),
            "shape": ("look", {"commands": [{"type": "caption.clear"}]}),
            "outro-without-profile": ("look", {"commands": [{"type": "style.outro.set",
                                                             "payload": {"template": "A", "text": "x"}}]}),
        }
        for name, (stage, payload) in bad.items():
            with self.subTest(name):
                parent = "cu-nat" if stage == "look" else "lk-min"
                s.add(f"bad-{name}", stage, parent, payload)
                with self.assertRaises(ProductionError) as ctx:
                    self.compose(f"bad-{name}")
                self.assertEqual(ctx.exception.code, "validation")
                self.assertTrue(ctx.exception.details)
        s.add("bad-clips", "cut", "st-a", {"clips": [self.clip(0, 0, 99999)]})
        with self.assertRaises(ProductionError) as ctx:
            self.compose("bad-clips")
        self.assertEqual(ctx.exception.code, "validation")
        with self.studio.library() as lib, self.assertRaises(ProductionError):
            path = tree_store.load_path(lib.db, SESSION, "so-sob")
            pr.compose(self.studio, lib, SESSION, [path[1], path[0]])


class RenderTests(V3Fixture):
    def test_preview_render_dedupe_states_and_restart(self):
        self.basic_tree()
        calls = []
        original = SessionStudio.render_artifact

        def counting(studio, *args, **kwargs):
            calls.append(args[3].name)
            return original(studio, *args, **kwargs)
        with mock.patch.object(SessionStudio, "render_artifact", counting):
            first = pr.render(self.studio, {"session": SESSION, "node_ids": ["lk-min"], "kind": "preview"})
            item = first["items"][0]
            self.assertEqual((item["node_id"], item["kind"]), ("lk-min", "preview"))
            self.assertIn(item["status"], ("queued", "running"))
            # Same digest requested again while queued/running joins the same item.
            again = pr.render(self.studio, {"session": SESSION, "node_ids": ["so-sob"], "kind": "preview"})
            self.assertEqual(again["items"][0]["item_id"], item["item_id"])
            self.assertEqual(again["items"][0]["node_id"], "so-sob")
            drain(self.studio)
            ready = pr.render(self.studio, {"session": SESSION, "node_ids": ["lk-min", "so-sob"], "kind": "preview"})
        self.assertEqual(len(calls), 1)
        self.assertEqual({i["status"] for i in ready["items"]}, {"ready"})
        for row in first["items"] + again["items"] + ready["items"]:
            self.assertEqual(schema_errors("RenderItem", row), [])
        self.assertEqual(ready["items"][0]["digest"], item["digest"])
        with self.studio.library() as lib:
            states = pr.preview_states(self.studio, lib, SESSION, ["lk-min", "so-sob", "cu-ser", "st-a"])
            target, mime, name = pr.media_target(self.studio, {"session": SESSION, "node_id": "so-sob",
                                                               "kind": "preview"})
            root = lib.root.resolve()
        self.assertEqual(states["lk-min"]["status"], "ready")
        self.assertEqual(states["so-sob"]["kind"], "preview")
        self.assertTrue(states["so-sob"]["url"].startswith("/api/v3/media?session=shoot&node_id=so-sob"))
        self.assertEqual(states["cu-ser"], {"status": "none"})
        for state in states.values():
            self.assertEqual(schema_errors("PreviewState", state), [])
        self.assertEqual((mime, name), ("video/mp4", None))
        self.assertTrue(target.resolve().is_relative_to(root))
        info = probe(target)
        self.assertEqual((info.width, info.height), (540, 960))
        self.assertTrue(info.has_audio)
        self.assertLessEqual(abs(info.duration_ms - self.compose("lk-min").duration_ms), 200)
        if os.name == "posix":
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        queue = pr.get_queue(self.studio, {"session": SESSION})
        self.assertEqual(schema_errors("Queue", queue), [])
        self.assertIsNone(queue["active"])
        self.assertEqual([r["item_id"] for r in queue["recent"]], [item["item_id"]])
        self.assertEqual(queue["recent"][0]["status"], "ready")
        # Restart: states come from the persisted records and published files.
        self.reopen()
        with self.studio.library() as lib:
            states = pr.preview_states(self.studio, lib, SESSION, ["lk-min", "so-sob"])
        self.assertEqual(states["so-sob"]["status"], "ready")
        self.assertEqual(states["lk-min"]["digest"], item["digest"])

    def test_excerpt_bounds_quantization_and_media(self):
        self.basic_tree()
        base = {"session": SESSION, "node_ids": ["cu-nat"], "kind": "excerpt"}
        for bad in ({"excerpt": {"start_ms": 0, "duration_ms": 499}},
                    {"excerpt": {"start_ms": 0, "duration_ms": 8001}},
                    {"excerpt": {"start_ms": -1, "duration_ms": 1000}},
                    {"excerpt": {"start_ms": 0, "duration_ms": 1000, "x": 1}},
                    {"excerpt": {"start_ms": 0.5, "duration_ms": 1000}},
                    {"kind": "preview", "excerpt": {"start_ms": 0, "duration_ms": 1000}},
                    {"kind": "export"},
                    {"node_ids": [f"n{i}" for i in range(9)]},
                    {"node_ids": ["cu-nat", "cu-nat"]},
                    {"node_ids": []},
                    {"extra": True}):
            with self.subTest(bad), self.assertRaises(ProductionError) as ctx:
                pr.render(self.studio, {**base, **bad})
            self.assertEqual(ctx.exception.code, "invalid_argument")
        with self.assertRaises(ProductionError) as ctx:
            pr.render(self.studio, {**base, "excerpt": {"start_ms": 60_000, "duration_ms": 1000}})
        self.assertEqual(ctx.exception.code, "validation")
        with self.assertRaises(ProductionError) as ctx:
            pr.render(self.studio, {**base, "node_ids": ["missing"]})
        self.assertEqual(ctx.exception.code, "not_found")
        # The shared range planner ignores clip speed: excerpts of sped-up paths fail closed.
        self.store.add("cu-fast", "cut", "st-a", {"clips": [self.clip(0, 0, 1800, speed_pct=150)]})
        with self.assertRaises(ProductionError) as ctx:
            pr.render(self.studio, {**base, "node_ids": ["cu-fast"]})
        self.assertEqual(ctx.exception.code, "validation")
        result = pr.render(self.studio, {**base, "excerpt": {"start_ms": 120, "duration_ms": 1530}})
        item = result["items"][0]
        drain(self.studio)
        with self.studio.library() as lib:
            row = lib.db.execute("SELECT start_ms,duration_ms,status FROM production_renders_v3 WHERE item_id=?",
                                 (item["item_id"],)).fetchone()
            states = pr.preview_states(self.studio, lib, SESSION, ["cu-nat"])
        self.assertEqual((row["start_ms"], row["duration_ms"], row["status"]), (100, 1500, "ready"))
        self.assertEqual(states["cu-nat"]["kind"], "excerpt")
        self.assertIn("item_id=" + item["item_id"], states["cu-nat"]["url"])
        target, _, _ = pr.media_target(self.studio, {"session": SESSION, "node_id": "cu-nat", "kind": "excerpt",
                                                     "item_id": item["item_id"]})
        info = probe(target)
        self.assertEqual((info.width, info.height), (540, 960))
        self.assertLessEqual(abs(info.duration_ms - 1500), 100)
        self.assertTrue(info.has_audio)
        # Same window again: deduplicated, no new render.
        again = pr.render(self.studio, {**base, "excerpt": {"start_ms": 150, "duration_ms": 1490}})
        self.assertEqual(again["items"][0]["status"], "ready")
        self.assertEqual(again["items"][0]["item_id"], item["item_id"])

    def test_cancel_render_service_codes(self):
        import threading
        self.basic_tree()
        gate = threading.Event()
        started = threading.Event()
        original = SessionStudio.render_artifact

        def slow(studio, *args, **kwargs):
            started.set()
            gate.wait(20)
            return original(studio, *args, **kwargs)
        with mock.patch.object(SessionStudio, "render_artifact", slow):
            running = pr.render(self.studio, {"session": SESSION, "node_ids": ["lk-min"], "kind": "preview"})["items"][0]
            started.wait(20)
            waiting = pr.render(self.studio, {"session": SESSION, "node_ids": ["cu-ser"], "kind": "preview"})["items"][0]
            self.assertEqual(waiting["position"], 1)
            with self.studio.library() as lib:
                states = pr.preview_states(self.studio, lib, SESSION, ["lk-min", "so-sob", "cu-ser"])
            self.assertEqual(states["lk-min"]["status"], "running")
            # preview_states never composes: a twin path never composed yet stays "none"...
            self.assertEqual(states["so-sob"], {"status": "none"})
            joined = pr.render(self.studio, {"session": SESSION, "node_ids": ["so-sob"], "kind": "preview"})
            self.assertEqual(joined["items"][0]["item_id"], running["item_id"])
            with self.studio.library() as lib:   # ...and shares the running render once composed
                states = pr.preview_states(self.studio, lib, SESSION, ["lk-min", "so-sob", "cu-ser"])
            self.assertEqual(states["so-sob"]["status"], "running")
            self.assertEqual(states["cu-ser"]["status"], "queued")
            self.assertEqual(schema_errors("Queue", pr.get_queue(self.studio, {"session": SESSION})), [])
            for state in states.values():
                self.assertEqual(schema_errors("PreviewState", state), [])
            queue = pr.cancel_render(self.studio, {"session": SESSION, "item_id": waiting["item_id"]})
            self.assertEqual(schema_errors("Queue", queue), [])
            self.assertEqual(queue["queued"], [])
            self.assertEqual(queue["recent"][0]["status"], "cancelled")
            pr.cancel_render(self.studio, {"session": SESSION, "item_id": running["item_id"]})
            gate.set()
            drain(self.studio)
        for bad, code in (({"item_id": "x"}, "invalid_argument"), ({"item_id": "0" * 32}, "not_found"),
                          ({"item_id": running["item_id"]}, "conflict"), ({"item_id": 5}, "invalid_argument")):
            with self.subTest(bad), self.assertRaises(ProductionError) as ctx:
                pr.cancel_render(self.studio, {"session": SESSION, **bad})
            self.assertEqual(ctx.exception.code, code)
        with self.studio.library() as lib:
            states = pr.preview_states(self.studio, lib, SESSION, ["lk-min", "cu-ser"])
            self.assertFalse(rq.published(pr.preview_file(lib, SESSION, running["digest"])))
        # Cancelled while FFmpeg ran: the result was discarded, never published.
        self.assertEqual(states["lk-min"]["status"], "cancelled")
        self.assertEqual(states["cu-ser"]["status"], "cancelled")

    def test_media_target_path_safety(self):
        self.basic_tree()
        args = {"session": SESSION, "node_id": "lk-min", "kind": "preview"}
        with self.assertRaises(ProductionError) as ctx:
            pr.media_target(self.studio, args)
        self.assertEqual(ctx.exception.code, "not_found")
        for bad in ({**args, "kind": "review"}, {**args, "path": "/etc/passwd"},
                    {"session": SESSION, "kind": "preview"},
                    {**args, "leaf_node_id": "so-sob"},
                    {**args, "kind": "excerpt", "item_id": "../../x"},
                    {**args, "item_id": "0" * 32}):
            with self.subTest(bad), self.assertRaises(ProductionError) as ctx:
                pr.media_target(self.studio, bad)
            self.assertEqual(ctx.exception.code, "invalid_argument")
        with self.assertRaises(ProductionError) as ctx:
            pr.media_target(self.studio, {**args, "session": "other"})
        self.assertEqual(ctx.exception.code, "not_found")
        with self.assertRaises(ProductionError) as ctx:
            pr.media_target(self.studio, {**args, "node_id": "nope"})
        self.assertEqual(ctx.exception.code, "not_found")
        pr.render(self.studio, {"session": SESSION, "node_ids": ["lk-min"], "kind": "preview"})
        drain(self.studio)
        target, _, _ = pr.media_target(self.studio, args)
        # A symlink in place of the published file (or its folder) is never served.
        secret = self.root / "secret.mp4"
        secret.write_bytes(b"x" * 32)
        moved = target.with_name("moved.mp4")
        target.rename(moved)
        target.symlink_to(secret)
        with self.assertRaises(ProductionError) as ctx:
            pr.media_target(self.studio, args)
        self.assertEqual(ctx.exception.code, "not_found")
        target.unlink()
        moved.rename(target)
        folder = target.parent
        real = folder.with_name("real-folder")
        folder.rename(real)
        folder.symlink_to(real, target_is_directory=True)
        with self.assertRaises(ProductionError) as ctx:
            pr.media_target(self.studio, args)
        self.assertEqual(ctx.exception.code, "not_found")
        folder.unlink()
        real.rename(folder)
        self.assertEqual(pr.media_target(self.studio, args)[0], target)

    def test_http_media_route_streams_a_preview_without_private_paths(self):
        import http.client
        import threading
        from pausio.studio import StudioWorkspace, create_server
        self.basic_tree()
        drain(self.studio)
        self.studio.close()
        workspace = StudioWorkspace()
        server = create_server(port=0, workspace=workspace, library_directory=self.root / "library")
        self.studio = server.library_studio
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_port
            host = f"127.0.0.1:{port}"

            def get(path, headers=None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request("GET", path, headers={"Host": host, **(headers or {})})
                resp = conn.getresponse()
                body = resp.read()
                conn.close()
                return resp.status, dict(resp.getheaders()), body

            def post(path, body):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request("POST", path, body=json.dumps(body).encode(), headers={
                    "Host": host, "Content-Type": "application/json", "X-Pausio-Client": "studio",
                    "Origin": "http://" + host})
                resp = conn.getresponse()
                raw = resp.read()
                conn.close()
                return resp.status, json.loads(raw)
            status, body = post("/api/v3/render", {"session": SESSION, "node_ids": ["lk-min"], "kind": "preview"})
            self.assertEqual(status, 200, body)
            drain(self.studio)
            status, queue = get("/api/v3/queue?session=shoot", {"X-Pausio-Client": "studio"})[0::2]
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(queue)["recent"][0]["status"], "ready")
            status, headers, raw = get("/api/v3/media?session=shoot&node_id=lk-min&kind=preview")
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "video/mp4")
            self.assertGreater(len(raw), 1000)
            # Byte ranges for the player (the legacy /api/library/media reads are gone).
            status, headers, part = get("/api/v3/media?session=shoot&node_id=lk-min&kind=preview",
                                        {"Range": "bytes=0-63"})
            self.assertEqual((status, len(part), part), (206, 64, raw[:64]))
            self.assertEqual(headers["Content-Range"], f"bytes 0-63/{len(raw)}")
            status, _, raw = get("/api/v3/media?session=shoot&node_id=cu-ser&kind=preview")
            self.assertEqual(status, 404)
            self.assertNotIn(str(self.root), raw.decode())
            status, _, raw = get("/api/v3/media?session=shoot&node_id=lk-min&kind=preview",
                                 {"Sec-Fetch-Site": "cross-site"})
            self.assertEqual(status, 403)
            status, body = post("/api/v3/render", {"session": SESSION, "node_ids": ["lk-min"], "kind": "nope"})
            self.assertEqual((status, body["code"]), (400, "invalid_argument"))
        finally:
            drain(self.studio)
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            workspace.close()
            self.studio.close()


class CompareReadinessTests(V3Fixture):
    def test_compare_two_cuts_and_reject_mixed_stages(self):
        self.basic_tree()
        result = pr.compare(self.studio, {"session": SESSION, "a": "cu-nat", "b": "cu-ser"})
        a, b = result["sides"]
        self.assertEqual((result["a"], result["b"]), ("cu-nat", "cu-ser"))
        self.assertEqual((a["clips"], b["clips"], a["joins"], b["joins"]), (2, 2, 1, 1))
        self.assertEqual(a["duration_ms"], 1800 + 2400)
        self.assertEqual(b["duration_ms"], 1300 + 1800)
        self.assertEqual(result["deltas"]["duration_ms"], b["duration_ms"] - a["duration_ms"])
        self.assertIsNone(a["loudness_lufs"])
        self.assertTrue(result["deltas"]["changed_ranges"])
        for row in result["deltas"]["changed_ranges"]:
            self.assertLess(row["output_start_ms"], row["output_end_ms"])
            self.assertLessEqual(row["output_end_ms"], b["duration_ms"])
        self.assertTrue(result["matched_instants"])
        for match in result["matched_instants"]:
            self.assertIn(match["asset_id"], self.takes)
        same = pr.compare(self.studio, {"session": SESSION, "a": "cu-nat", "b": "cu-nat"})
        self.assertEqual(same["deltas"]["changed_ranges"], [])
        with self.assertRaises(ProductionError) as ctx:
            pr.compare(self.studio, {"session": SESSION, "a": "cu-nat", "b": "lk-min"})
        self.assertEqual(ctx.exception.code, "invalid_argument")
        with self.assertRaises(ProductionError) as ctx:
            pr.compare(self.studio, {"session": SESSION, "a": "cu-nat", "b": "cu-ser", "record": "yes"})
        self.assertEqual(ctx.exception.code, "invalid_argument")
        recorded = pr.compare(self.studio, {"session": SESSION, "a": "cu-nat", "b": "cu-ser", "record": True})
        self.assertNotIn(str(self.root), json.dumps(recorded))
        with self.studio.library() as lib:
            self.assertEqual(lib.db.execute("SELECT COUNT(*) FROM production_comparisons_v3").fetchone()[0], 1)

    def test_readiness_uses_the_measured_preview(self):
        self.basic_tree()
        before = pr.get_readiness(self.studio, {"session": SESSION, "node_id": "lk-min"})
        self.assertEqual(before["render"]["status"], "absent")
        self.assertIsNone(before["measurements"]["integrated_lufs"])
        self.assertEqual(before["stage"], "look")
        pr.render(self.studio, {"session": SESSION, "node_ids": ["lk-min"], "kind": "preview"})
        drain(self.studio)
        after = pr.get_readiness(self.studio, {"session": SESSION, "node_id": "so-sob"})
        self.assertEqual((after["render"]["status"], after["render"]["kind"]), ("current", "preview"))
        self.assertIsInstance(after["measurements"]["integrated_lufs"], float)
        self.assertNotEqual(after["measurements"]["black_frames"].get("status"), "unknown")
        compared = pr.compare(self.studio, {"session": SESSION, "a": "so-sob", "b": "so-sob"})
        self.assertIsInstance(compared["sides"][0]["loudness_lufs"], float)
        with self.studio.library() as lib:
            counts = pr.readiness_counts(lib, SESSION, {after["composed_digest"]})
        self.assertEqual(counts[after["composed_digest"]]["errors"], after["summary"]["error"])

    def test_director_calls_are_rate_limited(self):
        from types import SimpleNamespace
        self.basic_tree()
        access = SimpleNamespace(session=SESSION, text=True)
        pr._RATE.clear()
        self.addCleanup(pr._RATE.clear)
        for _ in range(pr.DIRECTOR_PER_MINUTE["readiness"]):
            pr.get_readiness(self.studio, {"session": SESSION, "node_id": "cu-nat"}, access)
        with self.assertRaises(ProductionError) as ctx:
            pr.get_readiness(self.studio, {"session": SESSION, "node_id": "cu-nat"}, access)
        self.assertEqual(ctx.exception.code, "rate_limited")
        # The local author is never throttled by the Director budget.
        pr.get_readiness(self.studio, {"session": SESSION, "node_id": "cu-nat"})
        with self.assertRaises(ProductionError) as ctx:
            pr.get_readiness(self.studio, {"session": "other", "node_id": "cu-nat"}, access)
        self.assertEqual(ctx.exception.code, "forbidden")


if __name__ == "__main__":
    unittest.main()
