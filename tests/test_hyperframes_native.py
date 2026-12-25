"""Required on reviewed exact-head Mac CI, never network provisioned by tests."""
import os
import sys
import signal
import subprocess
import tempfile
from pathlib import Path
import unittest
from pausio import hyperframes_templates as t, hyperframes_render as renderer
from test_hyperframes import demo

@unittest.skipUnless(os.environ.get("PAUSIO_REQUIRE_HYPERFRAMES")=="1",
                     "native gate is explicitly enabled on the provisioned Mac")
class NativeHyperFrames(unittest.TestCase):
    @staticmethod
    def _diagnostic(stage, code, stream, value):
        # Only synthetic catalog placeholders and sanitized subprocess env in
        # the private exact-head Mac CI. Never installed as a Studio/MCP logger.
        print(f"Native synthetic HyperFrames {stage} ({code}) {stream}:", file=sys.stderr)
        print(value.decode("utf-8", errors="replace"), file=sys.stderr)

    @staticmethod
    def _probe_chrome():
        # Diagnostic on synthetic content only, under the exact same network
        # seatbelt and Chrome sandbox. No production fallback or network test.
        _, _, node, browser, _ = renderer._runtime()
        with tempfile.TemporaryDirectory(prefix="pausio-hf-probe-", dir="/tmp") as work:
            folder = Path(work)
            home = folder / "home"
            home.mkdir(mode=0o700)
            env = {"HOME": str(home), "TMPDIR": str(folder), "PATH": os.pathsep.join((str(node.parent), "/opt/homebrew/bin", "/usr/bin", "/bin"))}
            args = [renderer.SANDBOX, "-p", renderer.PROFILE, str(browser),
                    "--headless", "--disable-background-networking", "--disable-gpu",
                    "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0",
                    f"--user-data-dir={folder / 'profile'}", "about:blank"]
            with tempfile.TemporaryFile(dir=folder) as stderr:
                proc = subprocess.Popen(args, env=env, cwd=folder, stdout=subprocess.DEVNULL,
                                        stderr=stderr, stdin=subprocess.DEVNULL, start_new_session=True)
                try:
                    proc.wait(timeout=5)
                    print(f"Synthetic seatbelt Chrome probe exited: {proc.returncode}", file=sys.stderr)
                except subprocess.TimeoutExpired:
                    print("Synthetic seatbelt Chrome probe remained running for 5 seconds", file=sys.stderr)
                finally:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait()
                stderr.seek(max(0, os.fstat(stderr.fileno()).st_size - 8192))
                print(stderr.read(8192).decode("utf-8", errors="replace"), file=sys.stderr)

    def test_all_six_native_templates(self):
        self.assertTrue(renderer.availability()["available"],renderer.availability())
        probe_attempted = False
        for spec in t.catalog()["templates"]:
            with self.subTest(template=spec["id"]):
                try:
                    with renderer.render_asset(demo(spec), _synthetic_diagnostic=self._diagnostic) as (path,result):
                        self.assertTrue(path.is_file())
                        self.assertEqual(result["renderer"],"hyperframes")
                        self.assertEqual(result["role"],spec["role"])
                        self.assertEqual(result["profile"],t.catalog()["profile"])
                        self.assertEqual(result["registry_revision"],t.catalog()["registry_revision"])
                        self.assertEqual(result["registry_components"],spec["registry_components"])
                except renderer.LibraryError:
                    if not probe_attempted:
                        probe_attempted = True
                        try:
                            self._probe_chrome()
                        except (OSError, subprocess.SubprocessError) as exc:
                            print(f"Synthetic Chrome probe failed: {type(exc).__name__}", file=sys.stderr)
                    raise
