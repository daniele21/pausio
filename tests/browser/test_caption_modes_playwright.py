"""W2-A caption mode picker: real Studio session, typed caption.mode.set, untimed fallback note, undo, 320/390 px."""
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


class CaptionModeUI(unittest.TestCase):
    def test_mode_picker_sets_inherits_undoes_and_fits_phone_widths(self):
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
            service.mutate("create", {"session": "shoot", "title": "Modes"})
            service.mutate("variant", scope)
            with source.open("rb") as f:
                asset = service.import_stream("shoot", source.name, f, source.stat().st_size)["asset_id"]
            duration = service.state(**scope)["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command", {**scope, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": asset, "start_ms": 0, "end_ms": duration}})
            words = [{"text": "Configura", "start_ms": 200, "end_ms": 600},
                     {"text": "Kubernetes", "start_ms": 700, "end_ms": 1200}]
            timed_id, plain_id = "c" * 32, "d" * 32
            service.mutate("command", {**scope, "revision": 1, "type": "caption.sources.set", "payload": {
                "style": "social", "sources": [{"sha256": asset, "cues": [
                    {"id": timed_id, "start_ms": 200, "end_ms": 1200, "text": "Configura Kubernetes",
                     "words": words, "emphasis": [1]},
                    {"id": plain_id, "start_ms": 3000, "end_ms": 5000, "text": "Testo senza tempi parola"}]}]}})

            def modes():
                return [c.get("mode") for c in service.state(**scope)["project"]["source_captions"][0]["cues"]]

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
                    rows = page.locator(".library-caption-row")
                    rows.first.wait_for(state="visible")
                    picker = rows.first.locator(".library-caption-mode")
                    # Collapsed by default, Italian labels, current = inherit.
                    self.assertIsNone(picker.get_attribute("open"))
                    self.assertEqual(picker.locator("summary").inner_text(), "Evidenziazione: Come lo stile")
                    picker.locator("summary").click()
                    choices = picker.get_by_role("group", name="Modalità di questa frase")
                    self.assertEqual([choices.locator("label").nth(i).inner_text() for i in range(4)],
                                     ["Come lo stile", "Statico", "Parole chiave", "Parola per parola"])
                    self.assertTrue(choices.get_by_label("Come lo stile").is_checked())
                    choices.get_by_label("Parola per parola").check()
                    wait_until(page, "() => document.querySelector('.library-caption-row .library-caption-mode > summary')"
                                     "?.textContent === 'Evidenziazione: Parola per parola'")
                    self.assertEqual(modes(), ["word_focus", None])
                    # Untimed cue: the picker explains the fallback before and after choosing word focus.
                    second = page.locator(".library-caption-row").nth(1).locator(".library-caption-mode")
                    second.locator("summary").click()
                    self.assertIn("mostrerebbe solo le parole chiave", second.inner_text())
                    second.get_by_label("Parola per parola").check()
                    wait_until(page, "() => document.querySelectorAll('.library-caption-row')[1]"
                                     "?.querySelector('.library-caption-mode-warn') !== null")
                    self.assertEqual(modes(), ["word_focus", "word_focus"])
                    second = page.locator(".library-caption-row").nth(1).locator(".library-caption-mode")
                    second.locator("summary").click()
                    self.assertIn("mostra solo le parole chiave", second.inner_text())
                    # "No highlight at all" and back to the style.
                    second.get_by_label("Statico").check()
                    wait_until(page, "() => document.querySelectorAll('.library-caption-row')[1]"
                                     "?.querySelector('.library-caption-mode > summary')?.textContent === 'Evidenziazione: Statico'")
                    self.assertEqual(modes(), ["word_focus", "static"])
                    page.locator("#undo").click()
                    wait_until(page, "() => document.querySelectorAll('.library-caption-row')[1]"
                                     "?.querySelector('.library-caption-mode > summary')?.textContent === 'Evidenziazione: Parola per parola'")
                    self.assertEqual(modes(), ["word_focus", "word_focus"])
                    first = page.locator(".library-caption-row").first.locator(".library-caption-mode")
                    first.locator("summary").click()
                    first.get_by_label("Come lo stile").check()
                    wait_until(page, "() => document.querySelector('.library-caption-row .library-caption-mode > summary')"
                                     "?.textContent === 'Evidenziazione: Come lo stile'")
                    self.assertEqual(modes(), [None, "word_focus"])
                    for index in (0, 1):  # review open pickers at phone widths too
                        page.locator(".library-caption-row").nth(index).locator(".library-caption-mode > summary").click()
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        box = page.locator(".library-caption-row").nth(1).locator(".library-caption-mode").bounding_box()
                        self.assertLessEqual(box["x"] + box["width"], width + 1)
                        page.locator("#montage-captions").screenshot(path=str(ARTIFACTS / f"caption-modes-{width}.png"))
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
