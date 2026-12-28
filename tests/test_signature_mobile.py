import unittest

from pausio.signature_motion import compose, _editorial_rows


class SignatureMobileTest(unittest.TestCase):
    def test_mobile_copy(self):
        text = "Prima di scegliere un’AI, chiediti dove elabora i dati e chi decide il modello."
        rows, size, gap, topic = _editorial_rows(text, "AI sul telefono")
        self.assertEqual(" ".join(rows), text)
        self.assertEqual((size, topic), (120, 60))
        self.assertLessEqual(len(rows) * gap, 860)

    def test_long_words_stay_above_footer(self):
        text = " ".join(["W" * 22] * 4)
        rows, size, gap, _ = _editorial_rows(text, "W" * 28)
        self.assertEqual(" ".join(rows), text)
        self.assertLessEqual(len(rows)*gap, 860)
        self.assertLess(size, 120)

    def test_navy_contrast(self):
        self.assertTrue(compose({"template": "B", "text": "Locale ≠ Cloud"})[1])
