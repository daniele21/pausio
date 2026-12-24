"""Director exposes new AI asset consent and shows the effective live grant."""
from __future__ import annotations

import base64
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

from playwright.sync_api import sync_playwright
from pausio.local_mcp import StudioClient, call_tool, MCPToolError
from pausio.studio import StudioWorkspace, create_server


class DirectorImportConsentUI(unittest.TestCase):
    def test_import_choice_is_visible_and_requires_start_or_renewal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "synthetic.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=gray:s=160x288:r=30:d=2", "-c:v",
                            "libx264", "-threads", "1", str(source)], check=True, timeout=30)
            server = create_server(port=0, workspace=StudioWorkspace(), library_directory=root / "library")
            service = server.library_studio
            selection = {"session": "synthetic", "variant": "draft"}
            service.mutate("create", {"session": "synthetic", "title": "Synthetic"})
            service.mutate("variant", selection)
            with source.open("rb") as f:
                aid = service.import_stream("synthetic", source.name, f, source.stat().st_size)["asset_id"]
            service.mutate("command", {**selection, "revision": 0, "type": "clip.add",
                                       "payload": {"asset_id": aid, "start_ms": 0, "end_ms": 2000}})
            threading.Thread(target=server.serve_forever, daemon=True).start()
            client = StudioClient(server.server_port)

            def grant():
                return call_tool("pausio_list_sessions", {}, client)["sessions"][0]

            def imp(current):
                return call_tool("pausio_import_montage_asset", {
                    "scope": current["scope"], "variant": "draft", "revision": 1,
                    "role": "video", "origin": "created_for_user", "filename": "graphic.mp4",
                    "data_base64": base64.b64encode(source.read_bytes()).decode(),
                }, client)

            try:
                with sync_playwright() as pw:
                    options = {"headless": True, "args": ["--no-sandbox"]}
                    if os.environ.get("PAUSIO_CHROMIUM_EXECUTABLE"):
                        options["executable_path"] = os.environ["PAUSIO_CHROMIUM_EXECUTABLE"]
                    browser = pw.chromium.launch(**options)
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/library?session=synthetic&variant=draft")
                    page.wait_for_function("() => !document.querySelector('#director-grant').disabled && document.querySelector('#assistant-summary').textContent.includes('1 video')")
                    checkbox = page.locator("#asset-upload-consent")
                    self.assertTrue(checkbox.is_visible())
                    self.assertFalse(checkbox.is_checked())
                    self.assertFalse(page.locator("#director-consent").evaluate("el => el.open"))
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        button_box = page.locator("#director-grant").bounding_box()
                        self.assertLessEqual(button_box["y"] + button_box["height"], height)
                        self.assertTrue(checkbox.is_visible())
                        artifacts = Path(os.environ.get("PAUSIO_UI_ARTIFACTS", "/tmp/pausio-ui-audit"))
                        artifacts.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(artifacts / f"director-import-{width}.png"))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    button = page.locator("#director-grant")
                    button.click()
                    page.wait_for_function("() => document.querySelector('#assistant-status').textContent.includes('Import AI non autorizzato') && !document.querySelector('#director-grant').disabled")
                    original = grant()
                    self.assertFalse(original["asset_upload"])
                    with self.assertRaisesRegex(MCPToolError, "Consenti import di nuovi asset AI"):
                        imp(original)

                    # Checking the option has no power without the same-origin grant action.
                    checkbox.check()
                    self.assertIn("Premi Rinnova accesso", page.locator("#assistant-status").inner_text())
                    self.assertEqual(grant()["scope"], original["scope"])
                    self.assertFalse(grant()["asset_upload"])
                    button.click()
                    page.wait_for_function("() => document.querySelector('#assistant-status').textContent.includes('Import AI autorizzato') && !document.querySelector('#director-grant').disabled")
                    renewed = grant()
                    self.assertTrue(renewed["asset_upload"])
                    self.assertNotEqual(renewed["scope"], original["scope"])
                    self.assertEqual(renewed["director"], original["director"])
                    imported = imp(renewed)
                    self.assertFalse(imported["placed"])
                    montage = call_tool("pausio_get_montage", {"scope": renewed["scope"], "variant": "draft"}, client)
                    self.assertEqual(montage["revision"], 1)
                    self.assertEqual(len(montage["composition_assets"]), 1)
                    self.assertFalse(montage["video_overlays"])
                    page.reload()
                    page.wait_for_function("() => document.querySelector('#assistant-status').textContent.includes('Import AI autorizzato')")
                    self.assertTrue(checkbox.is_checked())
                    checkbox.uncheck()
                    self.assertIn("Premi Rinnova accesso", page.locator("#assistant-status").inner_text())
                    button.click()
                    page.wait_for_function("() => document.querySelector('#assistant-status').textContent.includes('Import AI non autorizzato') && !document.querySelector('#director-grant').disabled")
                    self.assertFalse(grant()["asset_upload"])
                    with self.assertRaises(MCPToolError):
                        imp(grant())
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
