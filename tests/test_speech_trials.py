import unittest
from types import SimpleNamespace
from pausio.speech_trials import compare
from pausio.domain import Interval
from pausio.project_commands import ProjectFormatError


class TrialTests(unittest.TestCase):
    def test_padding_protection_and_conflict(self):
        clip = dict(start_ms=500,end_ms=5500,clip_id="a"*32,source={"sha256":"b"*64})
        view = SimpleNamespace(source_captions=[])
        def reject(*args):
            raise ProjectFormatError("FX conflict")
        tape = SimpleNamespace(view=view, append=reject)
        gaps = [Interval(1000,1700)]
        result = compare(tape,clip,gaps)
        self.assertEqual([x["removed_ms"] for x in result],[0,350,350])
        self.assertTrue(result[1]["blocked"])
        self.assertEqual(result[1]["parts"][0]["end_ms"],1700)
        view.source_captions=[dict(sha256="b"*64,cues=[dict(start_ms=1800,end_ms=1900)])]
        self.assertTrue(all(x["removed_ms"]==0 and x["protected_count"]==1
                            for x in compare(tape,clip,gaps)))

    def test_silence_is_not_a_bounded_gap(self):
        from pausio.speech_trials import detections, MODES, gaps_from_flags
        import importlib.util
        for engine, levels in MODES.items():
            if engine == "silero" and not importlib.util.find_spec("silero_vad_lite"):
                continue
            self.assertEqual(list(detections(bytes(32000),engine,levels)),[(v,[]) for v in levels])
        self.assertEqual(gaps_from_flags([False]*20+[True]+[False]*18+[True]+[False]*25,20),
                         [Interval(420,780)])
        with self.assertRaises(ValueError):
            list(detections(bytes(32000),"webrtc",[True]))
