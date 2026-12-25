"""Objective measurements from actual audio, including true silence and cache integrity."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from pausio.audio_qc import measure_audio
from pausio.media import probe
from pausio.media_library import MediaLibrary, LibraryError


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class AudioQC(unittest.TestCase):
    def test_tone_then_quiet_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "tone.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=160x240:d=3",
                            "-f","lavfi","-i","sine=frequency=440:duration=1.5,apad=whole_dur=3",
                            "-c:v","libx264","-threads","1","-c:a","aac","-shortest",str(source)],check=True,timeout=30)
            duration = probe(source).duration_ms
            result = measure_audio(source, duration)
            self.assertTrue(-35 < result["integrated_lufs"] < -10)
            self.assertTrue(-28 < result["true_peak_dbtp"] < -10)
            self.assertFalse(result["peak_risk"])
            self.assertAlmostEqual(result["quiet_percent"],50,delta=4)
            self.assertAlmostEqual(result["quiet_intervals"][0]["start_ms"],1500,delta=100)
            with MediaLibrary(root/"library") as lib:
                lib.create_session("shoot")
                asset = lib.import_video("shoot",source)["asset_id"]
                first = lib.prepare_audio_qc("shoot",asset)
                self.assertTrue(lib.prepare_audio_qc("shoot",asset)["reused"])
                self.assertEqual(lib.audio_qc("shoot",asset,first["cache_key"]),result)
                lib.clear_proxies(confirm=True)
                path = lib.derived_path("shoot",asset,"audio-qc",first["cache_key"])
                path.write_bytes(b"x")
                with self.assertRaises(LibraryError):
                    lib.audio_qc("shoot",asset,first["cache_key"])
                self.assertFalse(lib.prepare_audio_qc("shoot",asset)["reused"])
                self.assertEqual(lib.audio_qc("shoot",asset,first["cache_key"]),result)

    def test_silent_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"silent.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=160x240:d=2",
                            "-f","lavfi","-i","anullsrc=r=44100:cl=mono","-t","2","-c:v","libx264",
                            "-threads","1","-c:a","aac",str(p)],check=True,timeout=30)
            result=measure_audio(p,probe(p).duration_ms)
            self.assertIsNone(result["integrated_lufs"])
            self.assertIsNone(result["true_peak_dbtp"])
            self.assertGreater(result["quiet_percent"],98)
