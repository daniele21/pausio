"""SP-05 visual QC through the real multi-take Studio UI.

A real take with an unintended black stretch at the cut, a real full preview,
the readiness panel's measured black-frame issue, its «go to issue» 2 s range
shortcut, the caption/effect range target and the contact sheet, on a live
loopback Studio (port 0, temporary library), measured at 1440/390/320 px.
"""
from __future__ import annotations
import os, subprocess, tempfile, threading, time, unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
from pausio.studio import StudioWorkspace, create_server

ARTIFACTS = Path(os.environ.get('PAUSIO_UI_ARTIFACTS', '/tmp/pausio-ui-audit'))
STATE = """async () => {
  const p=new URLSearchParams(location.search);
  return await (await fetch('/api/library/state?'+new URLSearchParams({session:p.get('session'),variant:p.get('variant')}),{headers:{'X-Pausio-Client':'studio'}})).json();
}"""
# Setup only (no dedicated transition form exists in this panel): the same
# typed command endpoint the Studio editors use.
DIP = """async () => {
  const q=new URLSearchParams(location.search);
  const s=await (await fetch('/api/library/state?'+new URLSearchParams({session:q.get('session'),variant:q.get('variant')}),{headers:{'X-Pausio-Client':'studio'}})).json();
  const [a,b]=s.project.clips;
  const r=await fetch('/api/library/command',{method:'POST',headers:{'X-Pausio-Client':'studio','Content-Type':'application/json'},
    body:JSON.stringify({session:q.get('session'),variant:q.get('variant'),revision:s.project.revision,type:'video.transition.add',
      payload:{transition:{id:'9'.repeat(32),left_segment_id:a.clip_id,right_segment_id:b.clip_id,kind:'dip_black',duration_ms:200}}})});
  return r.status;
}"""


def wait_until(page, predicate, timeout=30000):
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if page.evaluate(predicate):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"Timed out: {predicate}")


