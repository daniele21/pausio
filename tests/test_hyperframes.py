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
                    self.assertIn("font-src 'self' data:;", t.composition_html(a))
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


class HyperFramesDiagnostics(unittest.TestCase):
    def test_adapter_preserves_bounded_validation_error(self):
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from pausio import hyperframes_render as renderer
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            (home / "assets").mkdir()
            for name in renderer.FILES:
                (home / "assets" / name).write_bytes(b"synthetic")
            manifest = {"version":"0.10.70", "files":{
                n: renderer._digest(home / "assets" / n) for n in renderer.FILES}}
            with patch.object(renderer, "_runtime", return_value=(home, home / "cli", home / "node", home / "browser", manifest)), \
                    patch.object(renderer, "_process", side_effect=LibraryError("Synthetic check failure")) as process:
                with self.assertRaisesRegex(LibraryError, "Synthetic check failure"):
                    with renderer.render_asset(demo(t.catalog()["templates"][0])):
                        pass
                args, folder, env, _ = process.call_args.args
                self.assertEqual(args[:3], [str(home / "node"), str(home / "cli"), "check"])
                self.assertEqual(folder.parent, Path("/tmp"))
                self.assertEqual(env["TMPDIR"], str(folder))
                self.assertEqual(env["PRODUCER_BROWSER_GPU_MODE"], "software")
                self.assertEqual(env["PRODUCER_RESTRICT_PAGE_NETWORK"], "1")
                self.assertEqual(env["HYPERFRAMES_CHROME_SANDBOX"], "1")

    def test_internal_synthetic_diagnostic_only(self):
        from pathlib import Path
        import sys
        import tempfile
        from pausio import hyperframes_render as renderer
        with tempfile.TemporaryDirectory() as temporary:
            args = [sys.executable, "-c", "import sys; print('synthetic', file=sys.stderr); sys.exit(7)"]
            seen = []
            for diagnostic in (None, lambda *args: seen.append(args)):
                with self.assertRaisesRegex(LibraryError, r"render.*exit 7") as caught:
                    renderer._process(args, Path(temporary), {}, lambda: False, diagnostic=diagnostic)
                self.assertNotIn("synthetic", str(caught.exception))
            self.assertEqual(seen[-1][:3], (args[2], 7, "stderr"))
            self.assertIn(b"synthetic", seen[-1][3])
