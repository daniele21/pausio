"""v10 single-source Studio workspace → v11 project with a migrated v3 path.

The v10 workspace is built with the real ``StudioWorkspace`` (import, plan,
typed commands, PIP image and audio-effect imports) on synthetic FFmpeg media.
The conversion must copy (never move) the media with a verified SHA-256, keep
the v10 files byte-identical, list unsupported effects and be idempotent.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from PIL import Image

from pausio import cli
from pausio import legacy_migrate as lm
from pausio import production_migrate as pmig
from pausio import production_tree_store as store
from pausio.media import probe
from pausio.media_library import MediaLibrary
from pausio.studio import StudioWorkspace


def _make_video(path: Path, seconds: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s=160x284:r=24:d={seconds}",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", str(seconds),
                    "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-shortest", str(path)],
                   check=True, timeout=60)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LegacyMigrateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.media = tempfile.TemporaryDirectory()
        root = Path(cls.media.name)
        cls.video = root / "intervista v10.mp4"
        _make_video(cls.video, 6)
        cls.sound = root / "whoosh.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000",
                        "-t", "1", str(cls.sound)], check=True, timeout=30)
        cls.image = root / "logo.png"
        Image.new("RGB", (64, 64), (200, 40, 40)).save(cls.image)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.media.cleanup()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.library = self.root / "library"
        MediaLibrary(self.library).close()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def workspace(self, name: str, segments: list[tuple[int, int]], *, effects: bool = True) -> Path:
        directory = self.root / name
        ws = StudioWorkspace(data_dir=directory)
        try:
            candidate, label = ws.begin_import(self.video.name)
            shutil.copyfile(self.video, candidate)
            ws.finish_import(candidate, label, probe(candidate))
            ws.save_plan([{"start_ms": a, "end_ms": b} for a, b in segments])
            if effects:
                keep = ws.tape.view.segments
                self.cmd(ws, "caption.set", {"style": "social", "cues": [
                    {"id": uuid.uuid4().hex, "start_ms": 200, "end_ms": 1200, "text": "Ciao a tutti"},
                    {"id": uuid.uuid4().hex, "start_ms": 2100, "end_ms": 3000, "text": "Ecco il punto"}]})
                self.cmd(ws, "video.transform.add", {"effect": {
                    "id": uuid.uuid4().hex, "segment_id": keep[1]["id"], "start_ms": 2200, "end_ms": 3200,
                    "kind": "punch", "start_scale_pct": 110, "end_scale_pct": 110, "anchor_x_pct": 50,
                    "anchor_y_pct": 40}})
                self.cmd(ws, "video.transition.add", {"transition": {
                    "id": uuid.uuid4().hex, "left_segment_id": keep[0]["id"], "right_segment_id": keep[1]["id"],
                    "kind": "dip_black", "duration_ms": 300}})
                self.cmd(ws, "audio.mixer.configure", {"voice_gain_db": 1, "voice_muted": False,
                                                       "fx_gain_db": -4, "fx_muted": False})
                target, label = ws.begin_audio_import(self.sound.name, ws.tape.revision)
                shutil.copyfile(self.sound, target)
                ws.finish_audio_import(target, label, 1000, _digest(self.sound), ws.tape.revision, 1500)
                target, label = ws.begin_image_import(self.image.name, ws.tape.revision)
                shutil.copyfile(self.image, target)
                ws.finish_image_import(target, label, _digest(self.image), ws.tape.revision, 500)
        finally:
            ws.close()
        return directory

    @staticmethod
    def cmd(ws: StudioWorkspace, kind: str, payload: dict) -> None:
        ws.command({"revision": ws.tape.revision, "type": kind, "payload": payload})

    @staticmethod
    def files(directory: Path) -> dict:
        return {p.name: _digest(p) for p in sorted(directory.iterdir()) if p.is_file() and p.name != ".session.lock"}

    def run_legacy(self, directory: Path, **kwargs) -> dict:
        with MediaLibrary(self.library) as lib:
            return lm.migrate_legacy(lib, [directory], **kwargs)["workspaces"][0]

    def test_v10_workspace_becomes_v11_project_with_migrated_path(self) -> None:
        directory = self.workspace("v10", [(0, 1500), (2000, 4200), (4500, 5800)])
        before = self.files(directory)
        dry = self.run_legacy(directory, dry_run=True)
        self.assertEqual(dry["status"], "dry_run", dry)
        with MediaLibrary(self.library) as lib:
            self.assertEqual(lib.list_sessions(), [])
        report = self.run_legacy(directory)
        self.assertEqual(report["status"], "migrated", report)
        self.assertEqual(self.files(directory), before, "the v10 workspace must stay byte-identical")
        self.assertEqual(report["unsupported"], [])
        with MediaLibrary(self.library) as lib:
            session = report["session"]
            takes = lib.list_media(session)
            self.assertEqual(len(takes), 1)
            self.assertEqual(takes[0]["asset_id"], _digest(self.video))
            self.assertEqual(_digest(lib.original(session, takes[0]["asset_id"])), _digest(self.video))
            path = store.load_path(lib.db, session, report["leaf_node_id"])
            self.assertEqual([n["stage"] for n in path], ["story", "cut", "look", "sound"])
            self.assertTrue(all(n["origin"] == "migrated" and n["status"] == "kept" for n in path))
            self.assertEqual([(c["start_ms"], c["end_ms"]) for c in path[1]["payload"]["clips"]],
                             [(0, 1500), (2000, 4200), (4500, 5800)])
            look = [c["type"] for c in path[2]["payload"]["commands"]]
            self.assertEqual(look, ["caption.sources.set", "caption.configure", "video.transform.add",
                                    "video.transition.add", "image.overlay.add"])
            sound = [c["type"] for c in path[3]["payload"]["commands"]]
            self.assertEqual(sound, ["audio.mixer.configure", "audio.add"])
            composed = pmig._Session(lib, session, pmig._Report(session, True), None).compose(path)
            view = composed.tape.view
            self.assertEqual(len(view.video_fx), 1)
            self.assertEqual(view.video_fx[0]["segment_id"], view.clips[1]["clip_id"])
            self.assertEqual(view.audio_clips[0]["asset_sha256"], _digest(self.sound))
            self.assertEqual(view.image_overlays[0]["asset_sha256"], _digest(self.image))
            self.assertEqual(len(view.source_captions[0]["cues"]), 2)
        again = self.run_legacy(directory)
        self.assertEqual((again["status"], again["session"]), ("already_migrated", session))
        with MediaLibrary(self.library) as lib:
            self.assertEqual(len(lib.list_sessions()), 1)
        self.assertIn("convertito", lm.format_report({"workspaces": [report]}))

    def test_more_than_24_segments_is_reported_not_faked(self) -> None:
        segments = [(i * 200, i * 200 + 150) for i in range(28)]
        directory = self.workspace("lungo", segments, effects=False)
        report = self.run_legacy(directory)
        self.assertEqual(report["status"], "migrated", report)
        self.assertTrue(any("28 segmenti" in u for u in report["unsupported"]), report["unsupported"])
        self.assertEqual(report["created"], {"story": 1, "cut": 0, "look": 0, "sound": 0})
        self.assertIsNone(report["leaf_node_id"])

    def test_open_workspace_and_missing_folder_fail_cleanly(self) -> None:
        directory = self.workspace("aperto", [(0, 2000)], effects=False)
        ws = StudioWorkspace(data_dir=directory)
        try:
            report = self.run_legacy(directory)
        finally:
            ws.close()
        self.assertEqual(report["status"], "failed")
        self.assertIn("chiudilo", report["error"])
        missing = self.run_legacy(self.root / "non-esiste")
        self.assertEqual(missing["status"], "failed")
        self.assertFalse((self.root / "non-esiste").exists())
        with MediaLibrary(self.library) as lib:
            self.assertEqual(lib.list_sessions(), [])

    def test_cli_migrate_legacy(self) -> None:
        directory = self.workspace("cli", [(0, 1500), (2000, 4200)], effects=False)
        base = ["migrate-legacy", "--workspace", str(directory), "--library-dir", str(self.library)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(base + ["--dry-run"]), 0)
        self.assertIn("Sarà creato", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(base + ["--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["statuses"], {"migrated": 1})
        self.assertEqual(report["workspaces"][0]["created"], {"story": 1, "cut": 1, "look": 1, "sound": 1})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["migrate-legacy", "--workspace", str(self.root / "assente"),
                                       "--library-dir", str(self.library)]), 2)
        self.assertIn("non convertito", out.getvalue())

    def test_missing_effect_file_is_listed_as_unsupported(self) -> None:
        directory = self.workspace("senza-audio", [(0, 1500), (2000, 4200)])
        for path in directory.glob("fx-*"):
            path.unlink()
        report = self.run_legacy(directory)
        self.assertEqual(report["status"], "migrated", report)
        self.assertTrue(any("whoosh.wav" in u for u in report["unsupported"]), report["unsupported"])
        with MediaLibrary(self.library) as lib:
            path = store.load_path(lib.db, report["session"], report["leaf_node_id"])
        self.assertEqual([c["type"] for c in path[3]["payload"]["commands"]], ["audio.mixer.configure"])


if __name__ == "__main__":
    unittest.main()
