"""Voice Polish (clean/broadcast, medium denoise) & Voiceover import/atomic mute in /library."""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

from pausio.studio import StudioWorkspace, create_server

ARTIFACTS = Path(os.environ.get("PAUSIO_UI_ARTIFACTS", "/tmp/pausio-ui-audit"))


def wait_until(page, predicate, timeout=30000):
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if page.evaluate(predicate):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"Timed out: {predicate}")


class AudioVoiceoverUI(unittest.TestCase):
    def test_voice_polish_and_voiceover_upload_with_mute_and_layout(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "speech.mp4"
            vo = root / "narration.wav"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=240x320:r=30:d=4",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                 "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-shortest", str(source)],
                check=True, timeout=30,
            )
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2",
                 str(vo)],
                check=True, timeout=30,
            )
            workspace = StudioWorkspace()
            server = create_server(port=0, workspace=workspace, library_directory=root / "library")
            service = server.library_studio
            scope = {"session": "shoot", "variant": "angle-a"}
            service.mutate("create", {"session": "shoot", "title": "Voiceover"})
            service.mutate("variant", scope)
            with source.open("rb") as f:
                asset = service.import_stream("shoot", source.name, f, source.stat().st_size)["asset_id"]
            duration = service.state(**scope)["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command", {
                **scope, "revision": 0, "type": "clip.add",
                "payload": {"asset_id": asset, "start_ms": 0, "end_ms": duration},
            })

            def project():
                return service.state(**scope)["project"]

            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as pw:
                    options = {"headless": True, "args": ["--no-sandbox"]}
                    if os.environ.get("PAUSIO_CHROMIUM_EXECUTABLE"):
                        options["executable_path"] = os.environ["PAUSIO_CHROMIUM_EXECUTABLE"]
                    browser = pw.chromium.launch(**options)
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/library?session=shoot&variant=angle-a")

                    # 1. Voice Polish & Medium denoise in Audio del montaggio
                    page.locator("#master-options > summary").click()
                    page.locator("#master-enabled").check()
                    page.locator("#master-denoise").select_option("medium")
                    page.locator("#master-voice-profile").select_option("clean")
                    page.locator("#master-save").click()
                    wait_until(page, "() => document.querySelector('#master-state').textContent.includes('Attivo')")
                    master = project()["audio_master"]
                    self.assertTrue(master["enabled"])
                    self.assertEqual(master["denoise"], "medium")
                    self.assertEqual(master["voice_profile"], "clean")

                    # Undo restores original voice_profile=off
                    rev_after_master = project()["revision"]
                    service.mutate("command", {**scope, "revision": rev_after_master, "type": "history.undo", "payload": {}})
                    self.assertEqual(project()["audio_master"]["voice_profile"], "off")
                    page.reload()
                    page.locator("#master-options > summary").click()
                    self.assertEqual(page.locator("#master-voice-profile").input_value(), "off")

                    # 2. Upload voiceover WAV and place with atomic mute of camera audio
                    page.locator("#composition-options > summary").click()
                    page.locator("#composition-role").select_option("voiceover")
                    page.locator("#composition-file").set_input_files(str(vo))
                    page.locator("#composition-upload button[type='submit']").click()
                    wait_until(page, "() => document.querySelector('#composition-controls').innerText.includes('Voiceover · narration.wav')")

                    vo_form = page.locator("#composition-controls form").filter(has_text="Voiceover · narration.wav")
                    vo_form.get_by_label("Silenzia audio originale della camera").check()
                    vo_form.get_by_role("button", name="Aggiungi alla timeline").click()
                    wait_until(page, "() => document.querySelector('#composition-controls').innerText.includes('Rimuovi dalla timeline')")

                    p = project()
                    self.assertEqual(len(p["audio_clips"]), 1)
                    self.assertEqual(p["audio_clips"][0]["bus"], "voiceover")
                    self.assertEqual(p["audio_clips"][0]["gain_db"], 0)
                    self.assertTrue(p["audio_mix"]["voice_muted"])

                    # Responsive overflow checks at 1440 / 390 / 320 px
                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({"width": width, "height": height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width + 1)
                        page.locator("#composition-options").screenshot(
                            path=str(ARTIFACTS / f"audio-voiceover-{width}.png")
                        )

                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown()
                server.server_close()
