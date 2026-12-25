"""SP-04 "Ricette scena": real Studio session, dry-run preview before apply, existing commands, undo, layout."""
from __future__ import annotations
import os, subprocess, tempfile, threading, time, unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
from pausio.studio import StudioWorkspace, create_server

ARTIFACTS = Path(os.environ.get('PAUSIO_UI_ARTIFACTS', '/tmp/pausio-ui-audit'))


def wait_until(page, predicate, timeout=30000):
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if page.evaluate(predicate):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"Timed out: {predicate}")


class SceneRecipeUI(unittest.TestCase):
    def test_pick_preview_apply_undo_and_layout(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "speech.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=240x320:r=30:d=6",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:v", "libx264", "-threads", "1",
                            "-c:a", "aac", "-shortest", str(source)], check=True, timeout=30)
            workspace = StudioWorkspace()
            server = create_server(port=0, workspace=workspace, library_directory=root / "library")
            service = server.library_studio
            scope = {"session": "shoot", "variant": "angle-a"}
            service.mutate("create", {"session": "shoot", "title": "Ricette"})
            service.mutate("variant", scope)
            with source.open("rb") as f:
                asset = service.import_stream("shoot", source.name, f, source.stat().st_size)["asset_id"]
            duration = service.state(**scope)["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command", {**scope, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": asset, "start_ms": 0, "end_ms": duration}})
            service.mutate("command", {**scope, "revision": 1, "type": "style.profile.apply",
                                       "payload": {"profile_id": "clean_tech", "version": 1, "overrides": {}}})

            def project():
                return service.state(**scope)["project"]

            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            try:
                with sync_playwright() as pw:
                    options = {"headless": True, "args": ["--no-sandbox"]}
                    if os.environ.get("PAUSIO_CHROMIUM_EXECUTABLE"):
                        options["executable_path"] = os.environ["PAUSIO_CHROMIUM_EXECUTABLE"]
                    browser = pw.chromium.launch(**options)
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    errors = []; page.on("pageerror", lambda e: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/library?session=shoot&variant=angle-a")
                    page.locator("#mode-edit").click()
                    page.locator("#montage-scenes > summary").click()
                    # Advanced and collapsed by default inside the existing scene panel.
                    self.assertFalse(page.locator("#scene-recipes").evaluate("e => e.open"))
                    page.locator("#scene-recipes > summary").click()
                    layout = page.get_by_label("Layout")
                    self.assertEqual(layout.locator("option").count(), 4)
                    self.assertEqual(page.get_by_label("Momento").locator("option").count(), 6)
                    self.assertTrue(page.locator("#recipe-apply").is_disabled())
                    # An overflowing title is reported by the dry run and cannot be applied.
                    page.get_by_label("Titolo d'apertura *").fill("W" * 42)
                    page.locator("#scene-recipes").get_by_label("Inizio nel montaggio (s)").fill("0.5")
                    page.locator("#recipe-preview").click()
                    wait_until(page, "() => document.querySelector('#recipe-issues')")
                    self.assertIn("troppo lungo", page.locator("#recipe-issues").inner_text())
                    self.assertTrue(page.locator("#recipe-apply").is_disabled())
                    page.get_by_label("Titolo d'apertura *").fill("Il rischio è nei permessi")
                    self.assertTrue(page.locator("#recipe-apply").is_disabled())  # draft changed after preview
                    page.locator("#recipe-preview").click()
                    wait_until(page, "() => document.querySelector('#recipe-commands') && !document.querySelector('#recipe-apply').disabled")
                    self.assertIn("Scheda grafica", page.locator("#recipe-commands").inner_text())
                    self.assertIn("Volto: posizione non nota", page.locator("#recipe-result").inner_text())
                    self.assertEqual(project()["graphic_overlays"], [])  # preview persisted nothing
                    # Evidence beat: date + source slots, text card fallback without an image.
                    layout.select_option("speaker_corner_evidence")
                    for label in ("Fonte (testata, sito, documento) *", "Data (AAAA, AAAA-MM o AAAA-MM-GG) *"):
                        self.assertTrue(page.get_by_label(label).is_visible())
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        overflow = page.evaluate("""() => [...document.querySelectorAll('#scene-recipes *')].map(e=>({id:e.id,cls:String(e.className),right:Math.round(e.getBoundingClientRect().right)})).filter(e=>e.right>innerWidth+1).slice(0,10)""")
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1, overflow)
                        page.locator("#scene-recipes").screenshot(path=str(ARTIFACTS / f"scene-recipes-{width}.png"))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    layout.select_option("speaker_only")
                    page.get_by_label("Titolo d'apertura *").fill("Il rischio è nei permessi")
                    page.locator("#scene-recipes").get_by_label("Inizio nel montaggio (s)").fill("0.5")
                    page.locator("#recipe-preview").click()
                    wait_until(page, "() => !document.querySelector('#recipe-apply').disabled")
                    page.locator("#recipe-apply").click()
                    wait_until(page, "() => document.querySelector('#recipe-result').children.length===0")
                    graphics = project()["graphic_overlays"]
                    self.assertEqual(len(graphics), 1)
                    self.assertEqual(graphics[0]["text"], "Il rischio è nei permessi")
                    self.assertEqual(graphics[0]["color"], "#FFFFFF")
                    # Undo is the shared typed history operation.
                    page.locator("#undo").click()
                    deadline = time.monotonic() + 10
                    while project()["graphic_overlays"] and time.monotonic() < deadline:
                        time.sleep(0.1)
                    self.assertEqual(project()["graphic_overlays"], [])
                    page.get_by_label("Momento").select_option("concept_comparison")
                    for key, value in (("left_label", "PRIMA"), ("left_text", "Scrivere codice"),
                                       ("right_label", "OGGI"), ("right_text", "Verificare"),
                                       ("y_offset_pct", "35"), ("scale_pct", "85")):
                        page.locator("#recipe-slot-"+key).fill(value)
                    page.locator("#recipe-preview").click()
                    wait_until(page, "() => !document.querySelector('#recipe-apply').disabled")
                    page.locator("#recipe-apply").click()
                    wait_until(page, "() => document.querySelector('#recipe-result').children.length===0")
                    saved = project()["scene_templates"][0]
                    self.assertEqual(saved["content"]["y_offset_pct"], 35)
                    self.assertEqual(saved["content"]["scale_pct"], 85)
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
