import unittest
from unittest.mock import patch

from pausio.brand_outro import append_card
from pausio.editorial_workflow import WorkflowValidationError, _validate_commands


class Endings(unittest.TestCase):
    def test_strict_directive(self):
        for key in ("A", "B", "off"):
            cmd = {"type": "style.outro.set", "payload": {"template": key}}
            self.assertEqual(_validate_commands([cmd], phase="video"), [cmd])
            for seq in ([cmd, cmd], [dict(cmd, payload={"template": key, "path": "/tmp"})]):
                with self.assertRaises(WorkflowValidationError):
                    _validate_commands(seq, phase="video")
            with self.assertRaises(WorkflowValidationError):
                _validate_commands([cmd], phase="audio")

    def test_concat_after_layers(self):
        args, graph = ["-i", "clip", "-i", "c2"], []
        with patch("pausio.brand_outro.asset", return_value=("card.mp4", 4600)):
            append_card(args, graph, {"template": "A"}, (360, 640), 2000, "[v]", "[a]")
        self.assertIn("[2:v:0]", graph[1])
        self.assertIn("end_sample=96000", graph[2])
        self.assertIn("end_sample=220800", graph[3])
        self.assertEqual(append_card([], [], {"template": "off"}, (360, 640),
                                     1000, "[v]", None), ("[v]", None))
