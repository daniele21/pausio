"""Offline regression for the pinned installer, no network/host writes."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from scripts import provision_hyperframes_runtime as provision
from pausio import hyperframes_render, hyperframes_templates
from pausio.media_library import LibraryError
from test_hyperframes import demo


class HyperFramesProvisionTests(unittest.TestCase):
    def setUp(self):
        self.package = json.loads((provision.LOCK_DIR / "package.json").read_text())
        self.lock = json.loads((provision.LOCK_DIR / "package-lock.json").read_text())

    def test_exact_pins_and_asset_contract(self):
        provision.validate_lock(self.package, self.lock)
        self.assertEqual(set(provision.ASSETS), set(hyperframes_render.FILES))
        for spec in hyperframes_templates.catalog()["templates"]:
            source = hyperframes_templates.composition_html(hyperframes_templates.compile_scene(demo(spec)))
            for name in provision.ASSETS:
                self.assertIn("./" + name, source)
            self.assertNotIn('id="scene-clip" class="clip"', source)

    def test_rejects_non_integrity_or_non_registry_dependency(self):
        key = "node_modules/hyperframes"
        for patch in ({"integrity": ""}, {"resolved": "https://example.com/runtime.tgz"},
                      {"version": "0.10.71"}, {"link": True}):
            with self.subTest(patch=patch):
                lock = deepcopy(self.lock)
                lock["packages"][key].update(patch)
                with self.assertRaises(ValueError):
                    provision.validate_lock(self.package, lock)

    def test_readable_hold_is_validated(self):
        spec = next(s for s in hyperframes_templates.catalog()["templates"] if s["id"] == "comparison")
        recipe = demo(spec)
        recipe["beats"] = {"second_ms": recipe["duration_ms"] - 700}
        with self.assertRaises(LibraryError):
            hyperframes_templates.validate(recipe)
