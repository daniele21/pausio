"""Bounded typed recipes shared by UI, MCP and the native renderer."""
import unittest
from copy import deepcopy
from pausio import hyperframes_templates as t
from pausio.media_library import LibraryError

def demo(spec, theme="dark"):
    return {"recipe_version":1,"template":spec["id"],"theme":theme,
            "duration_ms":spec["min_duration_ms"],
            "values":{f["name"]:f["placeholder"] for f in spec["fields"]}}

class HyperFramesRecipes(unittest.TestCase):
    def test_six_recipes_both_themes(self):
        self.assertEqual(len(t.catalog()["templates"]),6)
        for spec in t.catalog()["templates"]:
            for theme in t.catalog()["themes"]:
                with self.subTest(template=spec["id"], theme=theme):
                    r=demo(spec,theme)
                    a=t.compile_scene(r); b=t.compile_scene(t.validate(r))
                    self.assertEqual(a,b)
                    self.assertEqual(len(a["recipe_sha256"]),64)
                    self.assertTrue(all(n["x"]+n["w"]<=a["width"] and n["y"]+n["h"]<=a["height"] for n in a["nodes"]))
                    self.assertIn("gsap.min.js",t.composition_html(a))
    def test_injection_and_invalid_recipes(self):
        r=demo(t.catalog()["templates"][0])
        r["values"]["line1"]="<script>alert(1)</script>"
        self.assertIn("&lt;script&gt;",t.composition_html(t.compile_scene(r)))
        for patch in ({"html":"<script>"},{"template":"../../x"},{"theme":"https://x"},
                      {"recipe_version":True},{"duration_ms":True},{"beats":{"x":1}},
                      {"values":{"line1":"x","line2":"a\nb"}}):
            with self.subTest(patch=patch),self.assertRaises(LibraryError):
                t.compile_scene({**r,**patch})
        r=demo(t.catalog()["templates"][4]); r["beats"]={"step2_ms":1700,"step3_ms":1300}
        with self.assertRaises(LibraryError): t.validate(r)
