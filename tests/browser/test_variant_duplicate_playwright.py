"""Studio «Duplica corrente» copies the open montage through the shared service."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

from playwright.sync_api import expect, sync_playwright
from pausio.studio import StudioWorkspace, create_server


class VariantDuplicateUI(unittest.TestCase):
    def test_duplicate_open_montage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "synthetic.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=gray:s=160x288:r=30:d=2",
                            "-c:v", "libx264", "-threads", "1", str(source)], check=True, timeout=30)
            server = create_server(port=0, workspace=StudioWorkspace(), library_directory=root / "library")
            service = server.library_studio
            selection = {"session": "synthetic", "variant": "draft"}
            service.mutate("create", {"session": "synthetic", "title": "Synthetic"})
            service.mutate("variant", selection)
            with source.open("rb") as f:
                aid = service.import_stream("synthetic", source.name, f, source.stat().st_size)["asset_id"]
            service.mutate("command", {**selection, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": aid, "start_ms": 0, "end_ms": 1500}})
            service.mutate("command", {**selection, "revision": 1, "type": "timeline.approve", "payload": {}})
            threading.Thread(target=server.serve_forever, daemon=True).start()
            shots = Path(os.environ.get("PAUSIO_SCREENSHOT_DIR", root))
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch()
                    page = browser.new_page(viewport={"width": 1280, "height": 900})
                    page.goto(f"http://127.0.0.1:{server.server_port}/library?session=synthetic&variant=draft")
                    page.locator("#director-consent summary").click()
                    button = page.locator("#duplicate-variant")
                    self.assertTrue(button.is_enabled())
                    # Invalid name: browser validation blocks the request.
                    page.fill("#variant-name", "Bad Name")
                    button.click()
                    self.assertEqual(service.state("synthetic")["variants"], ["draft"])
                    page.fill("#variant-name", "draft-clean")
                    button.click()
                    expect(page.locator("#variant-picker")).to_have_value("draft-clean")
                    self.assertIn("variant=draft-clean", page.url)
                    self.assertEqual(page.locator("#variant-picker").input_value(), "draft-clean")
                    page.screenshot(path=str(shots / "variant-duplicate-1280.png"))
                    for width in (320, 390):
                        page.set_viewport_size({"width": width, "height": 800})
                        page.locator("#director-consent").evaluate("el => el.open = true")
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        page.screenshot(path=str(shots / f"variant-duplicate-{width}.png"), full_page=True)
                    browser.close()
                state = service.state("synthetic", "draft-clean")
                self.assertEqual(state["variants"], ["draft", "draft-clean"])
                self.assertEqual(len(state["project"]["clips"]), 1)
                self.assertFalse(state["project"]["approved"])  # the copy is a new draft
                self.assertTrue(service.state("synthetic", "draft")["project"]["approved"])
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
