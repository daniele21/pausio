"""Real Studio advanced command editor: descriptor form, Verifica, Applica, undo."""
from __future__ import annotations
import json, os, subprocess, tempfile, threading, time, unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
from pausio.studio import StudioWorkspace, create_server

ARTIFACTS=Path(os.environ.get('PAUSIO_UI_ARTIFACTS','/tmp/pausio-ui-audit'))


def wait_until(page, predicate, timeout=30000):
    deadline=time.monotonic()+timeout/1000
    while time.monotonic()<deadline:
        if page.evaluate(predicate):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"Timed out: {predicate}")


class CommandEditorAudit(unittest.TestCase):
    def test_descriptor_form_verify_apply_and_undo(self):
        ARTIFACTS.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            workspace=StudioWorkspace();server=create_server(port=0,workspace=workspace,library_directory=root/'library')
            service=server.library_studio
            service.mutate('create',{'session':'shoot','title':'Editor'})
            service.mutate('variant',{'session':'shoot','variant':'angle-a'})
            assets=[]
            for i,(color,tone) in enumerate([('red',440),('blue',880)]):
                target=root/f'take-{i+1}.mp4'
                subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',f'color={color}:s=240x320:r=24:d=2',
                                '-f','lavfi','-i',f'sine={tone}:duration=2','-c:v','libx264','-threads','1','-pix_fmt','yuv420p',
                                '-c:a','aac','-shortest',str(target)],check=True,timeout=30)
                with target.open('rb') as f:assets.append(service.import_stream('shoot',target.name,f,target.stat().st_size)['asset_id'])
            durations=[t['metadata']['duration_ms'] for t in sorted(service.state('shoot')['takes'],key=lambda t:assets.index(t['asset_id']))]
            revision=0
            for asset,duration in zip(assets,durations):
                revision=service.mutate('command',{'session':'shoot','variant':'angle-a','revision':revision,'type':'clip.add',
                                                   'payload':{'asset_id':asset,'start_ms':0,'end_ms':duration}})['project']['revision']
            project=lambda:service.state('shoot','angle-a')['project']
            start=project(); clip_a,clip_b=(c['clip_id'] for c in start['clips'])
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with sync_playwright() as pw:
                    options={'headless':True,'args':['--no-sandbox']}
                    if os.environ.get('PAUSIO_CHROMIUM_EXECUTABLE'):options['executable_path']=os.environ['PAUSIO_CHROMIUM_EXECUTABLE']
                    browser=pw.chromium.launch(**options);page=browser.new_page(viewport={'width':1440,'height':900})
                    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    requests=[];page.on('request',lambda r:requests.append(r.url.split('/api/library/')[-1]) if '/api/library/command' in r.url else None)
                    page.goto(f'http://127.0.0.1:{server.server_port}/library?session=shoot&variant=angle-a')
                    editor=page.locator('#montage-command-editor')
                    editor.wait_for(state='visible')
                    # Collapsed by default: an advanced tool, not another primary panel.
                    self.assertFalse(editor.evaluate('el => el.open'))
                    summary=editor.locator(':scope > summary');summary.focus();page.keyboard.press('Enter')
                    wait_until(page,"() => document.querySelector('#command-editor-type').options.length >= 40")
                    groups=page.locator('#command-editor-type optgroup').evaluate_all('g => g.map(x => x.label)')
                    self.assertIn('Clip della timeline',groups);self.assertNotIn('timeline.approve',page.locator('#command-editor-type').inner_text())
                    fields=page.locator('#command-editor-fields')
                    # Every descriptor renders a form whose prefilled value can be read into a row.
                    kinds=page.locator('#command-editor-type option').evaluate_all('o => o.map(x => x.value)')
                    for i,kind in enumerate(kinds):
                        page.locator('#command-editor-type').select_option(kind)
                        page.locator('#command-editor-add').click()
                        self.assertEqual(page.locator('#command-editor-rows > li').count(),i%20+1,kind)
                        if i%20==19:page.get_by_role('button',name='Svuota lotto').click()
                    self.assertGreaterEqual(len(kinds),40)
                    # Nested objects, optional fields and JSON fallbacks stay inside 320 px.
                    for kind in ('audio.add','caption.configure','scene.template.add','clip.split'):
                        page.locator('#command-editor-type').select_option(kind)
                        page.set_viewport_size({'width':320,'height':700});page.wait_for_timeout(100)
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),321,kind)
                        page.locator('#command-editor-fields').screenshot(path=str(ARTIFACTS/f'command-editor-form-{kind}-320.png'))
                        page.set_viewport_size({'width':1440,'height':900})
                    if page.locator('#command-editor-rows > li').count():page.get_by_role('button',name='Svuota lotto').click()
                    wait_until(page, "() => !document.querySelector('#command-editor-rows > li')")
                    self.assertEqual(page.locator('#command-editor-rows > li').count(),0)
                    # 1) clip.audio.gain from the generated form, prefilled with a real clip ID.
                    page.locator('#command-editor-type').select_option('clip.audio.gain')
                    self.assertEqual(fields.locator('[data-field=clip_id]').input_value(),clip_a)
                    gain=fields.locator('[data-field=gain_db]')
                    self.assertEqual((gain.get_attribute('min'),gain.get_attribute('max')),('-18','12'))
                    gain.fill('-4');page.locator('#command-editor-add').click()
                    # 2) clip.trim on the second clip: source-clock integers in ms.
                    page.locator('#command-editor-type').select_option('clip.trim')
                    self.assertIn('tempo del take originale',fields.inner_text())
                    fields.locator('[data-field=clip_id]').select_option(clip_b)
                    fields.locator('[data-field=start_ms]').fill('200');fields.locator('[data-field=end_ms]').fill('1500')
                    page.locator('#command-editor-add').click()
                    self.assertEqual(page.locator('#command-editor-rows > li').count(),2)
                    self.assertEqual(page.locator('#command-editor-count').inner_text(),'2 comandi')
                    self.assertTrue(page.locator('#command-editor-apply').is_disabled())  # verify first
                    projected=durations[0]+1300
                    page.locator('#command-editor-verify').click()
                    wait_until(page,f"() => document.querySelector('#command-editor-validation').textContent.includes('durata prevista {projected/1000:.2f} s')")
                    self.assertEqual(project()['revision'],start['revision'])  # dry run saved nothing
                    # 3) An out-of-range value is reported by the server on that row.
                    page.get_by_role('button',name='Modifica comando 2').click()
                    self.assertEqual(fields.locator('[data-field=end_ms]').input_value(),'1500')
                    fields.locator('[data-field=end_ms]').fill('9000')
                    page.locator('#command-editor-add').click()
                    self.assertTrue(page.locator('#command-editor-apply').is_disabled())
                    page.locator('#command-editor-verify').click()
                    wait_until(page,"() => document.querySelector('#command-editor-rows > li:nth-child(2)').classList.contains('is-error')")
                    row2=page.locator('#command-editor-rows > li').nth(1)
                    self.assertIn('Errore:',row2.inner_text())
                    self.assertNotIn('is-error',page.locator('#command-editor-rows > li').nth(0).get_attribute('class'))
                    self.assertIn('Comando #2 (clip.trim)',page.locator('#command-editor-validation').inner_text())
                    self.assertTrue(page.locator('#command-editor-apply').is_disabled())
                    self.assertEqual(project()['revision'],start['revision'])
                    for w,h in [(1440,900),(390,844),(320,700)]:
                        page.set_viewport_size({'width':w,'height':h});page.wait_for_timeout(150)
                        width=page.evaluate('document.documentElement.scrollWidth')
                        self.assertLessEqual(width,w+1,f'overflow at {w}: {width}')
                        overflow=editor.evaluate("el => [...el.querySelectorAll('*')].filter(x => x.getBoundingClientRect().right > document.documentElement.clientWidth + 1).map(x => x.tagName + '#' + x.id + '.' + x.className).slice(0, 5)")
                        self.assertEqual(overflow,[],f'children overflow at {w}')
                        editor.scroll_into_view_if_needed()
                        editor.screenshot(path=str(ARTIFACTS/f'command-editor-error-{w}.png'))
                    page.set_viewport_size({'width':1440,'height':900})
                    # 4) Fix, verify, apply through the human command-batch path.
                    page.get_by_role('button',name='Modifica comando 2').click()
                    fields.locator('[data-field=end_ms]').fill('1500');page.locator('#command-editor-add').click()
                    page.locator('#command-editor-verify').click()
                    wait_until(page,"() => !document.querySelector('#command-editor-apply').disabled")
                    self.assertNotIn('is-error',page.locator('#command-editor-rows').inner_html())
                    editor.screenshot(path=str(ARTIFACTS/'command-editor-verified-1440.png'))
                    page.locator('#command-editor-apply').click()
                    wait_until(page,"() => document.querySelector('#library-status').textContent.includes('Lotto applicato')")
                    after=project()
                    self.assertEqual(after['revision'],start['revision']+2)
                    self.assertEqual(after['duration_ms'],projected)
                    self.assertEqual(after['clips'][0]['clip_id'],clip_a)
                    self.assertEqual((after['clips'][1]['start_ms'],after['clips'][1]['end_ms']),(200,1500))
                    wait_until(page, "() => !document.querySelector('#command-editor-rows > li')")
                    self.assertEqual(page.locator('#command-editor-rows > li').count(),0)
                    self.assertIn('command-dry-run',requests);self.assertIn('command-batch',requests)
                    # 5) Undo stays available (one history step per command).
                    wait_until(page,"() => !document.querySelector('#undo').disabled")
                    page.locator('#undo').click()
                    wait_until(page,f"() => document.querySelector('#timeline-duration').textContent !== ''")
                    deadline=time.monotonic()+10
                    while project()['revision']!=after['revision']+1 and time.monotonic()<deadline:time.sleep(.1)
                    undone=project()
                    self.assertEqual(undone['revision'],after['revision']+1)
                    self.assertEqual(undone['duration_ms'],durations[0]+durations[1])
                    for w,h in [(390,844),(320,700)]:
                        page.set_viewport_size({'width':w,'height':h});page.wait_for_timeout(150)
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),w+1)
                        editor.scroll_into_view_if_needed();page.screenshot(path=str(ARTIFACTS/f'command-editor-page-{w}.png'))
                    self.assertEqual(errors,[])
                    browser.close()
            finally:
                server.shutdown();server.server_close();thread.join(timeout=2);workspace.close()


if __name__=='__main__':
    unittest.main()
