"""Shared harness for the v3 end-to-end tests (track H; test-only).

A live loopback Studio over a TEMPORARY private library (``library_directory``,
never the user's library), synthetic FFmpeg takes, a source-hash-bound
transcript cache injected through the library's own ``prepare_transcript``
(MLX patched out, like the other Studio tests) and the scripted Director of
``tests/fixtures/director_sim`` talking over the real MCP bridge.
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "tests" / "fixtures") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover - optional dependency
    expect = sync_playwright = None

from director_sim import DirectorSim  # noqa: E402  (test-only fixture)
from pausio import render_queue as rq  # noqa: E402
from pausio.local_mcp import StudioClient, call_tool  # noqa: E402
from pausio.media_library import MediaLibrary  # noqa: E402
from pausio.studio import StudioWorkspace, create_server  # noqa: E402

STUDIO_HTML = ROOT / "src" / "pausio" / "studio_static" / "workflow" / "studio.html"
HEADLESS_SHELL = Path.home() / "Library/Caches/ms-playwright/chromium_headless_shell-1194/chrome-mac/headless_shell"
VIEWPORTS = [(1440, 900), (1024, 768), (390, 844), (320, 700)]
UI_TIMEOUT_MS = 30_000

# Three synthetic takes: (seconds, tone Hz, words as (start_ms, end_ms, text)).
# Every take has a ≥ 400 ms pause between two sentences so the Director can
# propose a tighter rhythm from the real evidence.
TAKES = {
    "intro password.mp4": (6, 440, [(150, 600, "Ciao"), (700, 1300, "a tutti."), (2000, 2600, "Oggi"),
                                     (2700, 3300, "parliamo"), (3400, 3900, "di"), (4000, 4900, "password.")]),
    "esempio.mp4": (5, 660, [(120, 700, "Usare"), (800, 1300, "un"), (1400, 2100, "manager."),
                             (2800, 3300, "Risparmi"), (3400, 4300, "tempo.")]),
    "chiusura.mp4": (5, 880, [(200, 800, "Provalo"), (900, 1600, "oggi."), (2400, 3000, "Ti"),
                              (3100, 4200, "convincerà.")]),
}


def media_tools_missing() -> str | None:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return "FFmpeg/FFprobe not installed"
    return None


def chromium_options() -> dict:
    options: dict = {"headless": True, "args": ["--no-sandbox"]}
    if os.environ.get("PAUSIO_CHROMIUM_EXECUTABLE"):
        options["executable_path"] = os.environ["PAUSIO_CHROMIUM_EXECUTABLE"]
    elif HEADLESS_SHELL.is_file():
        options["executable_path"] = str(HEADLESS_SHELL)
    return options


def _browser_skip_reason() -> str | None:
    if sync_playwright is None:
        return "Playwright not installed"
    missing = media_tools_missing()
    if missing:
        return missing
    if not STUDIO_HTML.is_file():
        return "Studio v3 not built (cd studio_web && npm run build)"
    try:
        with sync_playwright() as pw:
            pw.chromium.launch(**chromium_options()).close()
    except Exception as exc:  # noqa: BLE001 - any launch failure means "skip"
        return f"Chromium unavailable: {str(exc).splitlines()[0][:160]}"
    return None


BROWSER_SKIP = _browser_skip_reason()


def make_video(path: Path, seconds: int, tone: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", f"testsrc2=s=360x640:r=24:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency={tone}:sample_rate=48000:duration={seconds}",
                    "-t", str(seconds), "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(path)], check=True, timeout=60)


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
                         check=True, capture_output=True, text=True, timeout=30).stdout
    return json.loads(out)


def real_asr() -> bool:
    if os.environ.get("PAUSIO_E2E_REAL_ASR") != "1":
        return False
    try:
        import mlx_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def artifacts_dir() -> Path:
    base = os.environ.get("PAUSIO_UI_ARTIFACTS")
    path = Path(base) / "v3" if base else Path(tempfile.gettempdir()) / "pausio-v3-e2e"
    path.mkdir(parents=True, exist_ok=True)
    return path


class LiveStudio(unittest.TestCase):
    """Loopback Studio + temporary library + scripted Director (per test)."""

    takes: dict[str, Path] = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls.media = tempfile.TemporaryDirectory()
        cls.takes = {}
        for name, (seconds, tone, _words) in TAKES.items():
            path = Path(cls.media.name) / name
            make_video(path, seconds, tone)
            cls.takes[name] = path
        cls.artifacts = artifacts_dir()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.media.cleanup()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.library = self.root / "library"  # TEMPORARY private library, never the user's
        self.workspace = StudioWorkspace()
        self.server = create_server(port=0, workspace=self.workspace, library_directory=self.library)
        self.studio = self.server.library_studio
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.client = StudioClient(self.port)
        self.director = DirectorSim(self.client, log=lambda m: print(f"[director] {m}", file=sys.stderr))

    def tearDown(self) -> None:
        queue = rq.queue_if_any(self.studio)
        if queue is not None:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and (queue.worker is not None or queue.queued):
                time.sleep(0.1)
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.workspace.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------ HTTP (author side, like Studio)

    def request(self, method: str, path: str, body=None) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        headers = {"Host": f"127.0.0.1:{self.port}", "X-Pausio-Client": "studio", "Origin": self.base}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        self.assertNotIn(str(self.root), raw.decode("utf-8", "replace"), "private path leaked")
        return response.status, json.loads(raw)

    def get(self, path: str) -> dict:
        status, body = self.request("GET", path)
        self.assertEqual(status, 200, body)
        return body

    def post(self, path: str, body: dict) -> dict:
        status, result = self.request("POST", path, body)
        self.assertEqual(status, 200, result)
        return result

    def tree(self, session: str) -> dict:
        return self.get(f"/api/v3/tree?session={session}")

    def node(self, session: str, node_id: str) -> dict:
        return next(n for n in self.tree(session)["nodes"] if n["node_id"] == node_id)

    def keep(self, session: str, node_id: str) -> None:
        version = self.node(session, node_id)["status_version"]
        self.post("/api/v3/status", {"session": session, "changes": [
            {"node_id": node_id, "status": "kept", "expected_status_version": version}]})

    def inject_transcripts(self, session: str) -> None:
        """Source-hash-bound ASR cache through the library's own prepare_transcript."""
        with MediaLibrary(self.library) as lib:
            for take in lib.list_media(session):
                words = TAKES[take["label"]][2]
                duration = take["metadata"]["duration_ms"]
                text = " ".join(w[2] for w in words)
                transcript = {"schema_version": 1, "source_duration_ms": duration, "provider": "pausio-local",
                              "backend": "mlx-whisper", "model": "mlx-community/whisper-large-v3-turbo",
                              "language": "it", "text": text,
                              "segments": [{"start_ms": words[0][0], "end_ms": words[-1][1], "text": text,
                                            "words": [{"start_ms": a, "end_ms": b, "text": t} for a, b, t in words]}],
                              "word_timestamps_available": True, "warnings": []}
                with (patch("pausio.media_library._check_local_runtime"),
                      patch("pausio.media_library._local_model_directory", return_value=self.root / "snapshot"),
                      patch("pausio.media_library.transcribe_video_local", return_value=transcript)):
                    lib.prepare_transcript(session, take["asset_id"])

    def seed_project(self, title: str = "Password manager") -> str:
        """Fast path for focused tests: project, takes, transcripts and the project grant
        exactly as Studio sends them (the full UI path is covered by the e2e flow)."""
        session = self.post("/api/v3/projects", {"title": title})["session"]
        ids = []
        for path in self.takes.values():
            with path.open("rb") as handle:
                ids.append(self.studio.import_stream(session, path.name, handle, path.stat().st_size)["asset_id"])
        self.inject_transcripts(session)
        self.post("/api/library/grant-session", {"session": session, "assets": ids, "text": True, "prepare": True,
                                                 "director": "full", "project": True})
        self.director.connect()
        return session

    def wait_until(self, predicate, timeout: float = 60.0, message: str = "condition", interval: float = 0.25):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = predicate()
            if last:
                return last
            time.sleep(interval)
        self.fail(f"timed out waiting for {message} (last={last!r})")

    def project_grant(self, session: str):
        sessions = call_tool("pausio_list_sessions", {}, self.client)["sessions"]
        mine = [s for s in sessions if s.get("project") and s["session"] == session]
        return mine[0] if mine else None