class VisualQCAudit(unittest.TestCase):
    def test_measured_black_go_to_issue_range_target_and_contact_sheet(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'qc-take.mp4'
            # 0–2 s moving, 2–3 s black, 3–5 s moving; the cut lands inside the black.
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=240x320:r=30:d=2',
                            '-f', 'lavfi', '-i', 'color=c=black:s=240x320:r=30:d=1',
                            '-f', 'lavfi', '-i', 'testsrc2=s=240x320:r=30:d=2',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=5',
                            '-filter_complex', '[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v]',
                            '-map', '[v]', '-map', '3:a', '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac',
                            '-shortest', str(source)], check=True, timeout=60)
            library = root / 'library'
            workspace = StudioWorkspace(); server = create_server(port=0, workspace=workspace, library_directory=library)
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            try:
                with sync_playwright() as pw:
                    options = {'headless': True, 'args': ['--no-sandbox']}
                    if os.environ.get('PAUSIO_CHROMIUM_EXECUTABLE'):
                        options['executable_path'] = os.environ['PAUSIO_CHROMIUM_EXECUTABLE']
                    browser = pw.chromium.launch(**options); page = browser.new_page(viewport={'width': 1440, 'height': 900})
                    errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
                    page.goto(f'http://127.0.0.1:{server.server_port}/library')
                    page.locator('#session-title').fill('Controllo visivo'); page.locator('#create-session button').click()
                    wait_until(page, "() => !document.querySelector('#session-content').hidden && !document.querySelector('#take-upload').disabled")
                    page.locator('#take-upload').set_input_files(str(source))
                    wait_until(page, "() => document.querySelectorAll('.library-take').length===1 && !document.querySelector('#take-upload').disabled", timeout=60000)
                    page.locator('#director-consent > summary').click()
                    page.locator('#variant-name').fill('bozza'); page.locator('#create-variant').get_by_role('button', name='Crea', exact=True).click()
                    wait_until(page, "() => !document.querySelector('#project-actions').hidden && new URLSearchParams(location.search).get('variant')==='bozza'")
                    page.get_by_role('button', name='Guarda qc-take.mp4').click()
                    for start, end, count in [('0', '2.5', 1), ('2.5', '5', 2)]:
                        wait_until(page, "() => !document.querySelector('#add-clip').disabled")
                        page.locator('#clip-start').fill(start); page.locator('#clip-end').fill(end); page.locator('#add-clip').click()
                        wait_until(page, f"() => document.querySelectorAll('.library-clip').length==={count} && !document.querySelector('#add-clip').disabled")
                    self.assertEqual(page.evaluate(DIP), 200)
                    wait_until(page, "async () => (await (" + STATE + ")()).project.video_transitions.length===1")
                    page.reload()
                    wait_until(page, "() => document.querySelectorAll('.library-clip').length===2")

                    # Contact sheet: collapsed in the review flow, disabled without a current preview.
                    contact = page.locator('#contact-options')
                    self.assertFalse(contact.evaluate('el => el.open'))
                    self.assertEqual(contact.evaluate("el => el.closest('[data-workspace-group]').dataset.workspaceGroup"), 'review')
                    page.locator('#contact-options > summary').click()
                    self.assertTrue(page.locator('#contact-make').is_disabled())
                    self.assertIn('Genera prima', page.locator('#contact-status').inner_text())

                    page.locator('#preview').click()
                    wait_until(page, "() => !document.querySelector('#rendered-preview').hidden && !document.querySelector('#contact-make').disabled", timeout=180000)

                    # Readiness: measured black frames outside the 200 ms dip, with a range shortcut.
                    page.locator('#readiness-options > summary').click()
                    page.locator('#readiness-refresh').click()
                    wait_until(page, "() => document.querySelectorAll('#readiness-issues li[data-code=black_frames]').length>0", timeout=30000)
                    rows = page.locator('#readiness-issues li[data-code=black_frames]')
                    first = rows.first
                    self.assertEqual(first.get_attribute('data-severity'), 'error')
                    start_ms, end_ms = int(first.get_attribute('data-start-ms')), int(first.get_attribute('data-end-ms'))
                    self.assertTrue(1900 <= start_ms < end_ms <= 3100, (start_ms, end_ms))
                    self.assertIn('difetto tecnico', first.inner_text())
                    self.assertIn('Fotogrammi neri', page.locator('#readiness-render').inner_text())
                    self.assertNotIn('non misurato', page.locator('#readiness-render dl').inner_text().split('Fotogrammi neri')[1].split('\n')[1])
                    first.locator('.library-readiness-range-button[data-duration-ms="2000"]').click()
                    wait_until(page, "() => document.querySelector('#range-options').open && !document.querySelector('#range-player').hidden", timeout=120000)
                    center = (start_ms + end_ms) // 2
                    state = page.evaluate(STATE)
                    window = state['project']['preview_ranges'][0]
                    self.assertEqual(window['duration_ms'], 2000)
                    self.assertLessEqual(abs(window['start_ms'] + 1000 - center), 100)
                    self.assertEqual(page.locator('#range-duration').input_value(), '2000')
                    self.assertIn(window['loudnorm'], ('not_applicable', 'linear', 'dynamic_fallback', 'unknown'))

                    # Go to effect: the dip transition at the 2.5 s cut.
                    options_text = page.locator('#range-target option').all_inner_texts()
                    self.assertIn('Transizione 1 · 0:02.500', options_text)
                    page.locator('#range-target').select_option(label='Transizione 1 · 0:02.500')
                    wait_until(page, "async () => (await (" + STATE + ")()).project.preview_ranges.some(r=>r.start_ms===1500&&r.duration_ms===2000)", timeout=120000)
                    self.assertEqual(page.locator('#range-center').input_value(), '2.5')

                    # Contact sheet: bounded thumbnails with reasons; a click seeks the preview.
                    page.locator('#contact-make').click()
                    wait_until(page, "() => document.querySelectorAll('#contact-grid img').length>0", timeout=60000)
                    count = page.locator('#contact-grid figure').count()
                    self.assertTrue(1 <= count <= 12)
                    captions = ' '.join(page.locator('#contact-grid figcaption').all_inner_texts())
                    for reason in ('Aggancio', 'Finale', 'Prima del taglio', 'Dopo il taglio', 'fotogrammi neri'):
                        self.assertIn(reason, captions)
                    wait_until(page, "() => [...document.querySelectorAll('#contact-grid img')].every(i=>i.complete&&i.naturalWidth>0&&i.naturalWidth<=270)")
                    page.locator('#contact-grid .library-contact-thumb').last.click()
                    self.assertIn('Anteprima renderizzata', page.locator('#contact-status').inner_text())

                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({'width': width, 'height': height})
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width + 1)
                        for panel in ('#readiness-panel', '#contact-panel', '#range-panel'):
                            overflow = page.evaluate(f"""() => [...document.querySelectorAll('{panel} *')].filter(e=>{{
                              const r=e.getBoundingClientRect();return r.width&&(r.right>innerWidth+1||r.left<-1);}}).length""")
                            self.assertEqual(overflow, 0, f'{panel} overflow at {width}px')
                        targets = page.evaluate("""() => [...document.querySelectorAll('.library-readiness-range-button, .library-contact-thumb')]
                          .filter(e=>e.offsetParent).map(e=>e.getBoundingClientRect().height)""")
                        self.assertTrue(all(h >= 32 for h in targets), targets)
                        contact.screenshot(path=str(ARTIFACTS / f'contact-sheet-{width}.png'))
                        first.screenshot(path=str(ARTIFACTS / f'readiness-black-issue-{width}.png'))
                    page.set_viewport_size({'width': 1440, 'height': 900})

                    # Any edit makes the sheet stale: cleared with an explicit message.
                    page.locator('#undo').click()
                    wait_until(page, "() => document.querySelectorAll('#contact-grid figure').length===0", timeout=30000)
                    self.assertIn('cambiato', page.locator('#contact-status').inner_text())
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close(); thread.join(timeout=2); workspace.close()


if __name__ == '__main__':
    unittest.main()
