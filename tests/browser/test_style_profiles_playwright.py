"""SP-03 "Stile": real Studio session, preview (dry run) before apply, typed command, undo, layout."""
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


class StyleProfileUI(unittest.TestCase):
    def test_choose_preview_apply_undo_and_layout(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "speech.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=240x320:r=30:d=4",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:v", "libx264", "-threads", "1",
                            "-c:a", "aac", "-shortest", str(source)], check=True, timeout=30)
            workspace = StudioWorkspace()
            server = create_server(port=0, workspace=workspace, library_directory=root / "library")
            service = server.library_studio
            scope = {"session": "shoot", "variant": "angle-a"}
            service.mutate("create", {"session": "shoot", "title": "Stile"})
            service.mutate("variant", scope)
            with source.open("rb") as f:
                asset = service.import_stream("shoot", source.name, f, source.stat().st_size)["asset_id"]
            duration = service.state(**scope)["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command", {**scope, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": asset, "start_ms": 0, "end_ms": duration}})
            service.mutate("command", {**scope, "revision": 1, "type": "caption.sources.set", "payload": {
                "style": "social", "sources": [{"sha256": asset, "cues": [
                    {"id": "c" * 32, "start_ms": 200, "end_ms": 1800, "text": "Usa Kubernetes davvero"}]}]}})

            def project():
                return service.state(**scope)["project"]

            legacy_config = project()["caption_config"]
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
                    page.locator("#style-options > summary").click()
                    status = page.locator("#style-status")
                    status.wait_for(state="visible")
                    self.assertIn("Nessuno stile applicato", status.inner_text())
                    choices = page.get_by_role("group", name="Profilo")
                    self.assertEqual(choices.get_by_role("radio").count(), 5)
                    self.assertTrue(choices.get_by_role("radio", name="Editorial Tech").is_visible())
                    self.assertTrue(page.locator("#style-profile-moltisanti_signature").is_checked())
                    # Apply is never available before a preview of the exact draft.
                    self.assertTrue(page.locator("#style-apply").is_disabled())
                    choices.get_by_role("radio", name="Social dinamico").check()
                    page.locator("#style-custom > summary").click()
                    page.get_by_label("Dimensione (px)").fill("80")
                    page.locator("#style-preview").click()
                    wait_until(page, "() => document.querySelector('#style-result .library-style-error')")
                    self.assertIn("60 e 72", page.locator("#style-result").inner_text())
                    self.assertTrue(page.locator("#style-apply").is_disabled())
                    page.get_by_label("Dimensione (px)").fill("68")
                    page.locator("#style-preview").click()
                    wait_until(page, "() => document.querySelector('#style-changes')")
                    changes = page.locator("#style-changes").inner_text()
                    self.assertIn("Dimensione sottotitoli", changes)
                    self.assertIn("64", changes); self.assertIn("68", changes)
                    self.assertIn("Colore parole chiave", changes)
                    self.assertEqual(project()["style_profile"], None)  # preview persisted nothing
                    self.assertFalse(page.locator("#style-apply").is_disabled())
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        page.locator("#style-options").screenshot(path=str(ARTIFACTS / f"style-profile-{width}.png"))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    # Editing the draft after the preview disables apply again.
                    page.get_by_label("Dimensione (px)").fill("66")
                    self.assertTrue(page.locator("#style-apply").is_disabled())
                    page.locator("#style-preview").click()
                    wait_until(page, "() => !document.querySelector('#style-apply').disabled")
                    page.locator("#style-apply").click()
                    wait_until(page, "() => document.querySelector('#style-status').textContent.includes('Social dinamico')")
                    stored = project()["style_profile"]
                    self.assertEqual((stored["profile_id"], stored["version"], stored["overrides"]),
                                     ("dynamic_social", 1, {"caption.font_size": 66}))
                    self.assertEqual(project()["caption_config"]["behavior"], "kinetic")
                    self.assertIn("1 personalizzazione", status.inner_text())
                    # Undo is the shared typed history operation.
                    page.locator("#undo").click()
                    wait_until(page, "() => document.querySelector('#style-status').textContent.includes('Nessuno stile')")
                    self.assertIsNone(project()["style_profile"])
                    self.assertEqual(project()["caption_config"], legacy_config)
                    page.locator("#redo").click()
                    wait_until(page, "() => document.querySelector('#style-status').textContent.includes('Social dinamico')")
                    page.locator("#style-profile-moltisanti_signature").check()
                    page.locator("#style-preview").click()
                    wait_until(page, "() => !document.querySelector('#style-apply').disabled")
                    page.locator("#style-apply").click()
                    wait_until(page, "() => document.querySelector('#style-status').textContent.includes('Moltisanti Signature')")
                    config = project()["caption_config"]
                    self.assertEqual((config["behavior"], config["emphasis_color"], config["font_family"]),
                                     ("compact_vivo", "#4BF6CB", "Inter"))
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
