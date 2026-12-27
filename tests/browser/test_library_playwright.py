"""Real session UI: multi-upload, proxy playback, edits, preview and download."""
from __future__ import annotations
import json, math, os, subprocess, tempfile, threading, time, unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
from pausio.studio import StudioWorkspace, create_server
from pausio.media import probe

ARTIFACTS=Path(os.environ.get('PAUSIO_UI_ARTIFACTS','/tmp/pausio-ui-audit'))

def wait_until(page, predicate, timeout=30000):
    # Evaluate through the browser protocol, not eval() inside the protected
    # page's polling script. Keep the production CSP unchanged.
    deadline=time.monotonic()+timeout/1000
    while time.monotonic()<deadline:
        if page.evaluate(predicate):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"Timed out: {predicate}")


class SessionWorkbenchAudit(unittest.TestCase):
    def test_hyperframes_recipe_form_and_placement(self):
        from unittest.mock import patch
        from contextlib import contextmanager
        from pausio import hyperframes_templates as templates
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"source.mp4"; png=root/"graphic.png"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=240x320:r=30:d=5","-c:v","libx264","-threads","1",str(source)],check=True)
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=604x184","-frames:v","1","-threads","1",str(png)],check=True)
            workspace=StudioWorkspace();server=create_server(port=0,workspace=workspace,library_directory=root/"library")
            service=server.library_studio
            service.mutate("create",{"session":"shoot","title":"HyperFrames"})
            service.mutate("variant",{"session":"shoot","variant":"angle-a"})
            with source.open("rb") as f: asset=service.import_stream("shoot",source.name,f,source.stat().st_size)["asset_id"]
            service.mutate("command",{"session":"shoot","variant":"angle-a","revision":0,"type":"clip.add",
                "payload":{"asset_id":asset,"start_ms":0,"end_ms":5000}})
            @contextmanager
            def fake(recipe,*,cancelled):
                scene=templates.compile_scene(recipe)
                yield png,{"renderer":"hyperframes","renderer_version":"0.0.0","role":"image",
                           "template":scene["template"],"duration_ms":scene["duration_ms"],
                           "recipe_sha256":scene["recipe_sha256"],"placement":scene["placement"]}
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with patch("pausio.hyperframes_render.availability",return_value={"available":True,"version":"0.0.0"}), patch("pausio.hyperframes_render.render_asset",side_effect=fake), sync_playwright() as pw:
                    opts={"headless":True,"args":["--no-sandbox"]}
                    if os.environ.get("PAUSIO_CHROMIUM_EXECUTABLE"):opts["executable_path"]=os.environ["PAUSIO_CHROMIUM_EXECUTABLE"]
                    browser=pw.chromium.launch(**opts);page=browser.new_page(viewport={"width":1440,"height":900})
                    errors=[];page.on("pageerror",lambda e: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/library?session=shoot&variant=angle-a")
                    page.locator("#editorial > summary").click()
                    page.locator("#ed-note").fill("A clear thesis")
                    page.locator("#ed-save").click()
                    wait_until(page, "() => document.querySelector('#ed-status').textContent.includes('v1')")
                    page.reload()
                    page.locator("#editorial > summary").click()
                    wait_until(page, "() => document.querySelector('#ed-note').value === 'A clear thesis'")
                    page.locator("#ed-step").select_option("paper")
                    page.locator("#ed-note").fill("Opening")
                    page.locator("#ed-add").click()
                    for i,value in enumerate(["100","3100","Strong start"]):
                        page.locator("#ed-clips input").nth(i).fill(value)
                    page.locator("#ed-save").click()
                    wait_until(page, "() => document.querySelector('#ed-status').textContent.includes('v2')")
                    for i,(name,end) in enumerate([("natural","3100"),("balanced","2400"),("tight","1700")],3):
                        page.locator("#ed-step").select_option(name)
                        page.locator("#ed-note").fill(name)
                        page.locator("#ed-add").click()
                        for n,value in enumerate(["100",end,name]):
                            page.locator("#ed-clips input").nth(n).fill(value)
                        page.locator("#ed-save").click()
                        wait_until(page, f"() => document.querySelector('#ed-status').textContent.includes('v{i} ·')")
                    page.locator("#ed-mode").select_option("semantic")
                    page.locator("#ed-vad").select_option("none")
                    page.locator("#ed-render").click()
                    wait_until(page, "() => document.querySelectorAll('#ed-trials video').length === 3")
                    self.assertEqual(page.locator("#ed-trials video").evaluate_all("vs => new Set(vs.map(v=>new URL(v.src).searchParams.get('token'))).size"),3)
                    page.locator("#ed-check").click()
                    page.locator("#cancel-proposal").click()
                    page.locator("#editorial > summary").click()
                    page.locator("#composition-options > summary").click()
                    page.locator("#hyperframes-options > summary").click()
                    self.assertEqual(page.locator("#hyperframes-template option").count(),6)
                    page.locator("#hyperframes-template").select_option("key-takeaway")
                    page.locator("#hyperframes-form").get_by_label("Prima riga").fill("Non solo codice")
                    page.locator("#hyperframes-form").get_by_label("Enfasi").fill("Progettare bene.")
                    page.locator("#hyperframes-duration").fill("2.5")
                    page.locator("#hyperframes-start").fill("1")
                    page.locator("#hyperframes-generate").click()
                    add=page.locator("#hyperframes-result").get_by_role("button",name="Aggiungi alla timeline")
                    add.wait_for(state="visible",timeout=20000)
                    self.assertEqual(service.state("shoot","angle-a")["project"]["image_overlays"],[])
                    add.click()
                    wait_until(page,"() => !document.querySelector('#hyperframes-generate').disabled && !document.querySelector('#hyperframes-result button')")
                    rows=service.state("shoot","angle-a")["project"]["image_overlays"]
                    self.assertEqual(len(rows),1);self.assertEqual(rows[0]["start_ms"],1000)
                    self.assertEqual(rows[0]["duration_ms"],2500);self.assertEqual(errors,[])
                    browser.close()
            finally:
                if service.worker:service.worker.join(timeout=30)
                server.shutdown();server.server_close();thread.join(timeout=2);workspace.close()

    def test_pause_captions_and_motion_ui(self):
        from unittest.mock import patch
        from pausio.media import ffmpeg_has_filter
        from pausio.media_library import MediaLibrary
        if not ffmpeg_has_filter("ass"): self.skipTest("libass unavailable")
        ARTIFACTS.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"speech.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=240x320:r=30:d=5",
                "-f","lavfi","-i","aevalsrc=if(between(t\\,1.5\\,3.3)\\,0\\,0.2*sin(2*PI*440*t)):s=48000:d=5",
                "-c:v","libx264","-threads","1","-c:a","aac","-shortest",str(source)],check=True,timeout=30)
            workspace=StudioWorkspace();server=create_server(port=0,workspace=workspace,library_directory=root/"library")
            service=server.library_studio
            service.mutate("create",{"session":"shoot","title":"Parity"})
            service.mutate("variant",{"session":"shoot","variant":"angle-a"})
            with source.open("rb") as f: asset=service.import_stream("shoot",source.name,f,source.stat().st_size)["asset_id"]
            state=service.state("shoot","angle-a"); duration=state["takes"][0]["metadata"]["duration_ms"]
            service.mutate("command",{"session":"shoot","variant":"angle-a","revision":0,"type":"clip.add",
                "payload":{"asset_id":asset,"start_ms":0,"end_ms":duration}})
            transcript={"schema_version":1,"source_duration_ms":duration,"provider":"pausio-local",
                "backend":"mlx-whisper","model":"/private/snapshot","language":"it","text":"Prima Dopo",
                "segments":[{"start_ms":100,"end_ms":800,"text":"Prima",
                             "words":[{"start_ms":100,"end_ms":800,"text":"Prima"}]},
                            {"start_ms":3400,"end_ms":4200,"text":"Dopo",
                             "words":[{"start_ms":3400,"end_ms":4200,"text":"Dopo"}]}],
                "word_timestamps_available":True,"warnings":[],"source":"/private/take.mp4"}
            with (patch("pausio.media_library._check_local_runtime"),
                  patch("pausio.media_library._local_model_directory",return_value=root/"snapshot"),
                  patch("pausio.media_library.transcribe_video_local",return_value=transcript)):
                with MediaLibrary(root/"library") as lib: lib.prepare_transcript("shoot",asset,language="it")
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with sync_playwright() as pw:
                    options={"headless":True,"args":["--no-sandbox"]}
                    if os.environ.get("PAUSIO_CHROMIUM_EXECUTABLE"): options["executable_path"]=os.environ["PAUSIO_CHROMIUM_EXECUTABLE"]
                    browser=pw.chromium.launch(**options); page=browser.new_page(viewport={"width":1440,"height":900})
                    errors=[];page.on("pageerror",lambda e: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/library?session=shoot&variant=angle-a")
                    page.locator("#library-advanced > summary").click()
                    page.get_by_role("button",name="Testo · it · 2 segmenti").click()
                    page.locator(".library-word-timestamps summary").first.click()
                    page.get_by_role("button",name="Vai alla parola").first.wait_for(state="visible")
                    self.assertIn("0:00.100 – 0:00.800",page.locator(".library-word-timestamps").first.inner_text())
                    for width,height in [(1440,900),(390,844),(320,700)]:
                        page.set_viewport_size({"width":width,"height":height})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"),width+1)
                        page.locator("#observation-detail").screenshot(path=str(ARTIFACTS/f"word-timing-{width}.png"))
                    page.set_viewport_size({"width":1440,"height":900})
                    page.get_by_role("button",name="Vai alla parola").first.click()
                    wait_until(page,"() => Math.abs(document.querySelector('#take-player').currentTime-0.1)<0.05")
                    page.locator("#library-advanced > summary").click()
                    import importlib.util
                    page.locator("#vad-options summary").first.click()
                    if importlib.util.find_spec("silero_vad_lite"):
                        page.locator("#vad-benchmark").click()
                        page.locator("#vad-results summary").first.click()
                        self.assertIn("silero 65%",page.locator("#vad-results").inner_text())
                        page.locator("#vad-level").select_option("silero:50")
                    # Exercise the actual Studio job and review UI on a bounded
                    # deterministic score trace, even on CI without Silero.
                    page.locator("#pause-preset").select_option("compare")
                    page.locator("#vad-level").select_option("silero:50")
                    scores=[0.1 if 8<=i<25 else 0.9 for i in range(duration//32)]
                    with patch("pausio.speech_trials.silero_scores",return_value=scores):
                        page.get_by_role("button",name="Analizza pause").click()
                        page.locator("#pause-reconciliation summary").wait_for(state="visible",timeout=60000)
                        page.locator("#pause-reconciliation summary").click()
                        self.assertIn("1 conflitto",page.locator("#pause-reconciliation").inner_text())
                        self.assertIn("Nessun confine",page.locator("#pause-reconciliation").inner_text())
                        self.assertTrue(page.locator("#pause-apply").is_hidden())
                        for width,height in [(1440,900),(390,844),(320,700)]:
                            page.set_viewport_size({"width":width,"height":height})
                            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"),width+1)
                            page.locator("#pause-reconciliation").screenshot(path=str(ARTIFACTS/f"reconciliation-{width}.png"))
                        page.set_viewport_size({"width":1440,"height":900})
                        page.get_by_role("button",name="Vai al contesto").click()
                        wait_until(page,"() => document.querySelector('#take-player').currentTime<0.05")
                    page.locator("#pause-dismiss").click()
                    page.locator("#vad-level").select_option("webrtc:1")
                    page.get_by_role("button",name="Analizza pause").click()
                    page.locator("#pause-trials button").nth(2).click(timeout=60000)
                    self.assertIn("Dinamico",page.locator("#pause-summary").inner_text())
                    self.assertIn("Parole allineate",page.locator("#pause-summary").inner_text())
                    page.locator("#pause-dismiss").click()
                    page.locator("#pause-preset").select_option("balanced")
                    page.get_by_role("button",name="Analizza pause").click()
                    page.locator("#pause-review").wait_for(state="visible",timeout=60000)
                    self.assertEqual(page.locator(".library-clip").count(),1)
                    self.assertIn("Bilanciato",page.locator("#pause-summary").inner_text())
                    page.locator("#pause-apply").click()
                    wait_until(page,"() => document.querySelectorAll('.library-clip').length===2 && document.querySelector('#pause-review').hidden")
                    page.locator("#montage-captions > summary").click()
                    page.locator("#montage-caption-generate").click()
                    wait_until(page,"() => document.querySelectorAll('.library-caption-row').length===2 && !document.querySelector('#montage-caption-generate').disabled")
                    row=page.locator(".library-caption-row").first
                    row.get_by_label("Testo").fill("Testo revisionato")
                    row.get_by_role("button",name="Salva testo").click()
                    wait_until(page,"() => document.querySelector('.library-caption-row input').value==='Testo revisionato' && !document.querySelector('#montage-caption-generate').disabled")
                    page.locator("#montage-fx > summary").click()
                    with patch("pausio.face_reframe.propose_face_anchor",return_value={"status":"skip","reason":"no_stable_unique_face"}):
                        page.locator("#montage-face-suggest").click()
                        page.locator("#montage-face-review").wait_for(state="visible",timeout=20000)
                    self.assertTrue(page.locator("#montage-face-apply").is_hidden())
                    self.assertIn("0 movimenti",page.locator("#montage-fx-count").text_content())
                    page.locator("#montage-motion-save").click()
                    wait_until(page,"() => document.querySelector('#montage-fx-count').textContent.includes('1 movimenti') && !document.querySelector('#montage-dip-save').disabled")
                    page.locator("#montage-dip-save").click()
                    wait_until(page,"() => document.querySelector('#montage-fx-count').textContent.includes('1 transizioni') && !document.querySelector('#preview').disabled")
                    # Browser imports a local synthetic asset and edits the shared tape.
                    audio=root/"riser.wav"
                    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=880:duration=1","-c:a","pcm_s16le",str(audio)],check=True,timeout=30)
                    page.locator("#composition-options > summary").click()
                    page.locator("#composition-role").select_option("riser")
                    page.locator("#composition-file").set_input_files(str(audio))
                    page.get_by_role("button",name="Importa asset").click()
                    page.locator("#composition-controls").get_by_role("button",name="Aggiungi alla timeline",exact=True).wait_for(state="visible",timeout=20000)
                    page.locator("#composition-controls").get_by_role("button",name="Aggiungi alla timeline",exact=True).click()
                    page.get_by_role("button",name="Silenzia traccia").wait_for(state="visible",timeout=20000)
                    page.get_by_label("Voce (dB)").fill("-3")
                    page.get_by_label("Riser (dB)",exact=True).fill("-5")
                    page.get_by_role("button",name="Salva mixer").click()
                    wait_until(page,"() => !document.querySelector('#montage-agent-grant').disabled")
                    page.locator("#director-consent > summary").click()
                    page.locator("#asset-upload-consent").check()
                    # A real client stages edits; the project changes only after the actual UI button.
                    from pausio.local_mcp import StudioClient, call_tool
                    client=StudioClient(server.server_port)
                    page.locator("#montage-agent-grant").click()
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('Solo proposte attivo')")
                    grant=call_tool("pausio_list_sessions",{},client)["sessions"][0]
                    params={"scope":grant["scope"],"variant":"angle-a"}
                    state=call_tool("pausio_get_montage",params,client)
                    self.assertEqual(len(state["audio_clips"]),1)
                    self.assertEqual(state["audio_mix"]["voice_gain_db"],-3)
                    self.assertEqual(len(state["composition_assets"]),1)
                    self.assertEqual(state["audio_mix"]["buses"]["riser"]["gain_db"],-5)
                    self.assertEqual(state["audio_clips"][0]["bus"],"riser")
                    self.assertTrue(grant["asset_upload"])
                    import base64
                    broll=root/"ai-broll.mp4"
                    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=lime:s=96x96:d=1:r=30","-c:v","libx264","-pix_fmt","yuv420p",str(broll)],check=True,timeout=30)
                    imported=call_tool("pausio_import_montage_asset",{**params,"revision":state["revision"],"role":"video","filename":broll.name,"origin":"created_for_user","data_base64":base64.b64encode(broll.read_bytes()).decode()},client)
                    form=page.locator("#composition-controls form").filter(has=page.get_by_role("heading",name="Video B-roll · ai-broll.mp4",exact=True))
                    form.wait_for(state="visible",timeout=20000)
                    form.get_by_label("Durata (s)").fill(".6")
                    form.get_by_label("Offset video sorgente (s)").fill(".1")
                    form.get_by_label("Schermo intero").check()
                    form.get_by_role("button",name="Aggiungi alla timeline").click()
                    wait_until(page,"() => document.querySelectorAll('#composition-controls form').length>=6 && !document.querySelector('#montage-agent-grant').disabled")
                    state=call_tool("pausio_get_montage",params,client)
                    self.assertEqual(state["video_overlays"][0]["asset_sha256"],imported["asset"]["sha256"])
                    self.assertEqual(state["video_overlays"][0]["source_start_ms"],100)
                    # Stage a camera-independent overlay using the shared catalog.
                    fmt=next(t for t in call_tool("pausio_get_scene_templates",{},client)["templates"] if t["id"]=="floating_insight")
                    scene={"id":"9"*32,"template":fmt["id"],"start_ms":100,"duration_ms":1000,"accent":"mint",
                           "content":{f["key"]:f["default"] for f in fmt["fields"]}}
                    commands=[{"type":"scene.template.add","payload":{"scene":scene}},
                              {"type":"clip.audio.gain","payload":{"clip_id":state["clips"][0]["clip_id"],"gain_db":-2}}]
                    checked=call_tool("pausio_validate_montage_edits",{**params,"revision":state["revision"],"commands":commands},client)
                    self.assertTrue(checked["ok"])
                    call_tool("pausio_stage_montage_edits",{**params,"revision":state["revision"],"commands":commands},client)
                    page.locator("#agent-proposal").wait_for(state="visible",timeout=20000)
                    # Studio shows the same shared validation report the MCP dry run returned.
                    shown=page.locator("#agent-proposal-validation").inner_text()
                    self.assertIn(f"durata prevista {checked['projected_duration_ms']/1000:.2f} s",shown)
                    for overlap in checked["caption_collisions"]["scene_template_overlaps"]:
                        self.assertIn("Sottotitoli durante scena "+overlap["layout"],shown)
                    page.locator("#agent-proposal").scroll_into_view_if_needed()
                    page.screenshot(path=str(ARTIFACTS/"agent-proposal-validation.png"))
                    self.assertFalse(call_tool("pausio_get_montage",params,client)["scene_templates"])
                    page.once("dialog",lambda d:d.accept())
                    page.locator("#agent-proposal-apply").click()
                    wait_until(page,"() => document.querySelector('#agent-proposal').hidden && document.querySelector('#montage-scene-count').textContent.includes('1 scene') && !document.querySelector('#preview').disabled")
                    scene_state=call_tool("pausio_get_montage",params,client)
                    self.assertEqual(scene_state["scene_templates"],[scene])
                    self.assertEqual(scene_state["clips"][0]["gain_db"],-2)
                    page.locator("#montage-scenes > summary").click()
                    self.assertTrue(page.get_by_role("button",name="Rimuovi scena").is_visible())
                    page.locator("#preview").click()
                    wait_until(page,"() => !document.querySelector('#rendered-preview').hidden && document.querySelector('#assembly-player').readyState>=1",timeout=60000)
                    self.assertTrue(page.locator("#export").is_disabled())
                    for width,height in [(1440,900),(1024,768),(390,844),(320,700)]:
                        page.set_viewport_size({"width":width,"height":height})
                        overflow=page.evaluate("""() => [...document.querySelectorAll('body *')].map(e=>({id:e.id,tag:e.tagName,cls:String(e.className),right:Math.round(e.getBoundingClientRect().right)})).filter(e=>e.right>innerWidth+1).slice(0,20)""")
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"),width+1,overflow)
                        page.locator("#composition-options").scroll_into_view_if_needed()
                        page.screenshot(path=str(ARTIFACTS/f"composition-parity-{width}.png"))
                        page.locator("#montage-fx").scroll_into_view_if_needed()
                        page.screenshot(path=str(ARTIFACTS/f"multi-parity-{width}.png"))
                    # One Director click with selected modalities, followed by direct
                    # edit and observation without a second UI approval.
                    page.locator("#director-grant").click()
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('AI Director attivo')")
                    director=call_tool("pausio_list_sessions",{},client)["sessions"][0]
                    self.assertEqual(director["director"],{"frames":True,"audio":True})
                    dp={"scope":director["scope"],"variant":"angle-a"}
                    before=call_tool("pausio_get_montage",dp,client)
                    change={"type":"clip.audio.gain","payload":{"clip_id":before["clips"][0]["clip_id"],"gain_db":-4}}
                    done=call_tool("pausio_apply_montage_edits",{**dp,"revision":before["revision"],"commands":[change]},client)
                    self.assertTrue(done["applied"])
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('1 batch')")
                    self.assertTrue(page.locator("#agent-proposal").is_hidden())
                    self.assertTrue(page.locator("#montage-share-preview").is_hidden())
                    self.assertTrue(page.locator("#export").is_disabled())
                    self.assertEqual(call_tool("pausio_get_montage",dp,client)["clips"][0]["gain_db"],-4)
                    for width,height in [(1440,900),(390,844),(320,700)]:
                        page.set_viewport_size({"width":width,"height":height})
                        page.locator("#access-revoke").scroll_into_view_if_needed()
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"),width+1)
                        page.screenshot(path=str(ARTIFACTS/f"director-{width}.png"))
                    page.locator("#access-revoke").click()
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('Pronto')")
                    self.assertEqual(call_tool("pausio_list_sessions",{},client)["sessions"],[])
                    self.assertEqual(errors,[])
                    browser.close()
            finally:
                server.shutdown();server.server_close();thread.join(timeout=2);workspace.close()

    def test_multitake_ui(self):
        ARTIFACTS.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); inputs=[]
            for i,(color,tone) in enumerate([('red',440),('blue',880)]):
                target=root/f'take-{i+1}.mp4'
                subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',f'color={color}:s=240x320:r=24:d=2',
                                '-f','lavfi','-i',f'sine={tone}:duration=2','-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-c:a','aac','-shortest',str(target)],check=True,timeout=30)
                inputs.append(str(target))
            workspace=StudioWorkspace();server=create_server(port=0,workspace=workspace,library_directory=root/'library')
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with sync_playwright() as pw:
                    options={'headless':True,'args':['--no-sandbox']}
                    if os.environ.get('PAUSIO_CHROMIUM_EXECUTABLE'):options['executable_path']=os.environ['PAUSIO_CHROMIUM_EXECUTABLE']
                    browser=pw.chromium.launch(**options);context=browser.new_context(viewport={'width':1440,'height':900},accept_downloads=True);page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    page.goto(f'http://127.0.0.1:{server.server_port}/');page.get_by_role('link',name='Sessioni multi-take →').click();page.wait_for_url('**/library')
                    page.locator('#session-title').fill('Rattle test');page.locator('#create-session button').click();page.locator('#take-upload').wait_for(state='attached')
                    wait_until(page, "() => !document.querySelector('#take-upload').disabled && !document.querySelector('#session-content').hidden")
                    page.locator('#take-upload').set_input_files(inputs);wait_until(page, "() => document.querySelectorAll('.library-take').length===2 && !document.querySelector('#take-upload').disabled",timeout=30000)
                    # The common journey is one explicit action, without opening advanced controls.
                    self.assertTrue(page.locator('#director-grant').is_visible())
                    self.assertFalse(page.locator('#access-all').is_visible())
                    self.assertFalse(page.locator('#director-consent').evaluate('el => el.open'))
                    self.assertFalse(page.locator('#library-advanced').evaluate('el => el.open'))
                    self.assertFalse(page.locator('#montage-controls').is_visible())
                    self.assertFalse(page.locator('#proxy-profile').is_visible())
                    from pausio.local_mcp import StudioClient, call_tool
                    client = StudioClient(server.server_port)
                    self.assertEqual(call_tool('pausio_list_sessions', {}, client)['sessions'], [])
                    for w,h in [(1440,900),(1024,768),(390,844),(320,700)]:
                        page.set_viewport_size({'width':w,'height':h})
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),w+1)
                        cta=page.locator('#director-grant').bounding_box()
                        self.assertLessEqual(cta['y']+cta['height'],h)
                        page.screenshot(path=str(ARTIFACTS/f'library-simple-{w}.png'),full_page=False)
                    page.set_viewport_size({'width':1440,'height':900})
                    # A stale Python Studio can serve the new static UI after git pull.
                    # Remove the negotiated state field (as in an older server) and
                    # verify that no invalid grant is attempted and the remedy is clear.
                    def old_state(route):
                        response=route.fetch()
                        body=response.json();body['director_ui_version']=1
                        route.fulfill(response=response,json=body)
                    page.route('**/api/library/state*',old_state)
                    page.reload()
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('Studio non aggiornato')")
                    self.assertTrue(page.locator('#director-grant').is_disabled())
                    self.assertEqual(call_tool('pausio_list_sessions', {}, client)['sessions'], [])
                    page.unroute('**/api/library/state*',old_state)
                    page.reload()
                    wait_until(page,"() => !document.querySelector('#director-grant').disabled")
                    # Starting with no variant creates exactly one draft and grants
                    # all clearly disclosed default modalities, without opening settings.
                    page.locator('#director-grant').click()
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('AI Director attivo')")
                    director=call_tool('pausio_list_sessions',{},client)['sessions'][0]
                    self.assertEqual(director['variant'],'montaggio')
                    self.assertEqual(director['director'],{'frames':True,'audio':True})
                    self.assertTrue(director['asset_upload'])
                    self.assertTrue(director['full_director'])
                    self.assertTrue(director['until_revoked'])
                    self.assertEqual(page.locator('#variant-picker').input_value(),'montaggio')
                    self.assertFalse(page.locator('#director-consent').evaluate('el => el.open'))
                    page.locator('#access-revoke').click()
                    wait_until(page,"() => document.querySelector('#assistant-next').hidden")
                    page.locator('#variant-picker').select_option('')
                    self.assertIn('Fino a revoca',page.locator('#assistant-description').inner_text())
                    self.assertIn('import di piccoli asset',page.locator('#assistant-description').inner_text())
                    page.locator('#director-grant').click()
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('AI Director attivo')")
                    full=call_tool('pausio_list_sessions',{},client)['sessions'][0]
                    self.assertEqual(full['variant'],'montaggio-2')
                    self.assertEqual(full['director'],{'frames':True,'audio':True})
                    self.assertTrue(full['asset_upload'])
                    self.assertTrue(full['until_revoked'])
                    self.assertIsNone(full['seconds'])
                    page.reload()
                    wait_until(page,"() => document.querySelector('#assistant-status').textContent.includes('AI Director attivo')")
                    self.assertTrue(page.locator('#director-grant').is_hidden())
                    self.assertEqual(call_tool('pausio_list_sessions',{},client)['sessions'][0]['scope'],full['scope'])
                    page.locator('#access-revoke').click()
                    wait_until(page,"() => document.querySelector('#assistant-next').hidden")
                    page.locator('#variant-picker').select_option('')
                    page.locator('#director-consent > summary').click()
                    self.assertIn('2 video',page.locator('#access-all').inner_text())
                    page.locator('#access-all').click()
                    wait_until(page,"() => !document.querySelector('#assistant-next').hidden")
                    grant = call_tool('pausio_list_sessions', {}, client)['sessions'][0]
                    self.assertEqual((grant['count'],grant['text'],grant['prepare']),(2,True,True))
                    self.assertEqual(len(call_tool('pausio_list_takes', {'scope':grant['scope']}, client)['takes']),2)
                    with self.assertRaisesRegex(ValueError,'Nessun pacchetto autorizzato'):
                        call_tool('pausio_list_shared_samples', {}, client)
                    self.assertFalse(page.locator('#evidence-pack-review').is_visible())
                    granted_takes=call_tool('pausio_list_takes', {'scope':grant['scope']}, client)['takes']
                    call_tool('pausio_prepare_samples', {'scope':grant['scope'],'windows':[
                        {'asset_id':granted_takes[0]['asset_id'],'start_ms':0,'end_ms':1000}],
                        'audio':True,'frames':True},client)
                    page.locator('#evidence-pack-review').wait_for(state='visible',timeout=45000)
                    wait_until(page,"() => document.querySelectorAll('#evidence-pack-files article').length===1 && !document.querySelector('#share-apply').disabled",timeout=45000)
                    self.assertFalse(page.locator('#share-frames').is_checked())
                    self.assertFalse(page.locator('#share-audio').is_checked())
                    with self.assertRaisesRegex(ValueError,'Nessun pacchetto autorizzato'):
                        call_tool('pausio_list_shared_samples', {}, client)
                    page.locator('#evidence-pack-review details summary').click()
                    page.locator('#evidence-discard').click()
                    page.locator('#evidence-pack-review').wait_for(state='hidden')
                    page.locator('#access-revoke').click()
                    wait_until(page,"() => document.querySelector('#assistant-next').hidden")
                    self.assertEqual(call_tool('pausio_list_sessions', {}, client)['sessions'],[])
                    page.locator('#proxy-settings summary').click()
                    page.locator('#proxy-profile').select_option('360p');page.locator('#prepare-all').click()
                    wait_until(page, "() => [...document.querySelectorAll('.library-take button')].filter(b=>b.textContent.startsWith('360p ·')).length===2 && !document.querySelector('#prepare-all').disabled",timeout=45000)
                    page.locator('#library-advanced > summary').click()
                    page.locator('#analyze-audio').click()
                    wait_until(page, "() => document.querySelectorAll('.library-metrics').length===2 && !document.querySelector('#analyze-audio').disabled",timeout=45000)
                    page.locator('#select-evidence').click()
                    from pausio.local_mcp import StudioClient, call_tool
                    client = StudioClient(server.server_port)
                    page.locator('#access-grant').click()
                    wait_until(page, "() => !document.querySelector('#access-revoke').disabled")
                    grant = call_tool('pausio_list_sessions', {}, client)['sessions'][0]
                    self.assertFalse(grant['text'] or grant['prepare'])
                    self.assertEqual(len(call_tool('pausio_list_takes', {'scope':grant['scope']}, client)['takes']), 2)
                    page.locator('#access-revoke').click()
                    wait_until(page, "() => document.querySelector('#access-revoke').disabled")
                    self.assertFalse(call_tool('pausio_list_sessions', {}, client)['sessions'])
                    with page.expect_download() as downloaded:page.locator('#download-evidence').click()
                    evidence_file=root/'evidence.json';downloaded.value.save_as(evidence_file)
                    evidence=json.loads(evidence_file.read_text());self.assertEqual(len(evidence['takes']),2);self.assertFalse(evidence['transcripts_included'])
                    page.locator('#mode-edit').click()
                    if not page.locator('#director-consent').evaluate('el => el.open'):page.locator('#director-consent > summary').click()
                    page.locator('#variant-name').fill('angle-a');page.locator('#create-variant').get_by_role('button', name='Crea', exact=True).click();wait_until(page, "() => !document.querySelector('#project-actions').hidden && !document.querySelector('#variant-name').disabled")
                    take=page.locator('.library-take').nth(0);take.get_by_role('button',name='Guarda take-1.mp4').click()
                    wait_until(page, "() => document.querySelector('#take-player').readyState>=1",timeout=20000)
                    self.assertIn('proxy=',page.locator('#take-player').get_attribute('src'))
                    page.locator('#clip-start').fill('0.200');page.locator('#clip-end').fill('1.000');page.locator('#add-clip').click();wait_until(page, "() => document.querySelectorAll('.library-clip').length===1 && !document.querySelector('#add-clip').disabled")
                    page.locator('.library-take').nth(1).get_by_role('button',name='Guarda take-2.mp4').click();wait_until(page, "() => document.querySelector('#take-player').readyState>=1",timeout=20000)
                    page.locator('#clip-start').fill('0.500');page.locator('#clip-end').fill('1.300');page.locator('#add-clip').click();wait_until(page, "() => document.querySelectorAll('.library-clip').length===2 && !document.querySelector('#add-clip').disabled")
                    page.get_by_role('button',name='Sposta clip 2 prima').click();wait_until(page, "() => document.querySelector('.library-clip .library-filename').textContent.includes('take-2')")
                    page.locator('#undo').click();wait_until(page, "() => document.querySelector('.library-clip .library-filename').textContent.includes('take-1')")
                    page.locator('#redo').click();wait_until(page, "() => document.querySelector('.library-clip .library-filename').textContent.includes('take-2')")
                    row=page.locator('.library-clip').first;row.get_by_label('Fine sorgente (s)').fill('1.100');row.get_by_role('button',name='Salva trim').click();wait_until(page, "() => document.querySelector('#timeline-duration').textContent==='0:01.400'")
                    if not page.locator('#master-options').evaluate('el => el.open'):page.locator('#master-options > summary').click()
                    self.assertFalse(page.locator('#master-enabled').is_checked())
                    page.locator('#master-enabled').check()
                    page.locator('#master-lufs').fill('-17')
                    page.locator('#master-save').click()
                    wait_until(page, "() => document.querySelector('#master-state').textContent==='Attivo' && !document.querySelector('#master-save').disabled")
                    gain=page.locator('.library-clip').first
                    gain.get_by_label('Gain clip (dB)').fill('-2')
                    gain.get_by_role('button',name='Salva gain').click()
                    wait_until(page, "() => document.querySelector('.library-clip-gain input').value==='-2' && !document.querySelector('#undo').disabled")
                    page.locator('#undo').click()
                    wait_until(page, "() => document.querySelector('.library-clip-gain input').value==='0' && !document.querySelector('#redo').disabled")
                    page.locator('#redo').click()
                    wait_until(page, "() => document.querySelector('.library-clip-gain input').value==='-2' && !document.querySelector('#preview').disabled")
                    self.assertTrue(page.locator('#export').is_disabled())
                    page.locator('#preview').click();wait_until(page, "() => !document.querySelector('#rendered-preview').hidden && document.querySelector('#assembly-player').readyState>=1",timeout=60000)
                    self.assertIn('Loudness AAC decodificato',page.locator('#master-reports').inner_text())
                    self.assertIn('Anteprima · misurata',page.locator('#master-reports').inner_text())
                    page.locator('#project-file-options > summary').click()
                    page.locator('#review').click()
                    page.locator('#review-download').wait_for(state='visible',timeout=60000)
                    with page.expect_download() as downloaded:page.locator('#review-download').click()
                    review=root/'review.mp4';downloaded.value.save_as(review)
                    meta=probe(review)
                    self.assertEqual((meta.width,meta.height,meta.has_audio),(360,640,True))
                    self.assertTrue(page.locator('#export').is_disabled())
                    page.locator('#approve').click();wait_until(page, "() => !document.querySelector('#export').disabled")
                    page.locator('#export').click();wait_until(page, "() => !document.querySelector('#download').hidden",timeout=60000)
                    self.assertIn('Export · misurato',page.locator('#master-reports').inner_text())
                    with page.expect_download() as downloaded:page.locator('#download').click()
                    final=root/'export.mp4';downloaded.value.save_as(final);self.assertEqual((probe(final).width,probe(final).height),(1080,1920))
                    # Confirm persisted history after full page reload and independent B.
                    page.reload();wait_until(page, "() => document.querySelectorAll('.library-clip').length===2 && !document.querySelector('#download').hidden")
                    if not page.locator('#director-consent').evaluate('el => el.open'):page.locator('#director-consent > summary').click()
                    page.locator('#variant-name').fill('angle-b');page.locator('#create-variant').get_by_role('button', name='Crea', exact=True).click();wait_until(page, "() => document.querySelector('#variant-picker').value==='angle-b' && document.querySelectorAll('.library-clip').length===0")
                    if not page.locator('#master-options').evaluate('el => el.open'):page.locator('#master-options > summary').click()
                    self.assertFalse(page.locator('#master-enabled').is_checked())
                    proposal={'format':'pausio.montage-proposal','schema_version':1,'session':evidence['session'],'variant':'angle-b','expected_revision':0,'clips':[{'asset_id':t['asset_id'],'start_ms':200,'end_ms':800} for t in evidence['takes']]}
                    proposal_file=root/'proposal.json';proposal_file.write_text(json.dumps(proposal))
                    if not page.locator('#project-file-options').evaluate('el => el.open'):page.locator('#project-file-options > summary').click()
                    page.locator('#proposal-upload').set_input_files(str(proposal_file))
                    page.locator('#proposal-review').wait_for(state='visible')
                    self.assertEqual(page.locator('.library-clip').count(),0)
                    page.locator('#apply-proposal').click()
                    wait_until(page, "() => document.querySelectorAll('.library-clip').length===2 && document.querySelector('#export').disabled && !document.querySelector('#undo').disabled")
                    page.locator('#undo').click()
                    wait_until(page, "() => document.querySelectorAll('.library-clip').length===0")
                    page.locator('#variant-picker').select_option('angle-a');wait_until(page, "() => document.querySelectorAll('.library-clip').length===2")
                    self.assertTrue(page.locator('#master-enabled').is_checked())
                    self.assertEqual(page.locator('#master-lufs').input_value(),'-17')
                    # Select private content explicitly: no modalities or package by default.
                    if not page.locator('#library-advanced').evaluate('el => el.open'):page.locator('#library-advanced > summary').click()
                    for ident in ('frames','audio','motion','transcript'):
                        self.assertFalse(page.locator('#evidence-'+ident).is_checked())
                    self.assertTrue(page.locator('#evidence-generate').is_disabled())
                    page.locator('#evidence-take').select_option(evidence['takes'][0]['asset_id'])
                    page.locator('#evidence-sample').click()
                    page.locator('#evidence-take').select_option(evidence['takes'][1]['asset_id'])
                    page.locator('#evidence-start').fill('0.200');page.locator('#evidence-end').fill('1.400')
                    page.locator('#evidence-add').click()
                    self.assertEqual(page.locator('.library-evidence-window').count(),2)
                    self.assertTrue(page.locator('#evidence-generate').is_disabled())
                    for ident in ('frames','audio','motion'):
                        page.locator('#evidence-'+ident).check()
                    page.locator('#evidence-generate').click()
                    wait_until(page,"() => document.querySelectorAll('#evidence-pack-files article').length===2 && !document.querySelector('#evidence-download-zip').disabled",timeout=60000)
                    for name,selector in [('Mostra Fotogramma','#evidence-pack-files img'),('Mostra Audio originale','#evidence-pack-files audio'),('Mostra Video muto','#evidence-pack-files video')]:
                        page.get_by_role('button',name=name,exact=False).first.click()
                        page.locator(selector).first.wait_for(state='visible')
                    wait_until(page,"() => document.querySelector('#evidence-pack-files img').naturalWidth>0 && document.querySelector('#evidence-pack-files audio').readyState>=1 && document.querySelector('#evidence-pack-files video').readyState>=1",timeout=20000)
                    # A recognized container is not enough: advance each actual
                    # local media clock and pause before capturing screenshots.
                    for selector in ('#evidence-pack-files audio','#evidence-pack-files video'):
                        media=page.locator(selector).first
                        media.evaluate("el => el.play()")
                        wait_until(page,f"() => document.querySelector('{selector}').currentTime>0.15",timeout=12000)
                        media.evaluate("el => el.pause()")
                        duration=media.evaluate("el => el.duration");self.assertTrue(math.isfinite(duration));self.assertGreater(duration,0)
                    if not page.locator('#evidence-pack-review details').evaluate('el => el.open'):page.locator('#evidence-pack-review details summary').click()
                    with page.expect_download() as downloaded:page.locator('#evidence-download-zip').click()
                    bundle=root/'evidence.zip';downloaded.value.save_as(bundle)
                    import zipfile
                    with zipfile.ZipFile(bundle) as z:
                        doc=json.loads(z.read('pausio-evidence.json'))
                        self.assertEqual(len(doc['samples']),2)
                        self.assertFalse(doc['transcripts_included'])
                        self.assertEqual(len(z.namelist()),11)
                    # Pack generation leaves montage, approval and master intact.
                    self.assertEqual(page.locator('.library-clip').count(),2)
                    self.assertTrue(page.locator('#master-enabled').is_checked())
                    self.assertIn('completata',page.locator('#batch-summary').inner_text())
                    self.assertIn('2 / 2',page.locator('#batch-summary').inner_text())
                    page.locator('#share-frames').check()
                    page.locator('#share-apply').click()
                    wait_until(page,"() => document.querySelector('#share-state').textContent.includes('Attivo per fotogrammi')")
                    page.locator('#share-revoke').click()
                    wait_until(page,"() => document.querySelector('#share-revoke').disabled")
                    measurements=[]
                    for w,h in [(1440,900),(1024,768),(768,900),(390,844),(320,700)]:
                        page.set_viewport_size({'width':w,'height':h});page.wait_for_timeout(150)
                        width=page.evaluate('document.documentElement.scrollWidth');measurements.append({'width':w,'height':h,'scrollWidth':width});self.assertLessEqual(width,w+1)
                        page.screenshot(path=str(ARTIFACTS/f'library-{w}.png'),full_page=True)
                    (ARTIFACTS/'library-layout.json').write_text(json.dumps(measurements,indent=2));self.assertEqual(errors,[])
                    page.locator('#evidence-discard').click()
                    wait_until(page,"() => document.querySelector('#evidence-pack-review').hidden && !document.querySelector('#evidence-generate').disabled")
                    self.assertEqual(errors,[])
                    page.locator('#batch-discard').click()
                    page.locator('#batch-panel').wait_for(state='hidden')
                    self.assertEqual(page.locator('.library-clip').count(),2)
                    context.close();browser.close()
            finally:
                if server.library_studio.worker:server.library_studio.worker.join(timeout=30)
                server.shutdown();server.server_close();thread.join(timeout=2);workspace.close()

