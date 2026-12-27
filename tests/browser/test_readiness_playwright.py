"""D3 publication readiness in the multi-take Studio, through the real UI.

Session, upload, clips, preview render and trim all go through the browser and
the live loopback Studio (port 0, temporary library). The panel is compared
with the endpoint JSON for the same revision.
"""
from __future__ import annotations
import os, subprocess, tempfile, threading, time, unittest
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


def it_number(value):
    return ('−' if value<0 else '')+f"{abs(value):.1f}".replace('.',',')


READINESS_JSON="""async () => {
  const p=new URLSearchParams(location.search);
  const state=await (await fetch('/api/library/state?'+new URLSearchParams({session:p.get('session'),variant:p.get('variant')}),{headers:{'X-Pausio-Client':'studio'}})).json();
  const r=await fetch('/api/library/montage-readiness',{method:'POST',headers:{'Content-Type':'application/json','X-Pausio-Client':'studio'},
    body:JSON.stringify({session:p.get('session'),variant:p.get('variant'),revision:state.project.revision})});
  return await r.json();
}"""
PANEL="""() => ({
  codes:[...document.querySelectorAll('#readiness-issues li[data-code]')].map(li=>[li.dataset.code,li.dataset.severity,li.dataset.startMs===undefined?null:Number(li.dataset.startMs),li.dataset.endMs===undefined?null:Number(li.dataset.endMs)]),
  counts:Object.fromEntries([...document.querySelectorAll('.library-readiness-chip')].map(c=>[c.dataset.severity,Number(c.dataset.count)])),
  render:document.querySelector('#readiness-render').dataset.status,
  text:document.querySelector('#readiness-panel').innerText,
})"""


