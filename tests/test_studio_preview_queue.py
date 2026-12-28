import tempfile
import unittest
from pathlib import Path

from pausio.media_library import LibraryError
from pausio.studio_library import SessionStudio


class PreviewQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.studio = SessionStudio(Path(self.tmp.name))

    def tearDown(self):
        self.studio.close()
        self.tmp.cleanup()

    def test_preview_queue_summary_includes_label_and_cancel_scopes_to_variant(self):
        with self.studio.lock:
            self.studio.preview_active = {
                "session": "s1",
                "variant": "v1",
                "revision": 3,
                "phase": "audio",
                "analysis_id": "a1",
                "alternative_id": "alt-1",
                "token": "tok-active",
                "label": "#1 · Naturale",
                "status": "running",
                "error": None,
            }
            self.studio.preview_queue.append({
                "session": "s1",
                "variant": "v1",
                "revision": 3,
                "phase": "audio",
                "analysis_id": "a1",
                "alternative_id": "alt-2",
                "token": "tok-q1",
                "label": "#2 · Equilibrato",
            })
            self.studio.preview_queue.append({
                "session": "s1",
                "variant": "v1",
                "revision": 3,
                "phase": "audio",
                "analysis_id": "a1",
                "alternative_id": "alt-3",
                "token": "tok-q2",
                "label": "#3 · Compatto",
            })
            self.studio.preview_queue.append({
                "session": "s1",
                "variant": "other",
                "revision": 1,
                "phase": "content",
                "analysis_id": "a9",
                "alternative_id": "alt-9",
                "token": "tok-other",
                "label": "#1 · Altro",
            })

        summary = self.studio._preview_queue_summary("s1", "v1")
        self.assertEqual(summary["active"]["label"], "#1 · Naturale")
        self.assertEqual([e["label"] for e in summary["queued"]], ["#2 · Equilibrato", "#3 · Compatto"])

        # Cancel single queued token
        res_one = self.studio.start_job({
            "kind": "workflow-preview-cancel",
            "session": "s1",
            "variant": "v1",
            "token": "tok-q1",
        })
        self.assertEqual(res_one["removed"], 1)
        summary_after_one = self.studio._preview_queue_summary("s1", "v1")
        self.assertEqual([e["token"] for e in summary_after_one["queued"]], ["tok-q2"])
        self.assertEqual(summary_after_one["active"]["token"], "tok-active")

        # Cancel remaining queued items for s1/v1 without touching s1/other
        res_all = self.studio.start_job({
            "kind": "workflow-preview-cancel",
            "session": "s1",
            "variant": "v1",
        })
        self.assertEqual(res_all["removed"], 1)
        self.assertEqual(self.studio._preview_queue_summary("s1", "v1")["queued"], [])
        self.assertEqual(len(self.studio._preview_queue_summary("s1", "other")["queued"]), 1)

    def test_cancel_rejects_unexpected_fields(self):
        with self.assertRaises(LibraryError):
            self.studio.start_job({
                "kind": "workflow-preview-cancel",
                "session": "s1",
                "variant": "v1",
                "extra": True,
            })

    def test_find_alternative_label_supports_grouped_by_source(self):
        state = {
            "phases": {
                "audio": {
                    "by_source": {
                        "src-1": {
                            "analysis_id": "ana-2",
                            "alternatives": [
                                {"alternative_id": "alt-b", "rank": 2, "title": "Ritmo teso"},
                            ],
                        }
                    }
                }
            }
        }
        self.assertEqual(
            self.studio._find_alternative_label(state, "audio", "ana-2", "alt-b"),
            "#2 · Ritmo teso",
        )


if __name__ == "__main__":
    unittest.main()
