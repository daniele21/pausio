import unittest

from pausio import editorial_workflow as wf
from pausio.avorio import plan
from pausio.media import _ivory_layers_compatible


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

    def test_timing_budget_is_scoped_and_bounded(self):
        def validate(kind, size):
            payload = {"sources": [{"cues": [{"text": "a" * size}]}]}
            return wf._validate_commands([dict(type=kind, payload=payload)], phase="video")
        self.assertTrue(validate("caption.sources.set", 12500))
        with self.assertRaises(wf.WorkflowValidationError):
            validate("caption.sources.set", 16384)
        with self.assertRaises(wf.WorkflowValidationError):
            validate("caption.configure", 8192)
