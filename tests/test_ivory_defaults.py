import unittest
from unittest.mock import Mock

from pausio.avorio import plan
from pausio.media import _ivory_layers_compatible
from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape
from pausio.studio_library import SessionStudio


class IvoryDefaults(unittest.TestCase):
    def test_title_intro_only(self):
        intro = dict(start_ms=0, duration_ms=4500, full_frame=True)
        cues = [{"start_ms": 4500}]
        self.assertTrue(_ivory_layers_compatible(cues, [(None, intro)]))
        for change in (dict(full_frame=False), dict(start_ms=1), dict(duration_ms=4501)):
            self.assertFalse(_ivory_layers_compatible(cues, [(None, {**intro, **change})]))

    def test_shorter_sentence_retains_heading(self):
        for phrase in ("Il secondo invece si prende", "Il secondo si prende"):
            beats = plan([{"start_ms": 0, "text": "rimborsi vincoli Rattle"},
                          {"start_ms": 5000, "text": phrase}])
            self.assertIn("B", [b[2] for b in beats])

    def test_persisted_default_and_opt_out(self):
        source = dict(sha256="a"*64, filename="a.mp4", duration_ms=6000, has_audio=True)
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", dict(
            source=source, start_ms=0, end_ms=6000, clip_id="b"*32))
        studio = object.__new__(SessionStudio)
        studio._check_sources = Mock()
        cue = dict(id="c"*32, text="Ciao", start_ms=100, end_ms=1600)
        for style in (None, "social"):
            studio._caption_payload = Mock(return_value=dict(
                style=style or "compact_vivo", sources=[dict(sha256=source["sha256"], cues=[cue])]))
            saved = studio.edit_tape(None, "demo", tape, "caption.sources.generate",
                                     {"style": style} if style else {})
            replay = ProjectTape(MULTI_SOURCE_MEDIA, saved.commands)
            if style:
                self.assertIsNone(replay.view.style_profile)
            else:
                self.assertEqual(replay.view.style_profile["profile_id"], "ibrida_avorio")
