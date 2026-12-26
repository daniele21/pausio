"""Real AAC offset and C2 frame-clock checks. No creator media or model download."""
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from pausio.domain import Interval
from pausio.local_asr import transcribe_video_local
from pausio.media import ffmpeg_has_filter, render


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "offset.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=black:s=180x320:r=30:d=2", "-itsoffset", "0.5",
                        "-f", "lavfi", "-i", "sine=frequency=600:duration=1.5",
                        "-c:v", "libx264", "-threads", "1", "-c:a", "aac", str(self.source)],
                       check=True, timeout=30)

    def test_asr_preserves_leading_silence(self):
        def observe(wav, *args, **kwargs):
            with wave.open(str(wav)) as stream:
                self.assertEqual(stream.getframerate(), 16000)
                self.assertFalse(any(stream.readframes(6400)))
                stream.setpos(9600)
                self.assertTrue(any(stream.readframes(1600)))
            return {"language":"it", "text":"Test", "segments":[
                {"start":0.5, "end":1.5, "text":"Test"}]}
        with (patch("pausio.local_asr._check_local_runtime"),
              patch("pausio.local_asr._local_model_directory", return_value=self.root),
              patch("pausio.local_asr._mlx_transcribe", side_effect=observe)):
            transcribe_video_local(self.source)

    def test_full_and_range_have_same_first_caption_frame(self):
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")
        for window in (None, (400, 1000)):
            out = self.root / "result.mp4"
            render(self.source, out, (Interval(0,2000),), has_audio=True, overwrite=True,
                   size=(540,960), clip_sources=((self.source, True),), range_window=window,
                   caption_style="compact_vivo", captions=[{
                       "text":"Prova", "start_ms":0, "end_ms":1500,
                       "words":[{"text":"Prova","start_ms":800,"end_ms":1400}]}])
            frames = subprocess.check_output([
                "ffmpeg","-v","error","-i",str(out),"-vf","scale=90:160",
                "-pix_fmt","gray","-f","rawvideo","-"], timeout=30)
            n = 90 * 160
            first = next(i for i in range(len(frames)//n)
                         if max(frames[i*n:(i+1)*n]) > 50)
            self.assertEqual(first, 12 if window else 24)

    def test_ivory_inserts_share_the_output_clock(self):
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")
        from pausio import style_profiles as styles
        from pausio.avorio import plan
        self.assertEqual(plan([dict(text="Nessun esempio", start_ms=0)]), [])
        cues = [dict(text="rimborsi", start_ms=300, end_ms=1200),
                dict(text="Rattle e vincoli", start_ms=1200, end_ms=1920)]
        config = styles.caption_config(styles.resolve("ibrida_avorio", 1, {}))
        for window in (None, (400, 1000)):
            out = self.root / "ivory.mp4"
            render(self.source, out, (Interval(0,2000),), has_audio=True, overwrite=True,
                   size=(360,640), clip_sources=((self.source, True),), range_window=window,
                   caption_config=config, captions=cues, ivory_brand=True)
            frames = subprocess.check_output(["ffmpeg","-v","error","-i",str(out),
                "-vf","scale=90:160","-pix_fmt","gray","-f","rawvideo","-"], timeout=30)
            first = next(i for i, pixel in enumerate(frames[::90*160]) if pixel > 200)
            self.assertEqual(first, 0 if window else 9)
