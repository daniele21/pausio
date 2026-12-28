"""Static routing and privacy contract for shared desktop/mobile Capture."""
from __future__ import annotations

import http.client
import json
import re
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlencode

from pausio.studio import StudioWorkspace, create_server


class MobileCaptureServerTests(unittest.TestCase):
    def setUp(self):
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.workspace.close()

    def fetch(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as response:
            return response.headers, response.read().decode("utf-8")

    def test_mobile_assets_and_security(self):
        for path, marker in [
            ("/capture", 'id="download-video"'),
            ("/capture.html", 'id="script-input"'),
            ("/capture.css", ".prompter-scroll"),
            ("/capture.js", "new MediaRecorder(input"),
        ]:
            with self.subTest(path=path):
                headers, content = self.fetch(path)
                self.assertIn(marker, content)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertIn("blob:", self.fetch("/capture")[0]["Content-Security-Policy"])

    def test_capture_is_local_only_and_studio_import_requires_explicit_action(self):
        _, script = self.fetch("/capture.js")
        self.assertNotIn("XMLHttpRequest",script)
        self.assertIn("URL.createObjectURL(output)",script)
        self.assertIn("recorder.start(1000)",script)
        self.assertIn("portraitStream=els.portrait.captureStream(30)",script)
        self.assertIn("new MediaStream([track,...stream.getAudioTracks()])",script)
        self.assertIn("els.framing.value===\"wide\"",script)
        self.assertIn("els.gobboSettings.open=true",script)
        self.assertIn("els.download.download = outputName",script)
        self.assertIn('const isLocalStudio = location.hostname === "127.0.0.1"',script)
        self.assertIn('if(!isLocalStudio||!output||mode!=="finished"||!projectsLoaded)return;',script)
        self.assertIn('if (!isLocalStudio) return;',script)
        self.assertIn('if (isLocalStudio) loadProjects();',script)
        self.assertIn('els.studioImport.hidden = next !== "finished" || !isLocalStudio;',script)
        self.assertIn('els.openStudio.addEventListener("click",importIntoStudio)',script)
        # v3: choose/create a project, upload with the library importer, open Girato.
        self.assertIn('fetch("/api/v3/projects"',script)
        self.assertIn('fetch("/api/library/upload"',script)
        self.assertIn('"X-Pausio-Session":session',script)
        self.assertIn('"Content-Type":"application/octet-stream"',script)
        self.assertIn('const STUDIO_HEADERS = {"X-Pausio-Client":"studio"};',script)
        self.assertIn('window.location.assign("/?project="+encodeURIComponent(session)+"&step=takes")',script)
        self.assertIn('body:output',script)
        # The legacy v10 single-video import and redirect to "/" are gone.
        self.assertNotIn('/api/import',script)
        self.assertNotIn('window.location.assign("/")',script)
        self.assertNotIn("fetch('https:",script)
        self.assertNotIn('fetch("https:',script)
        _, page = self.fetch("/capture")
        self.assertIn('id="studio-import" class="studio-import" hidden',page)
        self.assertIn('id="open-in-studio" type="button" class="button secondary" hidden disabled',page)
        # `/` is Studio v3: its Home links back to Capture.
        headers,index=self.fetch("/")
        self.assertIn('<div id="root"></div>',index)
        self.assertIn("no-store",headers["Cache-Control"])
        bundle=re.search(r'src="(/assets/studio-[A-Za-z0-9_-]+\.js)"',index).group(1)
        self.assertIn('href:"/capture"',self.fetch(bundle)[1])


def _make_video(path: Path) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=180x320:r=24:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "2",
                    "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-shortest", str(path)],
                   check=True, timeout=60)


class CaptureToV3ProjectTests(unittest.TestCase):
    """The exact requests capture.js makes against a real local Studio (private library)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.take = Path(self.tmp.name) / "take.mp4"
        _make_video(self.take)
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace,
                                    library_directory=Path(self.tmp.name) / "library")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.workspace.close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        sent = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        conn.request(method, path, body=body, headers=sent)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        return response.status, (json.loads(raw) if raw else None)

    def test_choose_or_create_project_then_upload_take(self):
        client = {"X-Pausio-Client": "studio"}
        status, listed = self.request("GET", "/api/v3/projects", headers=client)
        self.assertEqual((status, listed), (200, {"projects": []}))
        title = json.dumps({"title": "Registrazione capture"})
        status, error = self.request("POST", "/api/v3/projects", title,
                                     {**client, "Content-Type": "application/json"})
        self.assertEqual(status, 403, "creating a project requires the exact Studio Origin")
        status, error = self.request("POST", "/api/v3/projects", title,
                                     {**client, "Content-Type": "application/json", "Origin": "http://evil.test"})
        self.assertNotEqual(status, 200)
        status, project = self.request("POST", "/api/v3/projects", title,
                                       {**client, "Content-Type": "application/json", "Origin": self.origin})
        self.assertEqual(status, 200, project)
        session = project["session"]
        data = self.take.read_bytes()
        upload = {**client, "Content-Type": "application/octet-stream", "Origin": self.origin,
                  "X-Pausio-Session": session, "X-Filename": quote("pausio-take-2026.mp4"),
                  "Content-Length": str(len(data))}
        status, _ = self.request("POST", "/api/library/upload", data,
                                 {**upload, "Origin": "http://evil.test"})
        self.assertNotEqual(status, 200)
        status, result = self.request("POST", "/api/library/upload", data, upload)
        self.assertEqual(status, 200, result)
        status, tree = self.request("GET", "/api/v3/tree?" + urlencode({"session": session}), headers=client)
        self.assertEqual(status, 200, tree)
        self.assertEqual([t["label"] for t in tree["takes"]], ["pausio-take-2026.mp4"])
        status, listed = self.request("GET", "/api/v3/projects", headers=client)
        self.assertEqual([(p["session"], p["takes"]) for p in listed["projects"]], [(session, 1)])
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", f"/?project={session}&step=takes", headers={"Host": f"127.0.0.1:{self.port}"})
        page = conn.getresponse()
        page.read()
        conn.close()
        self.assertEqual(page.status, 200)