class ReadinessPanelAudit(unittest.TestCase):
    def assert_matches_endpoint(self, page):
        expected=page.evaluate(READINESS_JSON)
        panel=page.evaluate(PANEL)
        self.assertFalse(expected['text_included'])
        self.assertEqual(panel['codes'],[[i['code'],i['severity'],
            (i['output_range'] or {}).get('start_ms'),(i['output_range'] or {}).get('end_ms')] for i in expected['issues']])
        self.assertEqual(panel['counts'],{k:expected['summary'][k] for k in ('error','warning','unknown','info')})
        self.assertEqual(panel['render'],expected['render']['status'])
        self.assertIn(f"revisione {expected['revision']}",page.locator('#readiness-status').inner_text())
        return expected, panel

    def test_readiness_panel_lists_issues_seeks_and_tracks_render(self):
        ARTIFACTS.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/'readiness-take.mp4'
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=240x320:r=24:d=4',
                            '-f','lavfi','-i','sine=frequency=440:duration=4','-c:v','libx264','-threads','1',
                            '-pix_fmt','yuv420p','-c:a','aac','-shortest',str(source)],check=True,timeout=60)
            workspace=StudioWorkspace();server=create_server(port=0,workspace=workspace,library_directory=root/'library')
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with sync_playwright() as pw:
                    options={'headless':True,'args':['--no-sandbox']}
                    if os.environ.get('PAUSIO_CHROMIUM_EXECUTABLE'):options['executable_path']=os.environ['PAUSIO_CHROMIUM_EXECUTABLE']
                    browser=pw.chromium.launch(**options);page=browser.new_page(viewport={'width':1440,'height':900})
                    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    page.goto(f'http://127.0.0.1:{server.server_port}/library')
                    page.locator('#session-title').fill('Readiness');page.locator('#create-session button').click()
                    wait_until(page,"() => !document.querySelector('#session-content').hidden && !document.querySelector('#take-upload').disabled")
                    page.locator('#take-upload').set_input_files(str(source))
                    wait_until(page,"() => document.querySelectorAll('.library-take').length===1 && !document.querySelector('#take-upload').disabled",timeout=60000)
                    page.locator('#director-consent > summary').click()
                    page.locator('#variant-name').fill('bozza');page.locator('#create-variant').get_by_role('button', name='Crea', exact=True).click()
                    wait_until(page,"() => !document.querySelector('#project-actions').hidden && new URLSearchParams(location.search).get('variant')==='bozza'")
                    page.get_by_role('button',name='Guarda readiness-take.mp4').click()
                    # Clip 1: 0–2 s; clip 2: a 500 ms fragment (source 2.5–3.0 s) → output 2.0–2.5 s.
                    for start,end,count in [('0','2',1),('2.5','3',2)]:
                        wait_until(page,"() => !document.querySelector('#add-clip').disabled")
                        page.locator('#clip-start').fill(start);page.locator('#clip-end').fill(end);page.locator('#add-clip').click()
                        wait_until(page,f"() => document.querySelectorAll('.library-clip').length==={count} && !document.querySelector('#add-clip').disabled")

                    # Collapsed by default, next to the preview/approval flow, no new primary panel.
                    details=page.locator('#readiness-options')
                    self.assertFalse(details.evaluate('el => el.open'))
                    self.assertEqual(details.evaluate("el => el.closest('[data-workspace-group]').dataset.workspaceGroup"),'review')
                    self.assertIn('fotogrammi neri',page.locator('#readiness-panel').text_content())
                    page.locator('#readiness-options > summary').click()
                    self.assertIn('conferma finale',page.locator('.library-readiness-manual').inner_text().lower())
                    page.locator('#readiness-refresh').click()
                    wait_until(page,"() => document.querySelector('#readiness-status').textContent.includes('revisione')")
                    expected,panel=self.assert_matches_endpoint(page)
                    self.assertEqual(expected['render']['status'],'absent')
                    self.assertIn('Nessuna anteprima di questa versione',panel['text'])
                    self.assertIn(['clip_very_short','warning',2000,2500],panel['codes'])
                    for code in ('render_absent','loudness_unmeasured','black_frames_not_measured','listening_not_performed','final_approval_pending'):
                        self.assertIn(code,[c[0] for c in panel['codes']])
                    short=page.locator('#readiness-issues li[data-code="clip_very_short"]')
                    self.assertIn('Clip molto breve',short.inner_text())
                    self.assertIn('durata 0,50 s · soglia 0,60 s',short.inner_text())
                    self.assertIn('Ascolto non verificato',panel['text'])
                    # SP-01: no word timing exists for these cuts, so each stays "da verificare".
                    self.assertIn(['speech_edge_unverified','unknown',1500,2000],panel['codes'])
                    edge=page.locator('#readiness-issues li[data-code="speech_edge_unverified"]').first
                    self.assertIn('Taglio senza tempi parola',edge.inner_text())
                    self.assertIn('bordo fine clip',edge.inner_text())
                    self.assertIn('Fonte: nessun tempo parola',edge.inner_text())

                    # Without a current preview, the issue seeks the source take at the projected source time.
                    short.locator('button.library-readiness-issue').click()  # SP-05 adds 2/5/8 s range buttons
                    wait_until(page,"() => Math.abs(document.querySelector('#take-player').currentTime-2.5)<0.05")
                    self.assertEqual(page.locator('#timeline-track button.is-readiness-target').count(),1)
                    self.assertIn('2 ·',page.locator('#timeline-track button.is-readiness-target').inner_text())
                    self.assertIn('tempo sorgente',page.locator('#readiness-selection').inner_text())
                    page.locator('#timeline-track').screenshot(path=str(ARTIFACTS/'readiness-timeline-highlight-1440.png'))

                    for width,height in [(1440,900),(390,844),(320,700)]:
                        page.set_viewport_size({'width':width,'height':height})
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width+1)
                        overflow=page.evaluate("""() => [...document.querySelectorAll('#readiness-panel *')].filter(e=>{
                          const r=e.getBoundingClientRect();return r.width&&(r.right>innerWidth+1||r.left<-1);}).length""")
                        self.assertEqual(overflow,0,f'readiness overflow at {width}px')
                        details.screenshot(path=str(ARTIFACTS/f'readiness-absent-{width}.png'))
                    page.set_viewport_size({'width':1440,'height':900})

                    # Real FFmpeg preview: the open, already-requested panel refreshes by itself.
                    page.locator('#preview').click()
                    wait_until(page,"() => !document.querySelector('#rendered-preview').hidden",timeout=180000)
                    wait_until(page,"() => document.querySelector('#readiness-render').dataset.status==='current'",timeout=30000)
                    expected,panel=self.assert_matches_endpoint(page)
                    lufs=expected['measurements']['integrated_lufs']
                    self.assertIsNotNone(lufs)
                    self.assertEqual(expected['measurements']['measured_on'],'preview')
                    self.assertIn(it_number(lufs)+' LUFS',page.locator('#readiness-render').inner_text())
                    self.assertNotIn('render_absent',[c[0] for c in panel['codes']])
                    self.assertNotIn('loudness_unmeasured',[c[0] for c in panel['codes']])

                    # Keyboard activation seeks the rendered preview in edited-output time.
                    button=page.locator('#readiness-issues li[data-code="clip_very_short"] button.library-readiness-issue')
                    button.focus();page.keyboard.press('Enter')
                    self.assertIn('tempo del montaggio',page.locator('#readiness-selection').inner_text())
                    self.assertTrue(button.evaluate('el => document.activeElement===el'))
                    if page.evaluate("document.createElement('video').canPlayType('video/mp4; codecs=\"avc1.42E01E\"')"):
                        wait_until(page,"() => Math.abs(document.querySelector('#assembly-player').currentTime-2.0)<0.05",timeout=30000)
                    else:
                        print('H.264 not decodable in this Chromium; set PAUSIO_CHROMIUM_EXECUTABLE to verify preview seek.')
                    for width,height in [(1440,900),(390,844),(320,700)]:
                        page.set_viewport_size({'width':width,'height':height})
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width+1)
                        details.screenshot(path=str(ARTIFACTS/f'readiness-current-{width}.png'))
                        page.screenshot(path=str(ARTIFACTS/f'readiness-page-{width}.png'),full_page=False)
                    page.set_viewport_size({'width':1440,'height':900})

                    # A real trim through the clip row: new revision, the render becomes stale.
                    revision=expected['revision']
                    row=page.locator('.library-clip').nth(1)
                    row.get_by_label('Fine sorgente (s)').fill('3.4')
                    row.get_by_role('button',name='Salva trim').click()
                    wait_until(page,f"() => document.querySelector('#readiness-status').textContent.includes('revisione {revision+1}')",timeout=30000)
                    expected,panel=self.assert_matches_endpoint(page)
                    self.assertEqual(expected['render']['status'],'stale')
                    self.assertIn('versione precedente',page.locator('#readiness-render').inner_text())
                    self.assertNotIn('clip_very_short',[c[0] for c in panel['codes']])
                    self.assertIn('render_stale',[c[0] for c in panel['codes']])
                    self.assertEqual(page.locator('#timeline-track button.is-readiness-target').count(),0)
                    details.screenshot(path=str(ARTIFACTS/'readiness-stale-1440.png'))
                    self.assertEqual(errors,[])
                    browser.close()
            finally:
                server.shutdown();server.server_close();thread.join(timeout=2);workspace.close()


if __name__=='__main__':
    unittest.main()
