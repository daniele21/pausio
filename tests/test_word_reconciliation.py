import unittest

from pausio.domain import Interval
from pausio.word_alignment import speech_protection
from pausio.word_reconciliation import reconcile, STEP_MS, MAX_DETAILS


def aligned(a=100, b=1000, c=1900):
    return {"segments":[{"start_ms":a,"end_ms":c,"text":"Prima Dopo",
                         "words":[{"start_ms":a,"end_ms":b,"text":"Prima"},
                                  {"start_ms":b,"end_ms":c,"text":"Dopo"}]}]}


class WordReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.guard=speech_protection(2200,aligned())
        self.gap=Interval(640,1376)
        self.scores=[0.1 if 20<=i<43 else 0.9 for i in range(2200//STEP_MS)]

    def report(self,guard=None,scores=None,gap=None):
        return reconcile([gap or self.gap],self.scores if scores is None else scores,
                         guard or self.guard,start=0,end=2200,source_duration=2200)

    def test_strict_guard_unchanged_and_boundary_review_is_bounded(self):
        self.assertEqual(self.guard.safe_gaps([self.gap]),([],1))
        report=self.report()
        self.assertEqual(report["conflicts"],1)
        self.assertEqual(report["review_count"],1)
        candidate=report["details"][0]["candidate"]
        self.assertEqual(candidate,dict(start_ms=840,end_ms=1160,left_word_end_ms=1000,
                                        right_word_start_ms=1000,left_overlap_ms=160,right_overlap_ms=160))
        self.assertEqual(report["review_ms"],320)
        self.assertEqual(report["details"][0]["mean_score_pct"],10)
        self.assertNotIn("Prima",str(report))
        self.assertEqual(self.guard.safe_gaps([self.gap]),([],1))

    def test_no_relaxation_of_captions_or_partial_alignment(self):
        for cue in [dict(start_ms=100,end_ms=1900,text="Corretto"),
                    aligned()["segments"][0]]:
            guard=speech_protection(2200,aligned(),[cue])
            report=self.report(guard)
            self.assertEqual(report["review_count"],0)
            self.assertEqual(report["details"][0]["reason"],"caption_or_unaligned_guard")
        bad=aligned()
        bad["segments"][0]["words"].pop()
        report=self.report(speech_protection(2200,bad))
        self.assertEqual(report["review_count"],0)
        self.assertEqual(report["details"][0]["reason"],"no_verified_boundary")

    def test_no_low_score_core_or_interword_boundary(self):
        report=self.report(scores=[0.25]*len(self.scores))
        self.assertEqual(report["details"][0]["reason"],"no_low_score_core")
        scores=self.scores.copy()
        scores[31]=0.5
        self.assertEqual(self.report(scores=scores)["review_count"],0)
        report=self.report(gap=Interval(128,608),scores=[0.1]*len(self.scores))
        self.assertEqual(report["review_count"],0)
        self.assertEqual(report["details"][0]["reason"],"no_verified_boundary")

    def test_source_time_offset_and_bounded_details(self):
        g=speech_protection(3200,aligned(1100,2000,2900))
        result=reconcile([self.gap],self.scores,g,start=1000,end=3200,source_duration=3200)
        self.assertEqual(result["details"][0]["candidate"]["start_ms"],1840)
        report=reconcile([self.gap]*(MAX_DETAILS+3),self.scores,self.guard,
                         start=0,end=2200,source_duration=2200)
        self.assertEqual(report["conflicts"],MAX_DETAILS+3)
        self.assertEqual(len(report["details"]),MAX_DETAILS)
        self.assertEqual(report["details_omitted"],3)

    def test_missing_and_overlapping_alignment(self):
        self.assertFalse(self.report(speech_protection(2200))["available"])
        # Each segment is complete, but their clocks disagree.
        tr=aligned()
        tr["segments"] += [{"start_ms":900,"end_ms":1200,"text":"Eco",
                            "words":[{"start_ms":900,"end_ms":1200,"text":"Eco"}]}]
        report=self.report(speech_protection(2200,tr))
        self.assertEqual(report["details"][0]["reason"],"ambiguous_word_clocks")
        self.assertEqual(report["review_count"],0)
