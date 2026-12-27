"""Saved video directions stay bound to the matching audio source."""
import copy
import unittest

from pausio.editorial_workflow_service import _previous_video_sources


class PreviousVideoSources(unittest.TestCase):
    def test_compare_without_replacing_active_selection(self):
        def source(origin):
            return dict(content_alternative_id=origin, title="Audio")

        state = dict(brief_fingerprint="brief", takes_fingerprint="takes",
                     locks={"audio": dict(video_sources=[source(str(n)) for n in range(4)])})
        parent = dict(phase="audio", selection_id="past", parent_selection_id="content",
                      video_sources=[source(k) for k in ("a", "b", "c", "0")])
        content = dict(phase="content", selection_id="content",
                       audio_sources=[dict(alternative_id="a", title="First")])
        rows = [dict(phase="video", parent_selection_id="past", analysis_id=k, version=9,
                     summary="Summary", content_alternative_id=k, takes_fingerprint="takes",
                     brief_fingerprint="brief", alternatives=[dict(commands=[{}])] * n)
                for k, n in zip(("a", "b", "c", "0"), (2, 2, 4, 1))]
        rows.append(dict(rows[0], version=1))
        raw = dict(analyses=rows, selections=[parent, content])
        before = copy.deepcopy((raw, state))
        saved = _previous_video_sources(raw, state)
        self.assertEqual(len(saved), 3)
        self.assertEqual(saved[0]["source"]["title"], "First")
        self.assertEqual(sum(len(x["analysis"]["alternatives"]) for x in saved), 8)
        self.assertEqual(saved[0]["analysis"]["version"], 9)
        self.assertNotIn("commands", saved[0]["analysis"]["alternatives"][0])
        self.assertEqual((raw, state), before)
        self.assertEqual(_previous_video_sources(raw, dict(state, takes_fingerprint="other")), [])
        self.assertEqual(_previous_video_sources(raw, dict(state, brief_fingerprint="other")), [])
