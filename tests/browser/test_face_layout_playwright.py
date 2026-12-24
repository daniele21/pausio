"""W2-C face-aware layout through the real multi-take Studio UI.

A synthetic take with a drawn face the local OpenCV Haar cascade detects:
«Rileva volto» in the take preparation area runs the real face-track batch,
the readiness panel reports the card covering the face, the overlay toggle
draws the output-time face and mouth/chin boxes over the rendered preview and
the caption placement suggestion is applied by an explicit click (undoable
caption.configure). Live loopback Studio (port 0, temporary library), measured
at 1440/390/320 px. Skipped without OpenCV.
"""
from __future__ import annotations
import os, subprocess, tempfile, threading, time, unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
from pausio.studio import StudioWorkspace, create_server

try:
    import cv2
    import numpy as np
except ImportError:  # optional 'face' extra
    cv2 = None

ARTIFACTS = Path(os.environ.get('PAUSIO_UI_ARTIFACTS', '/tmp/pausio-ui-audit'))
STATE = """async () => {
  const p=new URLSearchParams(location.search);
  return await (await fetch('/api/library/state?'+new URLSearchParams({session:p.get('session'),variant:p.get('variant')}),{headers:{'X-Pausio-Client':'studio'}})).json();
}"""
# Setup only: the same typed command endpoint every Studio editor uses.
SETUP = """async () => {
  const q=new URLSearchParams(location.search), h={'X-Pausio-Client':'studio','Content-Type':'application/json'};
  const state=async()=>await (await fetch('/api/library/state?'+new URLSearchParams({session:q.get('session'),variant:q.get('variant')}),{headers:{'X-Pausio-Client':'studio'}})).json();
  const send=async(type,payload)=>{const s=await state();return (await fetch('/api/library/command',{method:'POST',headers:h,
    body:JSON.stringify({session:q.get('session'),variant:q.get('variant'),revision:s.project.revision,type,payload})})).status;};
  const s=await state(), clip=s.project.clips[0];
  const a=await send('caption.sources.set',{style:'social',sources:[{sha256:clip.source.sha256,cues:[{id:'c'.repeat(32),start_ms:0,end_ms:2400,text:'Ciao a tutti'}]}]});
  const b=await send('graphic.overlay.add',{graphic:{id:'9'.repeat(32),segment_id:clip.clip_id,start_ms:200,end_ms:2200,text:'Titolo',
    kind:'headline',animation:'fade',x_pct:50,y_pct:35,font_size:64,color:'#FFFFFF'}});
  return [a,b];
}"""


def wait_until(page, predicate, timeout=30000):
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if page.evaluate(predicate):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"Timed out: {predicate}")


def face_take(root: Path) -> Path:
    img = np.full((640, 360, 3), (90, 110, 90), np.uint8)
    cx, cy, s = 180, 224, 140
    cv2.ellipse(img, (cx, cy), (int(s * .5), int(s * .66)), 0, 0, 360, (170, 190, 225), -1)
    ey = cy - int(s * .12)
    for dx in (-1, 1):
        ex = cx + dx * int(s * .2)
        cv2.ellipse(img, (ex, ey - int(s * .1)), (int(s * .13), int(s * .03)), 0, 0, 360, (40, 40, 60), -1)
        cv2.ellipse(img, (ex, ey), (int(s * .1), int(s * .05)), 0, 0, 360, (255, 255, 255), -1)
        cv2.circle(img, (ex, ey), int(s * .045), (30, 30, 30), -1)
    cv2.line(img, (cx, ey + int(s * .05)), (cx - int(s * .04), cy + int(s * .15)), (120, 140, 175), 3)
    cv2.ellipse(img, (cx, cy + int(s * .32)), (int(s * .18), int(s * .05)), 0, 0, 360, (60, 60, 150), -1)
    png, out = root / 'face.png', root / 'volto.mp4'
    cv2.imwrite(str(png), img)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-i', str(png), '-f', 'lavfi', '-i',
                    'sine=frequency=440:duration=3', '-t', '3', '-r', '30', '-c:v', 'libx264', '-threads', '1',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(out)], check=True, timeout=60)
    return out


