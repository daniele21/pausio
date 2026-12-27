"""SP-06 «Confronta bozze» in the multi-take Studio, through the real UI.

Session, upload, clips, preview render, undo/redo and the go-back choice all
go through the browser and the live loopback Studio (port 0, temporary
library). The panel is compared with the montage-compare endpoint JSON (the
same service as pausio_compare_montage_drafts) for the same references.
"""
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


API="""async ([action, extra]) => {
  const p=new URLSearchParams(location.search), scope={session:p.get('session'),variant:p.get('variant')};
  const state=await (await fetch('/api/library/state?'+new URLSearchParams(scope),{headers:{'X-Pausio-Client':'studio'}})).json();
  const body=action==='montage-experiments'?scope:{...scope,revision:state.project.revision,...extra};
  const r=await fetch('/api/library/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Pausio-Client':'studio'},body:JSON.stringify(body)});
  return await r.json();
}"""
REFS="""() => { const r=v=>{const [i,d]=v.split(':');return {history_index:Number(i),digest:d};};
  return {baseline:r(document.querySelector('#compare-baseline').value),candidate:r(document.querySelector('#compare-candidate').value)}; }"""
PANEL="""() => ({
  deltas:Object.fromEntries([...document.querySelectorAll('#compare-deltas li[data-delta]')].map(li=>[li.dataset.delta,JSON.parse(li.dataset.value)])),
  sides:[...document.querySelectorAll('.library-compare-side')].map(s=>[s.dataset.side,Number(s.dataset.historyIndex),s.dataset.position,s.querySelector('.library-compare-loudness').dataset.evidence]),
  instants:[...document.querySelectorAll('.library-compare-instant')].map(b=>Number(b.dataset.sourceMs)),
  text:document.querySelector('#compare-panel').innerText,
})"""


