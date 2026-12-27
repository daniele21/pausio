"""Range preview (#65) in the multi-take Studio, through the real UI.

Session, upload, clips, full preview, range render, playback/scrub, undo and a
real failing job all go through the browser and a live loopback Studio (port 0,
temporary library). The listed range is compared with the state endpoint.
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


def wait_until(page, predicate, timeout=30000):
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if page.evaluate(predicate):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"Timed out: {predicate}")


class RangePreviewAudit(unittest.TestCase):
    def test_go_to_time_render_range_play_scrub_undo_and_error(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'range-take.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=240x320:r=30:d=6',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6', '-c:v', 'libx264', '-threads', '1',
                            '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(source)], check=True, timeout=60)
            library = root / 'library'
            workspace = StudioWorkspace(); server = create_server(port=0, workspace=workspace, library_directory=library)
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            try:
                with sync_playwright() as pw:
                    options = {'headless': True, 'args': ['--no-sandbox', '--autoplay-policy=no-user-gesture-required']}
                    if os.environ.get('PAUSIO_CHROMIUM_EXECUTABLE'):
                        options['executable_path'] = os.environ['PAUSIO_CHROMIUM_EXECUTABLE']
                    browser = pw.chromium.launch(**options); page = browser.new_page(viewport={'width': 1440, 'height': 900})
                    errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
                    h264 = None
                    page.goto(f'http://127.0.0.1:{server.server_port}/library')
                    h264 = bool(page.evaluate("document.createElement('video').canPlayType('video/mp4; codecs=\"avc1.42E01E\"')"))
                    page.locator('#session-title').fill('Intervalli'); page.locator('#create-session button').click()
                    wait_until(page, "() => !document.querySelector('#session-content').hidden && !document.querySelector('#take-upload').disabled")
                    page.locator('#take-upload').set_input_files(str(source))
                    wait_until(page, "() => document.querySelectorAll('.library-take').length===1 && !document.querySelector('#take-upload').disabled", timeout=60000)
                    page.locator('#director-consent > summary').click()
                    page.locator('#variant-name').fill('bozza'); page.locator('#create-variant').get_by_role('button', name='Crea', exact=True).click()
                    wait_until(page, "() => !document.querySelector('#project-actions').hidden && new URLSearchParams(location.search).get('variant')==='bozza'")
                    page.get_by_role('button', name='Guarda range-take.mp4').click()
                    # Two KEEP clips with a cut at 2.5 s of edited output.
                    for start, end, count in [('0', '2.5', 1), ('3', '5.5', 2)]:
                        wait_until(page, "() => !document.querySelector('#add-clip').disabled")
                        page.locator('#clip-start').fill(start); page.locator('#clip-end').fill(end); page.locator('#add-clip').click()
                        wait_until(page, f"() => document.querySelectorAll('.library-clip').length==={count} && !document.querySelector('#add-clip').disabled")

                    # Collapsed in the review workspace, no new primary panel.
                    details = page.locator('#range-options')
                    self.assertFalse(details.evaluate('el => el.open'))
                    self.assertEqual(details.evaluate("el => el.closest('[data-workspace-group]').dataset.workspaceGroup"), 'review')
                    page.locator('#range-options > summary').click()
                    self.assertIn('Nessun intervallo', page.locator('#range-status').inner_text())
                    self.assertTrue(page.locator('#range-player').evaluate('el => el.hidden'))

                    # Client-side validation: a centre outside the montage never posts a job.
                    page.locator('#range-center').fill('9')
                    page.locator('#range-render').click()
                    self.assertIn('durata del montaggio', page.locator('#range-status').inner_text())
                    self.assertEqual(page.evaluate(STATE)['project']['preview_ranges'], [])

                    # Go to a time in the full preview and render 2 s around the playhead.
                    page.locator('#preview').click()
                    wait_until(page, "() => !document.querySelector('#rendered-preview').hidden", timeout=180000)
                    if h264:
                        page.evaluate("() => { const v=document.querySelector('#assembly-player'); v.currentTime=2.5; }")
                        wait_until(page, "() => Math.abs(document.querySelector('#assembly-player').currentTime-2.5)<0.05 && !document.querySelector('#range-from-player').disabled")
                        page.locator('#range-from-player').click()
                        self.assertEqual(page.locator('#range-center').input_value(), '2.5')
                    else:
                        print('H.264 not decodable in this Chromium; set PAUSIO_CHROMIUM_EXECUTABLE to verify playhead and playback.')
                        page.locator('#range-center').fill('2.5')
                    page.locator('#range-duration').select_option('2000')
                    page.locator('#range-render').click()
                    wait_until(page, "() => !document.querySelector('#range-player').hidden", timeout=120000)
                    state = page.evaluate(STATE)
                    ranges = state['project']['preview_ranges']
                    self.assertEqual([(r['start_ms'], r['duration_ms'], r['revision']) for r in ranges],
                                     [(1500, 2000, state['project']['revision'])])
                    self.assertIn('Intervallo 0:01.500 – 0:03.500', page.locator('#range-status').inner_text())
                    if h264:
                        self.assertIn('loudness non misurata', page.locator('#range-status').inner_text())
                    self.assertEqual(page.locator('#range-list button').count(), 1)
                    self.assertEqual(page.locator('#range-list button').get_attribute('aria-pressed'), 'true')
                    src = page.locator('#range-player').get_attribute('src')
                    self.assertIn('kind=range', src); self.assertIn('start_ms=1500', src)
                    if h264:
                        # Real playback and scrubbing of the 2 s rendered window.
                        wait_until(page, "() => document.querySelector('#range-player').readyState>=1", timeout=30000)
                        self.assertAlmostEqual(page.evaluate("document.querySelector('#range-player').duration"), 2.0, delta=0.1)
                        self.assertEqual(page.evaluate("document.querySelector('#range-player').videoWidth"), 540)
                        page.evaluate("() => { const v=document.querySelector('#range-player'); v.muted=true; return v.play(); }")
                        wait_until(page, "() => document.querySelector('#range-player').currentTime>0.3", timeout=30000)
                        page.evaluate("() => { const v=document.querySelector('#range-player'); v.pause(); v.currentTime=1.2; }")
                        wait_until(page, "() => { const v=document.querySelector('#range-player'); return !v.seeking && Math.abs(v.currentTime-1.2)<0.05 && v.readyState>=2; }")

                    # Same window again: served from the cache without a new render.
                    page.locator('#range-render').click()
                    wait_until(page, "() => document.querySelector('#range-status').textContent.includes('cache')")
                    self.assertEqual(page.evaluate(STATE)['job']['range']['reused'], True)

                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({'width': width, 'height': height})
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width + 1)
                        overflow = page.evaluate("""() => [...document.querySelectorAll('#range-panel *')].filter(e=>{
                          const r=e.getBoundingClientRect();return r.width&&(r.right>innerWidth+1||r.left<-1);}).length""")
                        self.assertEqual(overflow, 0, f'range overflow at {width}px')
                        details.screenshot(path=str(ARTIFACTS / f'range-ready-{width}.png'))
                    page.set_viewport_size({'width': 1440, 'height': 900})

                    # Undo invalidates: player unloaded, explicit message, old URL refused.
                    page.locator('#undo').click()
                    wait_until(page, "() => document.querySelector('#range-player').hidden && document.querySelectorAll('.library-clip').length===1", timeout=30000)
                    self.assertIn('versione precedente', page.locator('#range-status').inner_text())
                    self.assertEqual(page.locator('#range-list button').count(), 0)
                    self.assertEqual(page.evaluate(f"async () => (await fetch({src!r})).status"), 400)
                    details.screenshot(path=str(ARTIFACTS / 'range-stale-1440.png'))

                    # A real failing job: the original disappears from the private library.
                    page.locator('#redo').click()
                    wait_until(page, "() => document.querySelectorAll('.library-clip').length===2 && !document.querySelector('#range-render').disabled", timeout=30000)
                    originals = [p for p in library.rglob('*') if p.is_file() and p.suffix == '.mp4' and 'assemblies' not in p.parts and 'proxies' not in p.parts and 'derived' not in p.parts]
                    original = max(originals, key=lambda p: p.stat().st_size)
                    original.rename(original.with_name(original.name + '.moved'))
                    page.locator('#range-center').fill('4')
                    page.locator('#range-render').click()
                    wait_until(page, "() => document.querySelector('#range-status').textContent.includes('Originale mancante')", timeout=60000)
                    self.assertTrue(page.locator('#range-status').evaluate("el => el.classList.contains('is-error')"))
                    self.assertTrue(page.locator('#range-player').evaluate('el => el.hidden'))
                    details.screenshot(path=str(ARTIFACTS / 'range-error-1440.png'))
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                server.shutdown(); server.server_close(); thread.join(timeout=2); workspace.close()


if __name__ == '__main__':
    unittest.main()
