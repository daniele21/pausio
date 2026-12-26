import unittest

from pausio.captions import default_caption_config
from pausio.compact_vivo import layout, strip


class CompactVivo(unittest.TestCase):
    def setUp(self):
        self.config = default_caption_config("compact_vivo")
        self.cue = {"start_ms": 0, "end_ms": 1600, "text": "Ha senso ancora\nprogrammare?",
                    "emphasis": [3], "words": [
                        {"text": w, "start_ms": i*350, "end_ms": i*350+300}
                        for i, w in enumerate(["Ha", "senso", "ancora", "programmare?"])]}

    def frame(self, t):
        return strip(layout(self.cue, self.config), t, 1600, self.config)

    def test_progressive_stable_rows(self):
        self.assertLess(self.frame(150).getbbox()[2], self.frame(550).getbbox()[2])
        for ms in range(0, 1050, 10):
            self.assertIsNone(self.frame(ms).crop((0, 110, 432, 220)).getbbox())
        self.assertEqual(self.frame(900).crop((0,0,432,110)), self.frame(1250).crop((0,0,432,110)))
        self.assertIn((75,246,203,255), [c for _,c in self.frame(1250).getcolors(100000)])
        self.assertIsNone(self.frame(1600).getbbox())

    def test_bad_clocks_use_complete_phrase(self):
        self.cue["words"][1]["start_ms"] = 0
        self.assertTrue(self.frame(150).crop((0,110,432,220)).getbbox())
