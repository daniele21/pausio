#!/usr/bin/env python3
"""Measure range-preview latency against the full preview on ONE synthetic montage.

Local only: a loopback Studio on port 0 with a temporary library, synthetic
FFmpeg takes (no real footage), the same job API the UI and MCP use. Reports
wall-clock seconds from job request to `done` (poll interval 50 ms):

* full     - full preview render (540x960) incl. its audio measurement and the
             SP-05 black/freeze/silence pass;
* signal   - the SP-05 signal pass alone, re-run on the published preview;
* cold     - first range of a window (render);
* warm     - the same window again (fingerprint cache hit, no render);
* other    - a different window right after (new render, warm OS caches).

No speed claim is made by this script: it prints the numbers it measured.
Usage: PYTHONPATH=src python scripts/benchmark_range_latency.py [--seconds 60] [--runs 3]
"""
from __future__ import annotations

import argparse
import http.client
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote, urlencode


def take(path: Path, seconds: int, source: str, tone: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{source}=s=1080x1920:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency={tone}:beep_factor=4:sample_rate=48000:duration={seconds}",
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    str(path)], check=True, timeout=600)


class Client:
    def __init__(self, port):
        self.host = f"127.0.0.1:{port}"

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection(self.host, timeout=600)
        headers = {"X-Pausio-Client": "studio", **(headers or {})}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=body, headers=headers)
            r = conn.getresponse()
            raw = r.read()
            if r.status >= 300:
                raise RuntimeError(f"{path}: {r.status} {raw[:200]!r}")
            return json.loads(raw)
        finally:
            conn.close()

    def post(self, action, body):
        return self.req("POST", "/api/library/" + action, body)

    def state(self):
        return self.req("GET", "/api/library/state?" + urlencode({"session": "bench", "variant": "v"}))

    def command(self, p, kind, payload):
        return self.post("command", {"session": "bench", "variant": "v", "revision": p["revision"],
                                     "type": kind, "payload": payload})["project"]

    def timed_job(self, body):
        start = time.perf_counter()
        job = self.post("job", {"session": "bench", "variant": "v", **body})
        while job["status"] == "running":
            time.sleep(0.05)
            job = self.state()["job"]
        elapsed = time.perf_counter() - start
        if job["status"] != "done":
            raise RuntimeError(job)
        return elapsed, job


def build(client, root, seconds):
    a, b = root / "a.mp4", root / "b.mp4"
    take(a, seconds // 2 + 2, "testsrc2", 330)
    take(b, seconds // 2 + 2, "testsrc", 550)
    client.post("create", {"session": "bench", "title": "Bench"})
    client.post("variant", {"session": "bench", "variant": "v"})
    ids = []
    for path in (a, b):
        ids.append(client.req("POST", "/api/library/upload", path.read_bytes(),
                              {"Content-Type": "application/octet-stream", "X-Pausio-Session": "bench",
                               "X-Filename": quote(path.name)})["asset_id"])
    p = client.state()["project"]
    quarter = seconds * 1000 // 4
    for asset, start in ((ids[0], 0), (ids[1], 0), (ids[0], quarter), (ids[1], quarter)):
        p = client.command(p, "clip.add", {"asset_id": asset, "start_ms": start, "end_ms": start + quarter})
    p = client.command(p, "caption.sources.set", {"style": "social", "sources": [{"sha256": ids[0], "cues": [
        {"id": f"{i:032x}", "start_ms": i * 1500, "end_ms": i * 1500 + 1300, "text": f"Frase di prova {i}"}
        for i in range(1, quarter * 2 // 1500 - 1)]}]})
    first, second = p["clips"][:2]
    p = client.command(p, "video.transition.add", {"transition": {
        "id": "9" * 32, "left_segment_id": first["clip_id"], "right_segment_id": second["clip_id"],
        "kind": "dip_black", "duration_ms": 400}})
    from pausio.project_commands import default_multi_audio
    return client.command(p, "audio.master.configure", {**default_multi_audio(), "enabled": True})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--window-ms", type=int, default=5000)
    args = parser.parse_args()
    from pausio.studio import StudioWorkspace, create_server
    from pausio import montage_signal_qc
    rows = {k: [] for k in ("full", "signal", "cold", "warm", "other")}
    with tempfile.TemporaryDirectory(prefix="pausio-bench-") as tmp:
        root = Path(tmp)
        workspace = StudioWorkspace()
        server = create_server(port=0, workspace=workspace, library_directory=root / "library")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = Client(server.server_port)
            p = build(client, root, args.seconds)
            duration = p["duration_ms"]
            for run in range(args.runs):
                # Each run gets a fresh revision (gain toggle), so nothing is cached across runs.
                p = client.command(p, "clip.audio.gain", {"clip_id": p["clips"][0]["clip_id"], "gain_db": -(run % 2) - 1})
                rev = p["revision"]
                mid = duration // 2 - args.window_ms // 2
                t, job = client.timed_job({"kind": "range", "revision": rev, "start_ms": mid, "duration_ms": args.window_ms})
                rows["cold"].append(t)
                t, job = client.timed_job({"kind": "range", "revision": rev, "start_ms": mid, "duration_ms": args.window_ms})
                assert job["range"]["reused"], job
                rows["warm"].append(t)
                t, _ = client.timed_job({"kind": "range", "revision": rev, "start_ms": duration // 5,
                                         "duration_ms": args.window_ms})
                rows["other"].append(t)
                t, _ = client.timed_job({"kind": "preview", "revision": rev})
                rows["full"].append(t)
                with server.library_studio.library() as lib:
                    studio = server.library_studio
                    tape = studio._tape(lib, "bench", "v")
                    output = studio._artifact(lib, "bench", "v", tape, "preview")
                start = time.perf_counter()
                montage_signal_qc.measure(output, duration, True)
                rows["signal"].append(time.perf_counter() - start)
        finally:
            server.shutdown()
            server.server_close()
            workspace.close()
    report = {"montage_ms": duration, "window_ms": args.window_ms, "runs": args.runs,
              "machine": f"{platform.machine()} {platform.system()} {platform.release()}",
              "python": sys.version.split()[0],
              "median_s": {k: round(statistics.median(v), 3) for k, v in rows.items()},
              "all_s": {k: [round(x, 3) for x in v] for k, v in rows.items()}}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
