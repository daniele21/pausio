"""Full Director starts once, imports and edits directly, and revokes safely."""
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
    def test_one_click_includes_asset_import_and_reversible_edits(self):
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
                    self.assertFalse(page.locator("#asset-upload-consent").is_visible())
                    self.assertFalse(page.locator("#director-consent").evaluate("el => el.open"))
                    self.assertEqual(call_tool("pausio_list_sessions", {}, client)["sessions"], [])
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        button_box = page.locator("#director-grant").bounding_box()
                        self.assertLessEqual(button_box["y"] + button_box["height"], height)
                        artifacts = Path(os.environ.get("PAUSIO_UI_ARTIFACTS", "/tmp/pausio-ui-audit"))
                        artifacts.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(artifacts / f"director-full-{width}.png"))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.locator("#director-grant").click()
                    page.wait_for_function("() => document.querySelector('#assistant-status').textContent.includes('import incluso')")
                    original = grant()
                    self.assertTrue(original["full_director"])
                    self.assertTrue(original["asset_upload"])
                    self.assertTrue(original["until_revoked"])
                    self.assertIsNone(original["seconds"])
                    self.assertEqual(original["director"], {"frames": True, "audio": True})
                    self.assertTrue(page.locator("#director-grant").is_hidden())
                    imported = imp(original)
                    self.assertFalse(imported["placed"])
                    params = {"scope": original["scope"], "variant": "draft"}
                    montage = call_tool("pausio_get_montage", params, client)
                    self.assertEqual(montage["revision"], 1)
                    self.assertEqual(len(montage["composition_assets"]), 1)
                    self.assertFalse(montage["video_overlays"])
                    # A second asset added locally during this same full grant
                    # becomes visible without asking the creator to renew.
                    second = root / "second.mp4"
                    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                                    "color=blue:s=160x288:r=30:d=1", "-c:v",
                                    "libx264", "-threads", "1", str(second)], check=True, timeout=30)
                    with second.open("rb") as f:
                        service.import_stream("synthetic", second.name, f, second.stat().st_size, role="video")
                    self.assertEqual(grant()["composition_count"], 2)
                    self.assertEqual(grant()["scope"], original["scope"])
                    self.assertEqual(len(call_tool("pausio_get_montage", params, client)["composition_assets"]), 2)
                    asset = imported["asset"]
                    command = {"type": "video.overlay.add", "payload": {"video": {
                        "id": "a" * 32, "asset_sha256": asset["sha256"], "filename": asset["filename"],
                        "start_ms": 0, "duration_ms": 1000, "source_start_ms": 0,
                        "x_pct": 50, "y_pct": 50, "width_pct": 50, "full_frame": True}}}
                    outcome = call_tool("pausio_apply_montage_edits", {**params, "revision": 1, "commands": [command]}, client)
                    self.assertTrue(outcome["applied"])
                    self.assertEqual(call_tool("pausio_get_montage", params, client)["revision"], 2)
                    with self.assertRaises(MCPToolError):
                        call_tool("pausio_prepare_montage_preview", {**params, "revision": 2, "kind": "export"}, client)
                    page.reload()
                    page.wait_for_function("() => document.querySelector('#assistant-status').textContent.includes('import incluso')")
                    self.assertEqual(grant()["scope"], original["scope"])
                    page.locator("#access-revoke").click()
                    page.wait_for_function("() => document.querySelector('#assistant-next').hidden")
                    self.assertEqual(call_tool("pausio_list_sessions", {}, client)["sessions"], [])
                    with self.assertRaises(MCPToolError):
                        imp(original)
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
