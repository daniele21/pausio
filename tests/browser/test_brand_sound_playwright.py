"""Real local mirror, verified WAV, playback, shared assets and persistence."""

import hashlib
import os
import subprocess
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from pausio import sound_library
from pausio.studio import StudioWorkspace, create_server


class SoundStudioTest(unittest.TestCase):
    def test_audio_library(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        fixture = sound_library.lookup("U07-M")
        wav = root.joinpath(*sound_library.relative_path(fixture))
        wav.parent.mkdir(parents=True)
        with wave.open(str(wav), "wb") as stream:
            stream.setparams((2, 2, 48000, 0, "NONE", "NONE"))
            stream.writeframes(b"\x00\x02" * 5760)
        self.enterContext(patch.dict(fixture, sha256=hashlib.sha256(wav.read_bytes()).hexdigest()))
        self.enterContext(patch.dict(os.environ, {sound_library.DRIVE_ENV: str(root)}))
        workspace = StudioWorkspace()
        self.addCleanup(workspace.close)
        server = create_server(port=0, workspace=workspace, library_directory=root / "studio")
        self.addCleanup(server.server_close)
        studio = server.library_studio
        scope = {"session": "shoot", "variant": "demo"}
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True, executable_path=os.getenv("PAUSIO_CHROMIUM_EXECUTABLE")
            )
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/workflow/?view=sound")
            expect(page.locator(".sound-panel")).to_contain_text("/75 locali")
            studio.mutate("create", {"session": "shoot", "title": "Test"})
            studio.mutate("variant", scope)
            video = root / "take.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=s=240x320:d=4",
                    "-c:v",
                    "libx264",
                    str(video),
                ],
                check=True,
                timeout=20,
            )
            with video.open("rb") as stream:
                asset = studio.import_stream("shoot", video.name, stream, video.stat().st_size)[
                    "asset_id"
                ]
            studio.mutate(
                "command",
                {
                    **scope,
                    "type": "clip.add",
                    "revision": 0,
                    "payload": {"asset_id": asset, "start_ms": 0, "end_ms": 4000},
                },
            )
            page.goto(
                f"http://127.0.0.1:{server.server_port}/workflow/?session=shoot&variant=demo&view=sound"
            )
            panel = page.locator(".sound-panel")
            panel.get_by_role("button", name="Sincronizza da Drive").click()
            expect(panel.get_by_text("Libreria · 1/75 locali")).to_be_visible(timeout=10000)
            categories = panel.get_by_role("group", name="Categorie audio")
            minimal = categories.get_by_role("button", name="UI Minimal")
            minimal.click()
            expect(minimal).to_have_attribute("aria-pressed", "true")
            panel.get_by_role("searchbox", name="Cerca suono").fill("U07-M")
            panel.get_by_role("button", name="Ascolta U07-M").click()
            expect(panel.locator("audio")).to_have_js_property("readyState", 4)
            panel.get_by_role("button", name="Usa U07-M per Counter Tick").click()
            expect(panel.get_by_text("Selezionato per Counter Tick.", exact=False)).to_be_visible()
            self.assertEqual(
                studio.state(**scope)["composition_assets"][0]["brand_sound_id"], "U07-M"
            )
            panel.get_by_role("tab", name="Regia e preferenze").click()
            panel.get_by_label("Profilo", exact=True).select_option("documentary")
            panel.get_by_role("button", name="Tempi e marker manuali").click()
            panel.get_by_role("button", name="Aggiungi marker").click()
            panel.get_by_label("Evento 1").select_option("U07")
            panel.get_by_label("Tempo (ms)", exact=True).fill("2100")
            panel.get_by_label("Fine hook (ms)").fill("1000")
            panel.get_by_role("button", name="Mix intelligente").click()
            panel.get_by_label("Modalità mixer").select_option("on")
            panel.get_by_label("Musica sotto la voce (dB)").fill("12")
            panel.get_by_role("tab", name="Controllo qualità").click()
            panel.get_by_role("button", name="Soglie di controllo audio").click()
            panel.get_by_label("Tolleranza sincronizzazione (ms)").fill("85")
            panel.get_by_label("Picco senza mastering (dBTP)").fill("-1.5")
            verify = panel.get_by_role("button", name="Verifica audio", exact=True)
            expect(verify).to_be_disabled()
            panel.get_by_role("button", name="Salva preferenze audio").click()
            expect(panel.get_by_text("Preferenze salvate.")).to_be_visible()
            page.reload()
            panel.get_by_role("tab", name="Regia e preferenze").click()
            expect(panel.get_by_label("Profilo", exact=True)).to_have_value("documentary")
            panel.get_by_role("tab", name="Controllo qualità").click()
            panel.get_by_role("button", name="Soglie di controllo audio").click()
            expect(panel.get_by_label("Tolleranza sincronizzazione (ms)")).to_have_value("85")
            expect(panel.get_by_label("Picco senza mastering (dBTP)")).to_have_value("-1.5")
            panel.get_by_role("tab", name="Regia e preferenze").click()
            panel.get_by_role("button", name="Calcola sulla bozza").click()
            comparison = panel.locator("details").filter(has_text="Confronta le tre intensità")
            comparison.locator("summary").click()
            for level in ("minimal", "balanced", "expressive"):
                expect(comparison.get_by_text(level, exact=False).first).to_be_visible()
            comparison.locator("summary").click()
            expect(panel.locator(".sp-cue-row").get_by_text("2100 ms · U07-M")).to_be_visible()
            panel.get_by_role("button", name="Applica alla bozza", exact=False).click()
            expect(panel.get_by_text("Regia applicata", exact=False)).to_be_visible()
            with studio.library() as lib:
                tape = studio._tape(lib, "shoot", "demo")
                self.assertEqual(tape.view.audio_mix["smart_mix"]["music_duck_db"], 12)
                self.assertEqual(tape.view.audio_clips[0]["start_ms"], 2100)
            panel.get_by_role("tab", name="Controllo qualità").click()
            verify.click()
            qa = panel.get_by_role("region", name="Controllo qualità audio")
            expect(qa).to_contain_text("Solo timeline", timeout=10000)
            expect(qa.locator("li").first).to_be_visible()
            studio.start_job({**scope, "kind": "preview", "revision": tape.revision})
            studio.worker.join(30)
            self.assertEqual(studio.job["status"], "done", studio.job.get("error"))
            verify.click()
            expect(qa).to_contain_text("Anteprima misurata", timeout=15000)
            expect(qa).to_contain_text("Picco reale")
            expect(qa).to_contain_text("dBTP")
            qa.get_by_text("Confronta le ultime misure (1/3)").click()
            expect(qa.get_by_text(f"demo · rev. {tape.revision}")).to_be_visible()
            for width in (320, 390, 1280):
                page.set_viewport_size({"width": width, "height": 850})
                for tab_name in ("Libreria suoni", "Regia e preferenze", "Controllo qualità"):
                    panel.get_by_role("tab", name=tab_name).click()
                    self.assertTrue(panel.evaluate("p=>p.scrollWidth<=p.clientWidth"))
            panel.get_by_role("tab", name="Controllo qualità").click()
            qa.get_by_text("Confronta le ultime misure (1/3)").click()
            qa.get_by_text("Svuota confronto").click()
            expect(qa).not_to_contain_text("Confronta le ultime misure")
            panel.get_by_role("button", name="Soglie di controllo audio").click()
            panel.get_by_label("Tolleranza sincronizzazione (ms)").fill("60")
            expect(verify).to_be_disabled()
            expect(qa).not_to_contain_text("Anteprima misurata")
            # Exercise the actual review drawer against the saved Studio project.
            page.goto(f"http://127.0.0.1:{server.server_port}/workflow/?session=shoot&variant=demo")
            page.get_by_role("tablist", name="Sequenza fasi").get_by_role("tab").nth(3).click()
            page.get_by_role("button", name="Suoni (1)").click()
            clip = page.locator(".std-mt-clip").first
            expect(clip).to_be_visible()
            monitor = page.locator(".std-monitor")
            player = monitor.locator("video")
            monitor.get_by_role("button", name="Riproduci").click()
            expect(monitor.get_by_role("status")).to_have_text("Monitor in riproduzione", timeout=25000)
            page.wait_for_function("document.querySelector('.std-monitor video').currentTime > 0.1")
            monitor.get_by_role("button", name="Pausa").click()
            expect(player).to_have_js_property("paused", True)
            monitor.locator("summary").click()
            solo = monitor.get_by_role("button", name="Solo SFX")
            solo.click()
            expect(player).to_have_js_property("muted", True)
            solo.click()
            expect(player).to_have_js_property("muted", False)
            monitor.locator("summary").click()
            clip.locator(".std-mt-clip-label").dispatch_event("pointerdown", {"pointerId": 2, "button": 0})
            page.evaluate("window.dispatchEvent(new PointerEvent('pointerup',{pointerId:2}))")
            monitor.get_by_role("button", name="Solo clip").click()
            expect(monitor.get_by_role("status")).to_have_text("Fine ascolto", timeout=8000)
            with studio.library() as lib:
                self.assertEqual(studio._tape(lib, "shoot", "demo").as_dict(), tape.as_dict())
            updates = []
            page.on("request", lambda r: updates.append(r.post_data_json)
                    if r.url.endswith("/api/library/command") and r.method == "POST" else None)

            def drag(end):
                clip.dispatch_event("pointerdown", {"pointerId": 7, "button": 0, "clientX": 100})
                page.evaluate("""end => {
                    for (const [type, pointerId] of [['pointermove',7],['pointerup',8],[end,7]]) {
                        window.dispatchEvent(new PointerEvent(type,{pointerId,clientX:160,altKey:true}));
                    }
                }""", end)

            drag("pointercancel")
            expect(page.locator(".std-mt-clip.is-dragging")).to_have_count(0)
            with page.expect_response(lambda r: r.url.endswith("/api/library/command")) as response:
                drag("pointerup")
            self.assertTrue(response.value.ok)
            self.assertEqual([u["type"] for u in updates], ["audio.update"])
            with studio.library() as lib:
                moved = studio._tape(lib, "shoot", "demo")
                self.assertEqual(moved.revision, tape.revision + 1)
                self.assertGreater(moved.view.audio_clips[0]["start_ms"], 2100)
                self.assertEqual(moved.view.clips, tape.view.clips)
            studio.mutate("command", dict(scope, type="timeline.approve",
                                          revision=moved.revision, payload={}))
            page.reload()
            page.get_by_role("tablist", name="Sequenza fasi").get_by_role("tab").nth(3).click()
            page.get_by_role("button", name="Suoni (1)").click()
            expect(monitor.get_by_role("status")).to_contain_text("solo ascolto")
            expect(page.get_by_role("button", name="Aggiungi suono")).to_be_disabled()
            expect(monitor.get_by_role("button", name="Riproduci")).to_be_enabled()
            monitor.get_by_role("button", name="Loop").click()
            monitor.get_by_role("button", name="Solo clip").click()
            expect(monitor.get_by_role("status")).to_have_text("Ascolto clip isolata", timeout=25000)
            page.wait_for_timeout(450)
            expect(player).to_have_js_property("paused", False)
            page.keyboard.press("Escape")
            expect(monitor).not_to_be_attached()
            with studio.library() as lib:
                self.assertTrue(studio._tape(lib, "shoot", "demo").view.approved)
            browser.close()
