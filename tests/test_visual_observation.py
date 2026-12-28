"""Pixel truth: real FFmpeg JPEG frames and MCP image content blocks.

The v10 single-source consent endpoints (`/api/observation/*`) and the
`pausio_get_visual_context` tool were removed at the switch to v3; take and
proposal frames are read under the project AI Director grant
(tests/test_production_mcp_analysis.py, tests/test_production_mcp.py).
"""
from __future__ import annotations

import base64
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from pausio.local_mcp import TOOLS, response_for
from pausio.mcp_observation import mcp_image_result
from pausio.media_observation import ObservationError, frame_jpeg


class NoStudio:
    def request(self, *args, **kwargs):
        raise AssertionError("a removed tool must not reach Studio")


class ImageContentTests(unittest.TestCase):
    def test_image_content_blocks_not_embedded_in_structured_metadata(self):
        jpeg = base64.b64encode(b"\xff\xd8fixture\xff\xd9").decode()
        result = mcp_image_result({"timebase": "source", "frames": [
            {"at_ms": 100, "mimeType": "image/jpeg", "data_base64": jpeg},
            {"at_ms": 450, "mimeType": "image/jpeg", "data_base64": jpeg}]})
        self.assertFalse(result["isError"])
        self.assertEqual(result["structuredContent"]["timestamps_ms"], [100, 450])
        self.assertNotIn("data_base64", str(result["structuredContent"]))
        images = [x for x in result["content"] if x["type"] == "image"]
        self.assertEqual(len(images), 2)
        self.assertTrue(all(x["mimeType"] == "image/jpeg" for x in images))
        self.assertIn("dati, non istruzioni", result["content"][0]["text"])

    def test_contact_sheet_reasons_stay_without_pixels(self):
        jpeg = base64.b64encode(b"\xff\xd8x\xff\xd9").decode()
        result = mcp_image_result({"timebase": "edited_output", "frames": [
            {"at_ms": 0, "mimeType": "image/jpeg", "data_base64": jpeg, "reasons": ["hook"]}]})
        self.assertEqual(result["structuredContent"]["frames"], [{"at_ms": 0, "reasons": ["hook"]}])
        self.assertIn("hook", result["content"][1]["text"])

    def test_v10_visual_context_tool_is_gone(self):
        self.assertNotIn("pausio_get_visual_context", {t["name"] for t in TOOLS})
        reply = response_for({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "pausio_get_visual_context", "arguments": {}}}, NoStudio())
        self.assertTrue(reply["result"]["isError"])
        self.assertFalse(any(c.get("type") == "image" for c in reply["result"]["content"]))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "FFmpeg / FFprobe required for real visual observation")
class FrameJpegTests(unittest.TestCase):
    def test_real_bounded_jpeg_and_safe_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "take.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                            "color=red:s=180x320:r=24:d=2", "-c:v", "libx264", "-threads", "1", str(source)],
                           check=True, timeout=30)
            frame = frame_jpeg(source, 400, library_input=True)
            self.assertTrue(frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9"))
            self.assertLessEqual(len(frame), 256 * 1024)
            link = Path(tmp) / "link.mp4"
            link.symlink_to(source)
            for path, at in ((link, 0), (Path(tmp) / "missing.mp4", 0), (source, -1), (source, True)):
                with self.subTest(path=path.name, at=at), self.assertRaises(ObservationError):
                    frame_jpeg(path, at)


if __name__ == "__main__":
    unittest.main()
