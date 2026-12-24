"""W2-B "Piattaforma di destinazione": real Studio session, dry-run then typed delivery.target.set, zone overlay on the real preview, undo, 320/390 px."""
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


class PlatformSafeAreaUI(unittest.TestCase):
    def test_choose_preview_apply_overlay_undo_and_layout(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "speech.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=30:d=3",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-threads", "1",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(source)], check=True, timeout=30)
            workspace = StudioWorkspace()
            server = create_server(port=0, workspace=workspace, library_directory=root / "library")
            service = server.library_studio
            scope = {"session": "shoot", "variant": "angle-a"}
            service.mutate("create", {"session": "shoot", "title": "Piattaforme"})
            service.mutate("variant", scope)
            with source.open("rb") as f:
                asset = service.import_stream("shoot", source.name, f, source.stat().st_size)["asset_id"]
            duration = service.state(**scope)["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command", {**scope, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": asset, "start_ms": 0, "end_ms": duration}})
            service.mutate("command", {**scope, "revision": 1, "type": "caption.sources.set", "payload": {
                "style": "social", "sources": [{"sha256": asset, "cues": [
                    {"id": "c" * 32, "start_ms": 300, "end_ms": 2200, "text": "Una frase di prova"}]}]}})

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
                    # Collapsed by default, Italian, next to "Stile".
                    self.assertFalse(page.locator("#platform-options").evaluate("e => e.open"))
                    self.assertEqual(page.locator("#platform-options > summary").inner_text(), "Piattaforma di destinazione")
                    page.locator("#platform-options > summary").click()
                    self.assertIn("Nessuna piattaforma scelta", page.locator("#platform-status").inner_text())
                    select = page.get_by_label("Piattaforma")
                    self.assertEqual(select.locator("option").count(), 5)
                    self.assertEqual(select.input_value(), "social_9x16_v1")
                    self.assertEqual(page.locator("#platform-schematic .library-safe-zone").count(), 4)
                    self.assertIn("ipotesi", page.locator("#platform-info").inner_text())
                    # Choosing a profile runs the read-only dry run; nothing is persisted yet.
                    select.select_option("meta_reels_conservative")
                    wait_until(page, "() => document.querySelector('#platform-counts') && !document.querySelector('#platform-apply').disabled")
                    self.assertIn("0 → 1", page.locator("#platform-counts").inner_text())
                    self.assertIn("80 %", page.locator("#platform-caption").inner_text())
                    self.assertIn("in basso", page.locator("#platform-caption").inner_text())
                    self.assertIn("linee guida pubblicate", page.locator("#platform-info").inner_text())
                    self.assertIsNone(project()["delivery_target"])
                    self.assertEqual(page.locator("#platform-schematic .library-safe-zone").count(), 4)
                    # Overlay needs a rendered preview; until then a note explains the schematic.
                    page.get_by_label("Mostra zone a rischio sul video").check()
                    self.assertTrue(page.locator("#platform-overlay").is_hidden())
                    self.assertIn("Genera l’anteprima", page.locator("#platform-overlay-note").inner_text())
                    page.locator("#platform-apply").click()
                    wait_until(page, "() => /Piattaforma attiva: Meta Reels/.test(document.querySelector('#platform-status').textContent)")
                    target = project()["delivery_target"]
                    self.assertEqual((target["profile_id"], target["version"]), ("meta_reels_conservative", 1))
                    self.assertTrue(page.locator("#platform-apply").is_disabled())   # already active
                    # Real preview, then the zones are drawn over the displayed picture only.
                    page.locator("#preview").click()
                    wait_until(page, "() => !document.querySelector('#rendered-preview').hidden && document.querySelector('#assembly-player').readyState>=1", timeout=180000)
                    wait_until(page, "() => !document.querySelector('#platform-overlay').hidden")
                    self.assertEqual(page.locator("#platform-overlay .library-safe-zone").count(), 4)
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        page.wait_for_timeout(150)
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        geometry = page.evaluate("""() => {
                            const v=document.querySelector('#assembly-player').getBoundingClientRect();
                            const o=document.querySelector('#platform-overlay').getBoundingClientRect();
                            const top=document.querySelector('#platform-overlay [data-zone=safe_top]').getBoundingClientRect();
                            return {v:[v.left,v.top,v.right,v.bottom],o:[o.left,o.top,o.right,o.bottom,o.width,o.height],top:top.height};
                        }""")
                        v, o = geometry["v"], geometry["o"]
                        self.assertGreaterEqual(o[0], v[0] - 1); self.assertGreaterEqual(o[1], v[1] - 1)
                        self.assertLessEqual(o[2], v[2] + 1); self.assertLessEqual(o[3], v[3] + 1)
                        self.assertAlmostEqual(o[4] / o[5], 9 / 16, delta=0.02)
                        self.assertAlmostEqual(geometry["top"] / o[5], 269 / 1920, delta=0.01)
                        page.locator("#platform-options").screenshot(path=str(ARTIFACTS / f"platform-safe-areas-{width}.png"))
                        page.locator("#rendered-preview").screenshot(path=str(ARTIFACTS / f"platform-overlay-{width}.png"))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.get_by_label("Mostra zone a rischio sul video").uncheck()
                    self.assertTrue(page.locator("#platform-overlay").is_hidden())
                    # Readiness names the active profile.
                    page.locator("#readiness-options > summary").click()
                    wait_until(page, "() => /Area sicura usata dai controlli/.test(document.querySelector('#readiness-issues').textContent)")
                    self.assertIn("Meta Reels (prudente)", page.locator("#readiness-issues").inner_text())
                    # Undo is the shared typed history operation.
                    page.locator("#undo").click()
                    deadline = time.monotonic() + 10
                    while project()["delivery_target"] and time.monotonic() < deadline:
                        time.sleep(0.1)
                    self.assertIsNone(project()["delivery_target"])
                    wait_until(page, "() => /Nessuna piattaforma scelta/.test(document.querySelector('#platform-status').textContent)")
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
