"""SP-02 caption grouping UI: real Studio session, typed split/merge, untimed split, proposal, undo, layout."""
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


class CaptionGroupingUI(unittest.TestCase):
    def test_split_merge_untimed_split_proposal_and_layout(self):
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
            service.mutate("create", {"session": "shoot", "title": "Grouping"})
            service.mutate("variant", scope)
            with source.open("rb") as f:
                asset = service.import_stream("shoot", source.name, f, source.stat().st_size)["asset_id"]
            duration = service.state(**scope)["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command", {**scope, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": asset, "start_ms": 0, "end_ms": duration}})
            words = [{"text": "Configura", "start_ms": 200, "end_ms": 600},
                     {"text": "Kubernetes,", "start_ms": 700, "end_ms": 1200},
                     {"text": "poi", "start_ms": 1600, "end_ms": 1800},
                     {"text": "l'API", "start_ms": 1900, "end_ms": 2400}]
            timed_id, plain_id = "c" * 32, "d" * 32
            service.mutate("command", {**scope, "revision": 1, "type": "caption.sources.set", "payload": {
                "style": "social", "sources": [{"sha256": asset, "cues": [
                    {"id": timed_id, "start_ms": 200, "end_ms": 2400, "text": "Configura Kubernetes, poi l'API",
                     "words": words, "emphasis": [3]},
                    {"id": plain_id, "start_ms": 3000, "end_ms": 5000, "text": "Testo senza tempi 🚀"}]}]}})

            def cues():
                return service.state(**scope)["project"]["source_captions"][0]["cues"]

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
                    group = rows.first.locator(".library-caption-group")
                    # Technical grouping controls are collapsed by default.
                    self.assertIsNone(group.get_attribute("open"))
                    self.assertFalse(group.get_by_role("group", name="Dividi qui").is_visible())
                    group.locator("summary").click()
                    self.assertIn("Tempi parola verificati", group.inner_text())
                    # "Dividi qui" before "poi": verified clocks on both sides, split at the next word.
                    group.get_by_role("group", name="Dividi qui").get_by_role("button", name="Dividi prima di poi").click()
                    wait_until(page, "() => document.querySelectorAll('.library-caption-row').length === 3")
                    head, tail, plain = cues()
                    self.assertEqual((head["text"], head["end_ms"], tail["text"], tail["start_ms"]),
                                     ("Configura Kubernetes,", 1600, "poi l'API", 1600))
                    self.assertEqual(head["words"] + tail["words"], words)
                    self.assertEqual(tail["emphasis"], [1])
                    # "Unisci al successivo" restores the verified cue.
                    first = page.locator(".library-caption-row").first.locator(".library-caption-group")
                    first.locator("summary").click()
                    self.assertIn("i tempi parola restano", first.inner_text())
                    first.get_by_role("button", name="Unisci al successivo").click()
                    wait_until(page, "() => document.querySelectorAll('.library-caption-row').length === 2")
                    self.assertEqual(cues()[0]["words"], words)
                    self.assertEqual(cues()[0]["emphasis"], [3])
                    # Untimed cue: the creator picks the instant; nothing is invented.
                    second = page.locator(".library-caption-row").nth(1).locator(".library-caption-group")
                    second.locator("summary").click()
                    self.assertIn("Senza tempi parola", second.inner_text())
                    second.get_by_label("Momento divisione (s)").fill("3.800")
                    second.get_by_role("button", name="Dividi prima di 🚀").click()
                    wait_until(page, "() => document.querySelectorAll('.library-caption-row').length === 3")
                    self.assertEqual([(c["text"], c["start_ms"], c["end_ms"], "words" in c) for c in cues()[1:]],
                                     [("Testo senza tempi", 3000, 3800, False), ("🚀", 3800, 5000, False)])
                    # Undo is the shared typed history.
                    page.locator("#undo").click()
                    wait_until(page, "() => document.querySelectorAll('.library-caption-row').length === 2")
                    self.assertEqual(cues()[1]["text"], "Testo senza tempi 🚀")
                    # Automatic proposal: read-only until "Applica proposta".
                    auto = page.locator("#montage-caption-grouping")
                    auto.locator("summary").click()
                    revision = service.state(**scope)["project"]["revision"]
                    auto.get_by_role("button", name="Proponi raggruppamento").click()
                    wait_until(page, "() => document.querySelector('#montage-caption-grouping-result')?.textContent.includes('proposte') || document.querySelector('#montage-caption-grouping-result')?.textContent.includes('Nessuna modifica')")
                    self.assertEqual(service.state(**scope)["project"]["revision"], revision)
                    for index in (0, 1):  # review the open controls at phone widths too
                        page.locator(".library-caption-row").nth(index).locator(".library-caption-group > summary").click()
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        page.locator("#montage-captions").screenshot(path=str(ARTIFACTS / f"caption-grouping-{width}.png"))
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
