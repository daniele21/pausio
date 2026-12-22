"""Private multi-take registry, cache and canonical Studio bridge regressions."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

from pausio.cli import main
from pausio.library_cli import open_take
from pausio.library_media import inspect_library_video
from pausio.media import MediaError
from pausio.media_library import LibraryError, MediaLibrary, DISK_RESERVE_BYTES

FFMPEG_READY = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def fixture(path: Path, *, frequency: int = 480, rotate: bool = False, audio: bool = True):
    args = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x480:r=24:d=1.5"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=f={frequency}:r=48000:d=1.5"]
    args += ["-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac"]
    args += ["-y", str(path)]
    subprocess.run(args, check=True, timeout=30, capture_output=True)
    if rotate:
        rotated = path.with_name("rotated-" + path.name)
        modern = subprocess.run(["ffmpeg", "-v", "error", "-display_rotation:v:0", "90", "-i", str(path),
                                 "-c", "copy", "-y", str(rotated)], timeout=30, capture_output=True)
        if modern.returncode:
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-c", "copy",
                            "-metadata:s:v:0", "rotate=90", "-y", str(rotated)],
                           check=True, timeout=30, capture_output=True)
        rotated.replace(path)


@unittest.skipUnless(FFMPEG_READY, "FFmpeg/FFprobe required")
class LibraryE2E(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "private-library"
        self.take = self.base / "take A.mp4"
        self.other = self.base / "take B.mp4"
        fixture(self.take)
        fixture(self.other, frequency=880)

    def tearDown(self):
        self.temp.cleanup()

    def test_multiple_sessions_edits_and_reopen(self):
        original_hash = hashlib.sha256(self.take.read_bytes()).hexdigest()
        with MediaLibrary(self.root) as lib:
            lib.create_session("rattle", "Rattle")
            lib.create_session("second")
            a = lib.import_video("rattle", self.take)
            b = lib.import_video("rattle", self.other)
            self.assertNotEqual(a["asset_id"], b["asset_id"])
            self.assertTrue(lib.import_video("rattle", self.take)["reused"])
            self.assertTrue(lib.import_video("second", self.take)["reused"])
            self.assertEqual(len(list(lib.originals.glob("*.mp4"))), 2)
            self.assertEqual(len(lib.list_media("rattle")), 2)
            self.assertEqual(len(lib.list_media("second")), 1)
            with self.assertRaises(LibraryError):
                lib.original("second", b["asset_id"])
            w = open_take(lib, "rattle", a["asset_id"], "angle-a")
            try:
                self.assertEqual(w.media_sha256, a["asset_id"])
                self.assertEqual(w.source.stat().st_ino, lib.original("rattle", a["asset_id"]).stat().st_ino)
                w.command({"type": "timeline.keep_all", "revision": w.tape.revision, "payload": {}})
                w.approve_plan()
                self.assertTrue(w.approved)
            finally:
                # The waveform job may still be reading the hardlink. The
                # managed workspace is not destroyed by close.
                w.close()
            w2 = open_take(lib, "rattle", a["asset_id"], "angle-b")
            try:
                self.assertFalse(w2.approved)
                self.assertNotEqual(w2.directory, w.directory)
                w2.clear_session()
            finally:
                w2.close()
            self.assertTrue(lib.original("rattle", a["asset_id"]).is_file())
        with MediaLibrary(self.root) as lib:
            self.assertEqual(len(lib.list_sessions()), 2)
            w = open_take(lib, "rattle", a["asset_id"], "angle-a")
            try:
                self.assertTrue(w.approved)
            finally:
                w.close()
            self.assertEqual(hashlib.sha256(self.take.read_bytes()).hexdigest(), original_hash)

    def test_eleven_take_batch_in_folder_with_spaces(self):
        sources = self.base / "Recording folder"
        sources.mkdir()
        paths = []
        for index in range(11):
            target = sources / f"take {index:02}.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.take), "-c", "copy",
                            "-metadata", f"comment=synthetic take {index}", str(target)],
                           check=True, timeout=30, capture_output=True)
            paths.append(target)
        digests = {hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
        self.assertEqual(len(digests), 11)
        prefix = ["library", "--data-dir", str(self.root)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(prefix + ["create", "rattle"]), 0)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(prefix + ["add", "rattle", *map(str, paths)]), 0)
        self.assertEqual(len(json.loads(out.getvalue())["results"]), 11)
        with MediaLibrary(self.root) as lib:
            self.assertEqual({take["asset_id"] for take in lib.list_media("rattle")}, digests)
            self.assertEqual(len(list(lib.originals.glob("*.mp4"))), 11)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(prefix + ["add", "rattle", *map(str, paths)]), 0)
        self.assertTrue(all(item["reused"] for item in json.loads(out.getvalue())["results"]))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(prefix + ["prepare", "rattle", "--profile", "360p"]), 0)
        self.assertEqual(len(json.loads(out.getvalue())["results"]), 11)
        self.assertEqual({hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}, digests)

    def test_real_proxy_cache_corruption_and_source_protection(self):
        with MediaLibrary(self.root) as lib:
            lib.create_session("rattle")
            sha = lib.import_video("rattle", self.take)["asset_id"]
            first = lib.prepare_proxy("rattle", sha, "360p")
            self.assertFalse(first["reused"])
            path = lib.derived_path("rattle", sha, "proxy", first["cache_key"])
            info = inspect_library_video(path)
            self.assertTrue(info["has_audio"])
            self.assertLessEqual(min(info["width"], info["height"]), 360)
            self.assertLessEqual(abs(info["duration_ms"] - 1500), 100)
            timestamp = path.stat().st_mtime_ns
            self.assertTrue(lib.prepare_proxy("rattle", sha, "360p")["reused"])
            self.assertEqual(path.stat().st_mtime_ns, timestamp)
            path.write_bytes(b"corrupt")
            self.assertFalse(lib.prepare_proxy("rattle", sha, "360p")["reused"])
            self.assertTrue(lib.derived_path("rattle", sha, "proxy", first["cache_key"]).is_file())
            report = lib.clear_proxies()
            self.assertEqual(report["proxy_count"], 1)
            self.assertFalse(report["cleared"])
            self.assertTrue(path.is_file())
            self.assertTrue(lib.clear_proxies(confirm=True)["cleared"])
            self.assertFalse(path.exists())
            self.assertTrue(lib.original("rattle", sha).is_file())
            with patch("pausio.media_library.generate_proxy", side_effect=MediaError("synthetic encode failure")):
                with self.assertRaises(MediaError):
                    lib.prepare_proxy("rattle", sha, "720p")
            self.assertFalse(list(lib.cache.glob(".stage-*")))
            original = lib.original("rattle", sha)
            original.write_bytes(b"tampered")
            with self.assertRaises(LibraryError):
                lib.prepare_proxy("rattle", sha, "360p")
            self.assertEqual(hashlib.sha256(self.take.read_bytes()).hexdigest(), sha)

    def test_rotated_silent_asset(self):
        path = self.base / "rotated.mp4"
        fixture(path, rotate=True, audio=False)
        with MediaLibrary(self.root) as lib:
            lib.create_session("rattle")
            sha = lib.import_video("rattle", path)["asset_id"]
            src = lib.list_media("rattle")[0]["metadata"]
            self.assertEqual(src["display_width"], 480)
            self.assertEqual(src["display_height"], 320)
            derived = lib.prepare_proxy("rattle", sha, "360p")["metadata"]
            self.assertFalse(derived["has_audio"])
            self.assertGreater(derived["width"], derived["height"])
            self.assertEqual(derived["rotation"], 0)

    def test_bounds_and_failed_import_preserve_existing(self):
        with MediaLibrary(self.root) as lib:
            lib.create_session("rattle")
            good = lib.import_video("rattle", self.take)
            with self.assertRaises(LibraryError):
                lib.create_session("../escape")
            fake = self.base / "playlist.mp4"
            fake.write_text("#EXTM3U\nhttps://example.invalid/video.mp4\n")
            with self.assertRaises(MediaError):
                lib.import_video("rattle", fake)
            alias = self.base / "symlink.mp4"
            alias.symlink_to(self.take)
            with self.assertRaises(LibraryError):
                lib.import_video("rattle", alias)
            with patch("pausio.media_library.shutil.disk_usage", return_value=shutil._ntuple_diskusage(0,0,DISK_RESERVE_BYTES)):
                with self.assertRaises(LibraryError):
                    lib.import_video("rattle", self.other)
            self.assertEqual(len(lib.list_media("rattle")), 1)
            # Independent writers must not bypass the SQLite reservation.
            with lib._write():
                # Readers can poll the registry while a proxy writer runs.
                with MediaLibrary(self.root) as reader:
                    self.assertEqual(len(reader.list_media("rattle")), 1)
                    with self.assertRaises(LibraryError):
                        reader.create_session("second")
            self.assertTrue(lib.original("rattle", good["asset_id"]).is_file())
            self.assertFalse(list(lib.originals.glob(".stage-*")))
        with MediaLibrary(self.root, max_asset_bytes=20) as lib:
            with self.assertRaises(LibraryError):
                lib.import_video("rattle", self.other)
            with self.assertRaises(LibraryError):
                lib.derived_path("rattle", good["asset_id"], "proxy", "../bad")

    def test_cli_partial_batch_and_prepare(self):
        def command(*args):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                status = main(["library", "--data-dir", str(self.root), *args])
            return status, json.loads(out.getvalue()) if out.getvalue() else None
        self.assertEqual(command("create", "rattle")[0], 0)
        status, report = command("add", "rattle", str(self.take), str(self.base / "missing.mp4"))
        self.assertEqual(status, 2)
        self.assertEqual(report["failed"], 1)
        self.assertEqual(command("prepare", "rattle", "--profile", "360p")[0], 0)
        self.assertTrue(command("prepare", "rattle", "--profile", "360p")[1]["results"][0]["reused"])

    def test_asr_cache_binding_and_attach_without_mlx(self):
        with MediaLibrary(self.root) as lib:
            lib.create_session("rattle")
            sha = lib.import_video("rattle", self.take)["asset_id"]
            duration = lib.list_media("rattle")[0]["metadata"]["duration_ms"]
            transcript = {"schema_version": 1, "source_duration_ms": duration,
                          "provider": "pausio-local", "backend": "mlx-whisper", "model": "/private/model",
                          "language": "it", "text": "test", "segments": [{"start_ms": 0, "end_ms": 1000, "text": "test"}],
                          "word_timestamps_available": False, "warnings": [], "source": "/private/video.mp4"}
            with (patch("pausio.media_library._check_local_runtime"),
                  patch("pausio.media_library._local_model_directory", return_value=self.base/"snapshot"),
                  patch("pausio.media_library.transcribe_video_local", return_value=transcript) as transcribe):
                first = lib.prepare_transcript("rattle", sha)
                second = lib.prepare_transcript("rattle", sha)
                self.assertEqual(transcribe.call_count, 1)
                self.assertTrue(second["reused"])
            read = lib.transcript("rattle", sha, first["cache_key"])
            self.assertNotIn("source", read)
            self.assertNotIn("/private/", json.dumps(read))
            w = open_take(lib, "rattle", sha, "with-asr", first["cache_key"])
            try:
                self.assertEqual(w.transcript["text"], "test")
            finally:
                w.close()


if __name__ == "__main__":
    unittest.main()
