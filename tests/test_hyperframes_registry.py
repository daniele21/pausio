"""Registry provenance, actual adapted fragments, and deterministic motion."""
import hashlib
import json
from pathlib import Path
import re
import unittest

from pausio import hyperframes_registry as registry
from pausio import hyperframes_templates as templates
from test_hyperframes import demo

ROOT = Path(__file__).resolve().parents[1] / "third_party" / "hyperframes"


class RegistryTests(unittest.TestCase):
    def html(self, name):
        spec = next(t for t in templates.catalog()["templates"] if t["id"] == name)
        return templates.composition_html(templates.compile_scene(demo(spec)))

    def test_upstream_blob_identity_and_selected_component_sources(self):
        manifest = json.loads((ROOT / "UPSTREAM.json").read_text())
        self.assertEqual(manifest["revision"], registry.REVISION)
        self.assertEqual(manifest["license"], "Apache-2.0")
        for path, meta in manifest["files"].items():
            data = (ROOT / path).read_bytes()
            digest = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
            self.assertEqual(digest, meta["git_blob"], path)
        for component in {c for values in registry.COMPONENTS.values() for c in values}:
            for file in (f"{component}.html", "registry-item.json"):
                self.assertIn(f"registry/components/{component}/{file}", manifest["files"])

    def test_catalog_and_composition_use_same_registry_map(self):
        catalog = templates.catalog()
        self.assertEqual(catalog["registry_revision"], registry.REVISION)
        for spec in catalog["templates"]:
            scene = templates.compile_scene(demo(spec))
            self.assertEqual(scene["registry_components"], spec["registry_components"])
            self.assertEqual(scene["registry_components"], list(registry.COMPONENTS[spec["id"]]))
            source = templates.composition_html(scene)
            for component in scene["registry_components"]:
                self.assertIn(f'data-registry-component="{component}"', source)
            self.assertEqual(re.findall(r'<script src="([^"]+)"', source), ["./gsap.min.js"])
            self.assertNotRegex(source, r"https?://|<audio\b|new Audio\(|fetch\(|setTimeout\(")

    def test_static_title_lockups_and_semantic_hierarchy(self):
        for name, cls in (("editorial-hook", "tc-lockup"), ("key-takeaway", "tl-lockup")):
            source = self.html(name)
            self.assertIn(f'class="{cls}"', source)
            self.assertIn("data-no-timeline", source)
            self.assertNotIn("tl.fromTo(", source)
        self.assertIn('class="tl-rule"', self.html("key-takeaway"))

    def test_word_and_character_reveal_are_real_fragments(self):
        source = self.html("worked-example")
        self.assertIn("<span>A </span><span>+ </span><span>B</span>", source)
        self.assertIn('tl.fromTo("#a5 span"', source)
        self.assertIn('filter:"blur(4px)"', source)
        self.assertIn('tl.addLabel("beat1",1.800)', source)
        source = self.html("evidence-metric")
        self.assertIn("<span>4</span><span>2</span>", source)
        self.assertIn('"--hf-number-scale":0.95', source)
        self.assertIn('"--hf-number-y":"0px"', source)
        self.assertIn("tl.seek(0)", source)

    def test_beat_timeline_groups_semantic_rows_and_respects_custom_time(self):
        spec = next(t for t in templates.catalog()["templates"] if t["id"] == "comparison")
        recipe = demo(spec)
        recipe["duration_ms"] = 4300
        recipe["beats"] = {"second_ms": 1900}
        source = templates.composition_html(templates.compile_scene(recipe))
        self.assertIn('tl.addLabel("beat1",1.900)', source)
        self.assertIn('tl.to(["#a6","#a7"]', source)
        self.assertIn('gsap.set(["#a6","#a7"]', source)
        self.assertIn("tl.seek(0)", source)
        self.assertIn('tl.addLabel("beat2",1.800)', self.html("process-flow"))

    def test_word_fragment_escapes_text_not_code(self):
        spec = next(t for t in templates.catalog()["templates"] if t["id"] == "worked-example")
        recipe = demo(spec)
        recipe["values"]["expression"] = "<img onerror=alert(1)>"
        source = templates.composition_html(templates.compile_scene(recipe))
        self.assertIn("&lt;img ", source)
        self.assertNotIn("<img", source)
        self.assertNotIn("alert", source.split('<script>')[-1])
