"""Browser contract for the shared Studio/MCP scene catalog."""
from pathlib import Path
import unittest

from pausio.scene_templates import catalog, validate_scene

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Playwright required")
class AvorioBrowser(unittest.TestCase):
    def test_submit_editable_presets(self):
        static = Path(__file__).resolve().parents[2] / "src/pausio/studio_static"
        html = (static / "library.html").read_text(encoding="utf-8")
        fragment = html[html.index('<details id="montage-scenes"'):html.index('<details id="montage-fx"')]
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=fragment))
                page.goto("http://127.0.0.1/")
                page.add_script_tag(path=str(static / "library_scene_ui.js"))
                page.evaluate("""formats => {
                  window.sent = [];
                  createLibrarySceneUI({
                    command: (kind, payload) => sent.push([kind, payload]),
                    element: tag => document.createElement(tag), scope: () => 1
                  }).draw({clips:[{}],scene_catalog:formats,scene_templates:[],duration_ms:15000},false);
                  document.querySelector('#montage-scenes').open=true;
                }""", catalog())
                options = page.locator("#montage-scene-type optgroup option")
                self.assertEqual(options.count(), 5)
                for name in options.evaluate_all("opts => opts.map(o => o.value)"):
                    page.select_option("#montage-scene-type", name)
                    page.fill('[data-scene-field="title"]', "Ordine locale")
                    page.click("#montage-scene-save")
                    kind, body = page.evaluate("sent.at(-1)")
                    self.assertEqual(kind, "scene.template.add")
                    scene = validate_scene(body["scene"], 15000)
                    self.assertEqual(scene["template"], name)
                    self.assertEqual(scene["content"]["title"], "Ordine locale")
            finally:
                browser.close()