class ComparePanelAudit(unittest.TestCase):
    def assert_matches_endpoint(self, page):
        refs=page.evaluate(REFS)
        expected=page.evaluate(API,['montage-compare',refs])
        panel=page.evaluate(PANEL)
        d=expected['deltas']
        self.assertFalse(expected['text_included'])
        self.assertEqual(panel['deltas'],{
            'duration_ms':d['duration_ms'],**{'clips.'+k:d['clips'][k]['count'] for k in ('added','removed','changed','moved')},
            'joins.count':d['joins']['count'],'joins.added':d['joins']['added_output_ms'],'joins.removed':d['joins']['removed'],
            'joins.words':d['joins']['new_boundaries_inside_words']['status'],'captions.cue_count':d['captions']['cue_count'],
            'captions.cue_overlaps':d['captions']['cue_overlaps'],'issues':d['issues'],'loudness':d['loudness']['status']})
        evidence=lambda s:'measured_report' if s['render']['status']=='measured_report' else s['loudness']['status']
        self.assertEqual(panel['sides'],[[k,expected[k]['history_index'],expected[k]['position'],evidence(expected[k])]
                                         for k in ('baseline','candidate')])
        self.assertEqual(panel['instants'],[m['source_ms'] for m in expected['matched_frames']['matches']])
        self.assertEqual(page.locator('#compare-result').get_attribute('data-revision'),str(expected['revision']))
        return expected, panel

    def layout(self, page, details, name):
        for width,height in [(1440,900),(390,844),(320,700)]:
            page.set_viewport_size({'width':width,'height':height})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width+1)
            overflow=page.evaluate("""() => [...document.querySelectorAll('#compare-panel *')].filter(e=>{
              const r=e.getBoundingClientRect();return r.width&&(r.right>innerWidth+1||r.left<-1);}).length""")
            self.assertEqual(overflow,0,f'compare overflow at {width}px')
            details.screenshot(path=str(ARTIFACTS/f'compare-{name}-{width}.png'))
        page.set_viewport_size({'width':1440,'height':900})

    def test_compare_panel_deltas_go_back_with_confirmation_undo_and_stale_history(self):
        ARTIFACTS.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/'compare-take.mp4'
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
                    page.locator('#session-title').fill('Confronto');page.locator('#create-session button').click()
                    wait_until(page,"() => !document.querySelector('#session-content').hidden && !document.querySelector('#take-upload').disabled")
                    page.locator('#take-upload').set_input_files(str(source))
                    wait_until(page,"() => document.querySelectorAll('.library-take').length===1 && !document.querySelector('#take-upload').disabled",timeout=60000)
                    page.locator('#director-consent > summary').click()
                    page.locator('#variant-name').fill('bozza');page.locator('#create-variant').get_by_role('button', name='Crea', exact=True).click()
                    wait_until(page,"() => !document.querySelector('#project-actions').hidden && new URLSearchParams(location.search).get('variant')==='bozza'")
                    page.get_by_role('button',name='Guarda compare-take.mp4').click()
                    def add(start,end,count):
                        wait_until(page,"() => !document.querySelector('#add-clip').disabled")
                        page.locator('#clip-start').fill(start);page.locator('#clip-end').fill(end);page.locator('#add-clip').click()
                        wait_until(page,f"() => document.querySelectorAll('.library-clip').length==={count} && !document.querySelector('#add-clip').disabled")
                    # X=0–1 s, Y=2–3 s: X,Y,X then X,Y,X,Y repeats the X→Y join at 3.000.
                    for i,(start,end) in enumerate([('0','1'),('2','3'),('0','1'),('2','3')]):
                        add(start,end,i+1)

                    details=page.locator('#compare-options')
                    self.assertFalse(details.evaluate('el => el.open'))
                    self.assertEqual(details.evaluate("el => el.closest('[data-workspace-group]').dataset.workspaceGroup"),'review')
                    page.locator('#compare-options > summary').click()
                    wait_until(page,"() => document.querySelector('#compare-baseline').value.startsWith('3:') && document.querySelector('#compare-candidate').value.startsWith('4:')")
                    self.assertIn('(attiva)',page.locator('#compare-candidate option:checked').inner_text())
                    page.locator('#compare-run').click()
                    wait_until(page,"() => document.querySelector('#compare-result').dataset.revision")
                    expected,panel=self.assert_matches_endpoint(page)
                    self.assertEqual(panel['deltas']['joins.added'],[3000])  # the repeated join, at its own time
                    self.assertIn('0:03.000',page.locator('#compare-deltas li[data-delta="joins.added"]').inner_text())
                    self.assertIn('ripetuti',panel['text'])
                    self.assertEqual(panel['deltas']['duration_ms'],1000)
                    self.assertEqual([s[3] for s in panel['sides']],['unknown','unknown'])
                    self.assertIn('nessuna anteprima misurata di questa bozza esatta',panel['text'])
                    self.assertNotIn('Torna a questa bozza',page.locator('.library-compare-side[data-side=candidate]').inner_text())

                    # No current preview: a matched instant opens the source take and explains why.
                    hit=expected['matched_frames']['matches'][0]
                    page.locator('.library-compare-instant').first.click()
                    wait_until(page,f"() => Math.abs(document.querySelector('#take-player').currentTime-{hit['source_ms']/1000})<0.05")
                    self.assertIn('nessuna immagine delle bozze storiche',page.locator('#compare-selection').inner_text())
                    self.layout(page,details,'unrendered')

                    # Real FFmpeg preview of the active draft: its loudness is measured; the past one stays unknown.
                    page.locator('#preview').click()
                    wait_until(page,"() => !document.querySelector('#rendered-preview').hidden",timeout=180000)
                    page.locator('#compare-run').click()
                    wait_until(page,"() => document.querySelector('.library-compare-side[data-side=candidate] .library-compare-loudness')?.dataset.evidence==='measured'")
                    expected,panel=self.assert_matches_endpoint(page)
                    self.assertEqual(expected['candidate']['render']['status'],'current')
                    self.assertTrue(expected['matched_frames']['fetch']['edited_output']['candidate'])
                    self.assertIn('LUFS',page.locator('.library-compare-side[data-side=candidate]').inner_text())
                    page.locator('.library-compare-instant').last.click()
                    self.assertIn('La bozza di partenza è storica',page.locator('#compare-selection').inner_text())
                    self.assertIn('nessuna immagine conservata',page.locator('#compare-selection').inner_text())

                    # «Torna a questa bozza»: cancelled confirmation changes nothing.
                    revision=expected['revision']
                    page.locator('#compare-variable').select_option('clip_selection')
                    go_back=page.locator('.library-compare-side[data-side=baseline] .library-compare-goto')
                    messages=[]
                    page.once('dialog',lambda d:(messages.append(d.message),d.dismiss()))
                    go_back.click()
                    page.wait_for_timeout(300)
                    self.assertIn('Annulla',messages[0]);self.assertIn('Nessuna conferma finale né export',messages[0])
                    self.assertEqual(page.evaluate(API,['montage-experiments',{}])['revision'],revision)
                    self.assertEqual(page.locator('.library-clip').count(),4)
                    # Accepted: one atomic undo batch, re-compared, logged as reverted.
                    page.once('dialog',lambda d:d.accept())
                    go_back.click()
                    wait_until(page,"() => document.querySelectorAll('.library-clip').length===3 && document.querySelector('.library-compare-side[data-side=candidate]')?.dataset.position==='redo_tail'")
                    wait_until(page,"() => document.querySelector('#compare-log li[data-verdict=reverted]')")
                    log=page.evaluate(API,['montage-experiments',{}])
                    self.assertEqual((log['count'],log['entries'][0]['verdict'],log['entries'][0]['variable']),(1,'reverted','clip_selection'))
                    self.assertEqual(log['entries'][0]['active_after']['history_index'],3)
                    self.assertFalse(page.locator('#redo').is_disabled())
                    self.assert_matches_endpoint(page)
                    self.layout(page,details,'reverted')

                    # The choice is reversible with the normal ↷ Ripeti.
                    page.locator('#redo').click()
                    wait_until(page,"() => document.querySelectorAll('.library-clip').length===4 && !document.querySelector('#compare-run').disabled")
                    wait_until(page,"() => document.querySelector('#compare-candidate option:checked')?.textContent.includes('(attiva)')")
                    page.locator('#compare-run').click()
                    wait_until(page,"() => document.querySelector('.library-compare-side[data-side=candidate]')?.dataset.position==='active'")
                    self.assert_matches_endpoint(page)

                    # «Mantieni» only writes the private log entry; nothing else moves.
                    revision=page.evaluate(API,['montage-experiments',{}])['revision']
                    page.locator('#compare-variable').select_option('clip_order')
                    page.locator('#compare-note').fill('ritmo migliore')
                    page.locator('#compare-keep').click()
                    wait_until(page,"() => document.querySelector('#compare-log li[data-verdict=kept]')")
                    self.assertIn('ritmo migliore',page.locator('#compare-log').inner_text())
                    log=page.evaluate(API,['montage-experiments',{}])
                    self.assertEqual((log['revision'],log['count'],log['entries'][0]['note']),(revision,2,'ritmo migliore'))
                    self.assertEqual(page.locator('.library-clip').count(),4)
                    self.layout(page,details,'kept')

                    # Undo + new edit truncates #4: the stale selection is reset with an explanation.
                    old=page.evaluate("() => document.querySelector('#compare-candidate').value")
                    page.locator('#undo').click()
                    wait_until(page,"() => document.querySelectorAll('.library-clip').length===3")
                    page.locator('#monitor-tab-source').click()
                    add('3','3.5',4)
                    wait_until(page,"() => document.querySelector('#compare-status').textContent.includes('non è più nella cronologia')")
                    values=page.evaluate("() => [...document.querySelectorAll('#compare-candidate option')].map(o=>o.value)")
                    self.assertNotIn(old,values)
                    self.assertTrue(page.evaluate("() => document.querySelector('#compare-candidate').value.startsWith('4:')"))
                    self.assertFalse(page.locator('#compare-result').evaluate('el => !!el.dataset.revision'))
                    details.screenshot(path=str(ARTIFACTS/'compare-stale-1440.png'))
                    self.assertEqual(errors,[])
                    browser.close()
            finally:
                server.shutdown();server.server_close();thread.join(timeout=2);workspace.close()


if __name__=='__main__':
    unittest.main()
