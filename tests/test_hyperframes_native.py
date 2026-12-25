"""Required on reviewed exact-head Mac CI, never network provisioned by tests."""
import os
import sys
import unittest
from pausio import hyperframes_templates as t, hyperframes_render as renderer
from test_hyperframes import demo

@unittest.skipUnless(os.environ.get("PAUSIO_REQUIRE_HYPERFRAMES")=="1",
                     "native gate is explicitly enabled on the provisioned Mac")
class NativeHyperFrames(unittest.TestCase):
    @staticmethod
    def _diagnostic(stage, code, stream, value):
        # Only synthetic catalog placeholders and sanitized subprocess env in
        # the private exact-head Mac CI. Never installed as a Studio/MCP logger.
        print(f"Native synthetic HyperFrames {stage} ({code}) {stream}:", file=sys.stderr)
        print(value.decode("utf-8", errors="replace"), file=sys.stderr)

    def test_all_six_native_templates(self):
        self.assertTrue(renderer.availability()["available"],renderer.availability())
        for spec in t.catalog()["templates"]:
            with self.subTest(template=spec["id"]):
                with renderer.render_asset(demo(spec), _synthetic_diagnostic=self._diagnostic) as (path,result):
                    self.assertTrue(path.is_file())
                    self.assertEqual(result["renderer"],"hyperframes")
                    self.assertEqual(result["role"],spec["role"])
                    self.assertEqual(result["profile"],t.catalog()["profile"])
                    self.assertEqual(result["registry_revision"],t.catalog()["registry_revision"])
                    self.assertEqual(result["registry_components"],spec["registry_components"])
