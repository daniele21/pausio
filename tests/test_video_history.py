"""Read-only comparison must keep archived audio choices separate."""
import copy
import unittest

from pausio.editorial_workflow_service import _video_history


class TestVideoHistory(unittest.TestCase):
    def test_latest_per_origin_across_audio_selections(self):
        raw = {"selections": [], "analyses": []}
        for parent, counts in [("prior", [2, 2, 4]), ("now", [1, 1, 1, 1])]:
            sources = []
            raw["selections"].append(dict(phase="audio", selection_id=parent, video_sources=sources))
            for i, count in enumerate(counts):
                origin = parent + str(i)
                sources.append(dict(content_alternative_id=origin, title=origin))
                raw["analyses"].insert(0, dict(
                    analysis_id="video-" + origin, version=len(raw["analyses"]) + 1,
                    parent_selection_id=parent, content_alternative_id=origin,
                    takes_fingerprint="takes", phase="video",
                    alternatives=[dict(alternative_id=str(j), title=str(j)) for j in range(count)],
                ))
        raw["analyses"].append(dict(raw["analyses"][0], version=0, analysis_id="obsolete"))
        raw["analyses"].insert(0, dict(raw["analyses"][0], parent_selection_id="missing",
                                      analysis_id="orphan"))
        before = copy.deepcopy(raw)
        rows = _video_history(raw, "takes")
        self.assertEqual(len(rows), 12)
        self.assertEqual(sum(r["source"].startswith("prior") for r in rows), 8)
        self.assertTrue(all(r["analysis_id"].startswith("video-") for r in rows))
        self.assertEqual(_video_history(raw, "other"), [])
        self.assertEqual(raw, before)