@unittest.skipUnless(cv2 is not None, 'OpenCV (face extra) required')
class FaceLayoutAudit(unittest.TestCase):
    def test_detect_face_overlay_and_caption_suggestion(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = face_take(root)
            workspace = StudioWorkspace(); server = create_server(port=0, workspace=workspace, library_directory=root / 'library')
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            try:
                with sync_playwright() as pw:
                    options = {'headless': True, 'args': ['--no-sandbox']}
                    if os.environ.get('PAUSIO_CHROMIUM_EXECUTABLE'):
                        options['executable_path'] = os.environ['PAUSIO_CHROMIUM_EXECUTABLE']
                    browser = pw.chromium.launch(**options); page = browser.new_page(viewport={'width': 1440, 'height': 900})
                    errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('dialog', lambda d: d.accept())
                    page.goto(f'http://127.0.0.1:{server.server_port}/library')
                    page.locator('#session-title').fill('Volto'); page.locator('#create-session button').click()
                    wait_until(page, "() => !document.querySelector('#session-content').hidden && !document.querySelector('#take-upload').disabled")
                    page.locator('#take-upload').set_input_files(str(source))
                    wait_until(page, "() => document.querySelectorAll('.library-take').length===1 && !document.querySelector('#take-upload').disabled", timeout=60000)

                    # Prepare area: collapsed, explains privacy, detects on demand.
                    face = page.locator('#face-options')
                    self.assertFalse(face.evaluate('el => el.open'))
                    page.locator('#face-options > summary').click()
                    self.assertIn('mai immagini', page.locator('#face-panel').inner_text())
                    self.assertIn('Volto non rilevato', page.locator('#face-takes').inner_text())
                    self.assertTrue(page.locator('#face-overlay-toggle').is_disabled())  # no montage yet
                    page.locator('#face-detect').click()
                    wait_until(page, "() => /copertura/.test(document.querySelector('#face-takes').innerText)", timeout=90000)
                    self.assertTrue(page.locator('#face-detect').is_disabled())  # nothing left to detect
                    state = page.evaluate("async () => await (await fetch('/api/library/state?'+new URLSearchParams({session:new URLSearchParams(location.search).get('session')}),{headers:{'X-Pausio-Client':'studio'}})).json()")
                    derived = [d for d in state['takes'][0]['derived'] if d['kind'] == 'face-track']
                    self.assertEqual(len(derived), 1)
                    self.assertGreater(derived[0]['metadata']['summary']['coverage_pct'], 80)

                    page.locator('#director-consent > summary').click()
                    page.locator('#variant-name').fill('bozza'); page.locator('#create-variant button').click()
                    wait_until(page, "() => !document.querySelector('#project-actions').hidden && new URLSearchParams(location.search).get('variant')==='bozza'")
                    page.get_by_role('button', name='Guarda volto.mp4').click()
                    wait_until(page, "() => !document.querySelector('#add-clip').disabled")
                    page.locator('#clip-start').fill('0'); page.locator('#clip-end').fill('2.5'); page.locator('#add-clip').click()
                    wait_until(page, "() => document.querySelectorAll('.library-clip').length===1 && !document.querySelector('#add-clip').disabled")
                    self.assertEqual(page.evaluate(SETUP), [200, 200])
                    page.reload()
                    wait_until(page, "() => document.querySelectorAll('.library-clip').length===1")

                    # Readiness flags the card over the face.
                    page.locator('#readiness-options > summary').click()
                    page.locator('#readiness-refresh').click()
                    wait_until(page, "() => document.querySelectorAll('#readiness-issues li[data-code=layout_face_overlap]').length>0", timeout=30000)
                    issue = page.locator('#readiness-issues li[data-code=layout_face_overlap]').first
                    self.assertIn('Copre il volto', issue.inner_text())

                    page.locator('#preview').click()
                    wait_until(page, "() => !document.querySelector('#rendered-preview').hidden", timeout=180000)
                    if not page.locator('#face-options').evaluate('el => el.open'):
                        page.locator('#face-options > summary').click()
                    page.locator('#face-overlay-toggle').check()
                    wait_until(page, "() => /Volto visibile/.test(document.querySelector('#face-status').innerText)", timeout=30000)
                    self.assertIn('elementi sul volto', page.locator('#face-status').inner_text())
                    page.evaluate("() => {const v=document.querySelector('#assembly-player');v.currentTime=1.0;}")
                    wait_until(page, "() => !document.querySelector('#face-overlay').hidden && document.querySelector('#face-overlay').dataset.active==='true'", timeout=30000)
                    video = page.locator('#assembly-player').bounding_box()
                    box = page.locator('#face-overlay .library-face-box[data-region=face]').bounding_box()
                    mouth = page.locator('#face-overlay .library-face-box[data-region=mouth_chin]').bounding_box()
                    self.assertTrue(video['x'] <= box['x'] and box['x'] + box['width'] <= video['x'] + video['width'] + 1)
                    # Drawn face centred at 35 % of the frame height.
                    centre = (box['y'] + box['height'] / 2 - video['y']) / video['height']
                    self.assertTrue(0.25 < centre < 0.5, centre)
                    self.assertGreater(mouth['y'], box['y'])
                    page.locator('#assembly-player').screenshot(path=str(ARTIFACTS / 'face-overlay-1440.png'))

                    # Suggestion: explicit, undoable caption.configure into the 60–66 % band.
                    self.assertIn('Posizione sottotitoli suggerita', page.locator('#face-suggestion').inner_text())
                    page.locator('#face-apply-caption').click()
                    wait_until(page, "async () => {const c=(await (" + STATE + ")()).project.caption_config;return c&&c.y_pct>=60&&c.y_pct<=66;}", timeout=30000)

                    for width, height in [(1440, 900), (390, 844), (320, 700)]:
                        page.set_viewport_size({'width': width, 'height': height})
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width + 1)
                        overflow = page.evaluate("""() => [...document.querySelectorAll('#face-panel *')].filter(e=>{
                          const r=e.getBoundingClientRect();return r.width&&(r.right>innerWidth+1||r.left<-1);}).length""")
                        self.assertEqual(overflow, 0, f'face panel overflow at {width}px')
                        face.screenshot(path=str(ARTIFACTS / f'face-panel-{width}.png'))
                    self.assertEqual(errors, [])
                    browser.close()
            finally:
                if server.library_studio.worker:
                    server.library_studio.worker.join(timeout=60)
                server.shutdown(); server.server_close(); thread.join(timeout=2); workspace.close()


if __name__ == '__main__':
    unittest.main()
