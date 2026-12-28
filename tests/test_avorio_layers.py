import unittest
from pausio.avorio import visible_plan


def cues():
    # Keep authored Avorio story beats under test without relying on subtitle ink.
    return [{"text": title, "start_ms": start, "end_ms": start + 900}
            for title, start in [("Cambia", 1000), ("rimborso", 9000), ("Rattle vincoli", 17000)]]


class IvoryLayersTest(unittest.TestCase):
    def test_emphasis_never_creates_titles(self):
        cue = {"text": "AI locale", "start_ms": 0, "end_ms": 1500, "emphasis": [1]}
        self.assertEqual(visible_plan([cue]), [])
        self.assertEqual(visible_plan(cues()), visible_plan([dict(c, emphasis=[0]) for c in cues()]))

    def test_manual_layers_reserve_only_their_own_interval(self):
        for track in ("scenes", "graphics", "images", "videos"):
            item = {"start_ms": 10000, "end_ms": 12000} if track == "graphics" else {
                "start_ms": 10000, "duration_ms": 2000}
            beats = visible_plan(cues(), **{track: [item]})
            assert [beat[3] for beat in beats] == ["Cambia il lavoro", "Anthropic / Rattle"]


    def test_abutting_layers_and_cold_open_preserve_headings(self):
        assert visible_plan(cues(), videos=[{"start_ms": 0, "duration_ms": 1000}],
                            graphics=[{"start_ms": 2850, "end_ms": 9000}]) == visible_plan(cues())


    def test_no_heading_under_full_screen_scene_or_without_editorial_emphasis(self):
        assert not visible_plan(cues(), scenes=[{"start_ms": 0, "duration_ms": 20000}])
        assert not visible_plan([{"text": "Testo", "start_ms": 0, "end_ms": 800}])

    def test_stage_uses_filtered_plan_even_when_empty(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from PIL import Image
        from pausio.compact_vivo import stage

        for beats in ([], visible_plan(cues())):
            with TemporaryDirectory() as folder:
                stage(Path(folder), cues(), {"y_pct": 68}, 60, 61, ivory=True, beats=beats)
                with Image.open(Path(folder) / "c2-000000.png") as frame:
                    self.assertEqual(bool(frame.getbbox()), bool(beats))
