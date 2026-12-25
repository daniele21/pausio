"""Caption key-term toggle: real Studio session, typed command, undo/redo, correction, layout."""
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


class CaptionEmphasisUI(unittest.TestCase):
    def test_toggle_key_term_undo_redo_and_correction(self):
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
            service.mutate("create", {"session": "shoot", "title": "Emphasis"})
            service.mutate("variant", scope)
            with source.open("rb") as f:
                asset = service.import_stream("shoot", source.name, f, source.stat().st_size)["asset_id"]
            duration = service.state(**scope)["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command", {**scope, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": asset, "start_ms": 0, "end_ms": duration}})
            words = [{"text": "Usa", "start_ms": 200, "end_ms": 500},
                     {"text": "Kubernetes", "start_ms": 600, "end_ms": 1200},
                     {"text": "davvero", "start_ms": 1300, "end_ms": 1800}]
            cue_id = "c" * 32
            service.mutate("command", {**scope, "revision": 1, "type": "caption.sources.set", "payload": {
                "style": "kinetic", "sources": [{"sha256": asset, "cues": [
                    {"id": cue_id, "start_ms": 200, "end_ms": 1800, "text": "Usa Kubernetes davvero", "words": words}]}]}})

            def stored():
                return service.state(**scope)["project"]["source_captions"][0]["cues"][0]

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
                    page.locator("#montage-captions > summary").click()
                    keys = page.get_by_role("group", name="Parole chiave")
                    keys.wait_for(state="visible")
                    self.assertIn("tempi parola verificati", keys.inner_text())
                    term = keys.get_by_role("button", name="Kubernetes")
                    self.assertEqual(term.get_attribute("aria-pressed"), "false")
                    term.click()
                    wait_until(page, "() => document.querySelector('.library-caption-key[aria-pressed=true]')?.textContent==='Kubernetes'")
                    self.assertEqual(stored()["emphasis"], [1])
                    self.assertEqual(stored()["words"], words)
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        page.locator("#montage-caption-list").screenshot(path=str(ARTIFACTS / f"caption-keys-{width}.png"))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    # Undo / redo are the shared typed history operations.
                    page.locator("#undo").click()
                    wait_until(page, "() => !document.querySelector('.library-caption-key[aria-pressed=true]') && !document.querySelector('#redo').disabled")
                    self.assertNotIn("emphasis", stored())
                    page.locator("#redo").click()
                    wait_until(page, "() => document.querySelector('.library-caption-key[aria-pressed=true]')?.textContent==='Kubernetes'")
                    # A spelling fix keeps the word's verified slot and its emphasis.
                    row = page.locator(".library-caption-row").first
                    row.get_by_label("Testo").fill("Usa Kubernets davvero")
                    row.get_by_role("button", name="Salva testo").click()
                    wait_until(page, "() => document.querySelector('.library-caption-key[aria-pressed=true]')?.textContent==='Kubernets'")
                    self.assertEqual(stored()["words"][1], {"text": "Kubernets", "start_ms": 600, "end_ms": 1200})
                    self.assertIn("tempi parola verificati", page.get_by_role("group", name="Parole chiave").inner_text())
                    # Inserting a word leaves no verified clock: the UI says so.
                    row = page.locator(".library-caption-row").first
                    row.get_by_label("Testo").fill("Usa bene Kubernets davvero")
                    row.get_by_role("button", name="Salva testo").click()
                    wait_until(page, "() => document.querySelector('.library-caption-keys')?.textContent.includes('senza tempi parola')")
                    self.assertEqual(stored()["emphasis"], [2])
                    self.assertNotIn("words", stored())
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
