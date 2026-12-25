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

    def test_exact_words_allow_internal_gap_but_preserve_partial_and_manual(self):
        from pausio.word_alignment import speech_protection
        words=[dict(start_ms=500,end_ms=900,text="Prima"),
               dict(start_ms=2200,end_ms=2700,text="Dopo.")]
        row=dict(start_ms=500,end_ms=2700,text="Prima Dopo.",words=words)
        clip=dict(start_ms=400,end_ms=3000,clip_id="a"*32,
                  source={"sha256":"b"*64,"duration_ms":3500})
        transcript={"segments":[row]}
        tape=SimpleNamespace(view=SimpleNamespace(source_captions=[]),append=lambda *a: None)
        protection=speech_protection(3500,transcript)
        self.assertEqual(protection.summary["mode"],"word")
        # No loss even when the acoustic classifier calls part of a word quiet.
        gaps=[Interval(350,2000)]
        result=compare(tape,clip,gaps,protection)[2]
        self.assertGreater(result["removed_ms"],0)
        self.assertEqual(result["protected_count"],1)
        for word in words:
            self.assertTrue(any(p["start_ms"]<=word["start_ms"]<word["end_ms"]<=p["end_ms"]
                                for p in result["parts"]))
        for unaligned in [dict(row,words=words[:1]),dict(row,words=list(reversed(words))),
                          dict(row,words=[]),dict(row,text="Prima ultimo Dopo.")]:
            guard=speech_protection(3500,{"segments":[unaligned]})
            self.assertEqual(guard.summary["mode"],"segment")
            self.assertEqual(compare(tape,clip,gaps,guard)[2]["removed_ms"],0)
        guard=speech_protection(3500,transcript,[dict(start_ms=500,end_ms=2700,text="Corretto")])
        self.assertEqual(guard.summary["mode"],"mixed")
        self.assertEqual(compare(tape,clip,gaps,guard)[2]["removed_ms"],0)

    def test_benchmark_reports_raw_and_guarded_separately(self):
        from unittest.mock import patch
        from pausio.speech_trials import benchmark, MODES
        from pausio.word_alignment import speech_protection
        protection=speech_protection(5000,{"segments":[dict(start_ms=1000,end_ms=2200,text="Voce")]})
        def detection(pcm,engine,levels,**kwargs):
            for level in levels:
                yield level,[Interval(1000,2200)]
        with (patch("pausio.speech_trials.decode",return_value=b""),
              patch("pausio.speech_trials.silero_scores",return_value=[]),
              patch("pausio.speech_trials.detections",side_effect=detection)):
            rows=benchmark(None,5000,protection)
        self.assertEqual(len(rows),sum(map(len,MODES.values())))
        for row in rows:
            self.assertGreater(row["potential_ms"]["dynamic"],0)
            self.assertEqual(row["protected_potential_ms"]["dynamic"],0)
            self.assertEqual(row["protected_count"],1)
