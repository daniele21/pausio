import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pausio.local_mcp import MCPToolError, StudioClient
from pausio.service_discovery import NAME, discover, publish


class DiscoveryTest(unittest.TestCase):
    def test_dynamic_port_and_fixed_compatibility(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            client = StudioClient(None, data_dir=directory)
            with self.assertRaises(MCPToolError):
                _ = client._base
            path = publish(directory, 8767)
            self.assertEqual(discover(directory), 8767)
            self.assertEqual(client._base, 'http://127.0.0.1:8767')
            self.assertEqual(StudioClient(8765)._base, 'http://127.0.0.1:8765')
            publish(directory, 8768)
            self.assertEqual(client._base, 'http://127.0.0.1:8768')
            if os.name == 'posix':
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with patch('os.kill', side_effect=ProcessLookupError):
                    with self.assertRaises(MCPToolError):
                        _ = client._base

    def test_invalid_descriptor_never_falls_back(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = publish(directory, 8767)
            for change in ({'port': True}, {'port': 65536}, {'pid': -1}, {'url': 'https://example.com'}, {'version': 2}):
                path.write_text(json.dumps({'version': 1, 'pid': os.getpid(), 'port': 8767, **change}))
                with self.assertRaises(ValueError):
                    discover(directory)
            path.write_bytes(b'x' * 1025)
            with self.assertRaises(ValueError):
                discover(directory)
            if os.name == 'posix':
                path.unlink()
                other = directory / 'other'
                other.write_text('{}')
                path.symlink_to(other)
                with self.assertRaises(OSError):
                    discover(directory)

    def test_real_studio_publishes_actual_port_and_removes_descriptor(self):
        import socket
        import subprocess
        import sys
        import time
        import signal

        # Interrupt after a real request, when a request worker may still be
        # starting. Both operator signals must cleanly release discovery.
        for sig in (signal.SIGINT, signal.SIGTERM) * 5:
            with self.subTest(signal=sig), tempfile.TemporaryDirectory() as temp, socket.socket() as occupied:
                directory = Path(temp)
                occupied.bind(('127.0.0.1', 0))
                occupied.listen()
                port = occupied.getsockname()[1]
                if port == 65535:
                    continue
                child = subprocess.Popen([sys.executable, '-m', 'pausio', 'studio', '--data-dir', temp,
                                          '--library-dir', str(directory / 'library'),
                                          '--port', str(port), '--no-open'],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                try:
                    until = time.monotonic() + 10
                    while not (directory / NAME).exists() and child.poll() is None and time.monotonic() < until:
                        time.sleep(.05)
                    self.assertGreater(discover(directory), port)
                    from pausio.local_mcp import call_tool
                    client = StudioClient(None, data_dir=directory)
                    state = client.request('GET', '/api/state')
                    self.assertIsInstance(state, dict)
                    self.assertEqual(call_tool('pausio_list_sessions', {}, client), {'sessions': []})
                    child.send_signal(sig)
                    _, stderr = child.communicate(timeout=10)
                    self.assertEqual(child.returncode, 0, stderr.decode(errors='replace'))
                    self.assertNotIn(b'Semaphore released too many times', stderr)
                    self.assertFalse((directory / NAME).exists())
                finally:
                    if child.poll() is None:
                        child.kill()
                    child.communicate(timeout=5)
