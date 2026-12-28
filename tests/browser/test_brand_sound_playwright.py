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
from pausio.media_library import LibraryError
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
            before = studio.project(**scope)
            for label in ("A · minimal", "B · balanced", "C · expressive"):
                comparison.get_by_role("button", name="Ascolta " + label).click()
                player = comparison.locator("video")
                expect(player).to_have_js_property("paused", False, timeout=20000)
                player.evaluate("el => el.pause()")
                self.assertEqual(studio.project(**scope), before)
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
            phases = page.get_by_role("tablist", name="Sequenza fasi")
            expect(phases.get_by_role("tab")).to_have_count(3)
            page.set_viewport_size({"width": 1280, "height": 850})
            page.get_by_role("button", name="Avvia AI Director", exact=True).first.click()
            page.get_by_role("dialog", name="Autorizza AI Director").get_by_text("Annulla").click()
            page.get_by_role("button", name="Vista classica").click()
            page.reload()
            expect(phases.get_by_role("tab")).to_have_count(4)
            page.get_by_role("button", name="Vista guidata").click()
            phases.get_by_role("tab", name="Rifinitura").click()
            page.get_by_role("button", name="Confronta mix").click()
            mixes = page.get_by_role("dialog", name="Confronta mix")
            # The fixture has one synced sound. Once an automatic mix exists,
            # missing sounds must not silently replace it with a partial plan.
            expect(mixes).to_contain_text("Ascolto sospeso per proteggere il mix")
            expect(mixes.get_by_role("button", name="Ascolta B")).to_have_count(0)
            page.keyboard.press("Escape")
            expect(mixes).not_to_be_attached()
            for width in (320, 390, 1280, 1920):
                page.set_viewport_size({"width": width, "height": 850})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width)
            page.get_by_role("button", name="Suoni", exact=True).click()
            clip = page.locator(".std-mt-clip").first
            expect(clip).to_be_visible()
            monitor = page.locator(".std-monitor")
            for width in (320, 390, 1280):
                page.set_viewport_size({"width": width, "height": 850})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width)
            player = monitor.locator("video")
            monitor.get_by_role("button", name="Riproduci").click()
            expect(monitor.get_by_role("status")).to_have_text("Monitor in riproduzione", timeout=25000)
            # Playwright's wait_for_function uses eval, blocked by Studio's CSP.
            import time
            deadline = time.monotonic() + 25
            while player.evaluate("video => video.currentTime") <= 0.1:
                if time.monotonic() >= deadline:
                    self.fail("Monitor playback did not advance beyond 100 ms")
                page.wait_for_timeout(50)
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
            page.get_by_role("tablist", name="Sequenza fasi").get_by_role("tab", name="Consegna").click()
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
                approved = studio._tape(lib, "shoot", "demo").as_dict()
            with self.assertRaises(LibraryError):
                studio.mutate("duplicate-variant", dict(session="shoot", source="demo",
                              variant="stale", revision=moved.revision, history="active",
                              brand=True, editorial_notebook=True))
            page.get_by_role("button", name="Modifica una copia").click()
            page.get_by_label("Nome della copia").fill("secondo-mix")
            page.get_by_role("button", name="Crea copia", exact=True).click()
            expect(page.locator(".wf-topbar select").last).to_have_value("secondo-mix")
            expect(page.get_by_text("Rifinisci il montaggio", exact=True)).to_be_visible()
            with studio.library() as lib:
                copy = studio._tape(lib, "shoot", "secondo-mix")
                self.assertFalse(copy.view.approved)
                self.assertEqual(copy.view.audio_clips, moved.view.audio_clips)
                self.assertEqual(copy.view.clips, moved.view.clips)
            page.get_by_role("button", name="Suoni", exact=True).click()
            page.get_by_role("button", name="Aggiungi suono").click()
            page.locator(".std-picker").get_by_role("button", name="Inserisci", exact=True).and_(
                page.locator("button:enabled")).click()
            expect(page.locator(".std-mt-clip")).to_have_count(2)
            page.keyboard.press("Escape")
            expect(monitor).not_to_be_attached()
            page.get_by_text("Titoli superiori (0)", exact=True).click()
            page.get_by_role("button", name="Aggiungi titolo al cursore").click()
            page.locator(".pr-title-form input").first.fill("Privacy")
            page.get_by_role("button", name="Salva titolo").click()
            expect(page.get_by_text("Titoli superiori (1)", exact=True)).to_be_visible()
            with studio.library() as lib:
                titled = studio._tape(lib, "shoot", "secondo-mix")
                self.assertEqual(titled.view.graphic_overlays[0]["text"], "Privacy")
                self.assertEqual(titled.view.source_captions, copy.view.source_captions)
            phases.get_by_role("tab", name="Consegna").click()
            with page.expect_response(lambda r: r.url.endswith("/api/library/check-sound-quality"),
                                      timeout=30000) as report:
                page.get_by_role("button", name="Genera", exact=True).click()
            self.assertTrue(report.value.ok)
            self.assertTrue(report.value.json()["metrics"]["preview_measured"])
            expect(page.get_by_text("Generazione anteprima avviata", exact=False)).not_to_be_attached()
            expect(page.get_by_role("button", name="Conferma", exact=True)).to_be_enabled()
            with studio.library() as lib:
                self.assertFalse(studio._tape(lib, "shoot", "secondo-mix").view.approved)
                self.assertEqual(studio._tape(lib, "shoot", "demo").as_dict(), approved)
            page.get_by_role("button", name="Conferma", exact=True).click()
            page.get_by_role("button", name="Esporta MP4", exact=True).click()
            expect(page.locator(".qcd-undo-banner")).not_to_be_attached()
            download = page.get_by_role("link", name="Scarica MP4")
            expect(download).to_be_visible(timeout=30000)
            with page.expect_download() as file:
                download.click()
            self.assertGreater(file.value.path().stat().st_size, 0)
            page.goto(f"http://127.0.0.1:{server.server_port}/workflow/")
            page.locator("main input[type=text]").first.fill("Nuovo progetto")
            page.get_by_role("button", name="Crea progetto", exact=True).click()
            expect(page.locator(".wf-topbar select").last).to_have_value("bozza-1")
            expect(page.get_by_text("Importa i video per iniziare.", exact=False)).to_be_visible()
            page.locator("main input[type=file]").first.set_input_files(video)
            expect(page.get_by_text("take.mp4", exact=True).first).to_be_visible(timeout=15000)
            page.get_by_role("button", name="Apri Studio").click()
            expect(phases.get_by_role("tab", name="Montaggio")).to_have_attribute("aria-selected", "true")
            expect(page.get_by_role("button", name="Revoca")).not_to_be_attached()
            browser.close()
