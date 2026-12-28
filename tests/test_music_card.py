import unittest
from unittest.mock import patch

from pausio.brand_outro import MUSIC, append_card
from pausio.project_commands import ProjectFormatError, _audio_clip, _validate_multi_audio_clips


class MusicCard(unittest.TestCase):
    def test_constraints(self):
        clip = dict(id="a"*32, asset_sha256=next(iter(MUSIC)), filename="song.mp3",
                    start_ms=0, duration_ms=1000, gain_db=-20, bus="music", outro_music=True)
        self.assertTrue(_audio_clip(clip, 2000, multi=True)["outro_music"])
        for bad in (dict(bus="fx"), dict(outro_music=1), dict(asset_sha256="0"*64)):
            with self.assertRaises(ProjectFormatError):
                _audio_clip({**clip, **bad}, 2000, multi=True)
        with self.assertRaises(ProjectFormatError):
            _validate_multi_audio_clips([clip, dict(clip, id="b"*32)], 2000)

    @patch("pausio.brand_outro.asset", return_value=("card.mp4", 4600))
    def test_audio_only(self, _asset):
        for digest in MUSIC:
            for key, enabled, muted, expected in [
                ("A", True, False, "[1:a:0]"), ("A", False, False, "[0:a:0]"),
                ("B", True, False, "[0:a:0]"), ("A", True, True, "anullsrc")]:
                filters = []
                clip = dict(asset_sha256=digest, outro_music=enabled, muted=muted)
                append_card([], filters, dict(template=key), (360, 640), 2000,
                            "[v]", "[a]", effects=[("song.mp3", clip)])
                self.assertTrue(filters[-2].startswith(expected))
                self.assertIn("220800", filters[-2])
