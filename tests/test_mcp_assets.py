"""Bounded agent asset decoding (pausio_import_montage_asset).

The v10 asset tools (pausio_list_assets, pausio_import_image/audio,
pausio_place_existing_image/audio) were removed at the switch to v3; the
project-grant import path is exercised in tests/test_production_mcp_analysis.py.
"""
from __future__ import annotations

import base64
import unittest

from pausio.local_mcp import TOOLS, response_for
from pausio.mcp_assets import MAX_AGENT_BYTES, AssetToolError, decode_media


class NoStudio:
    def request(self, *args, **kwargs):
        raise AssertionError("a refused request must not reach Studio")


class DecodeMediaTests(unittest.TestCase):
    valid = {"filename": "screenshot.png", "origin": "user_supplied",
             "data_base64": base64.b64encode(b"png").decode()}

    def test_rejects_urls_paths_unknown_types_and_large_or_fake_payloads(self):
        for candidate in (
            {**self.valid, "origin": "stolen"},
            {**self.valid, "filename": "../steal.png"},
            {**self.valid, "filename": "/Users/me/private.png"},
            {**self.valid, "filename": "evil.svg"},
            {**self.valid, "data_base64": "https://evil.test/asset.png"},
            {**self.valid, "data_base64": "Z" * 800000},
            {**self.valid, "data_base64": base64.b64encode(b"x" * (MAX_AGENT_BYTES + 1)).decode()},
            {**self.valid, "filename": 7},
        ):
            with self.subTest(candidate=sorted(candidate)), self.assertRaises(AssetToolError):
                decode_media(candidate, "image")
        self.assertEqual(decode_media(self.valid, "image"), (b"png", "screenshot.png"))
        self.assertEqual(decode_media({**self.valid, "filename": "voice.wav"}, "audio")[1], "voice.wav")
        self.assertEqual(decode_media({**self.valid, "filename": "broll.mp4"}, "video")[1], "broll.mp4")
        with self.assertRaises(AssetToolError):
            decode_media({**self.valid, "filename": "voice.wav"}, "image")

    def test_v10_asset_tools_are_gone(self):
        names = {t["name"] for t in TOOLS}
        for tool in ("pausio_list_assets", "pausio_import_image", "pausio_import_audio",
                     "pausio_place_existing_image", "pausio_place_existing_audio"):
            with self.subTest(tool=tool):
                self.assertNotIn(tool, names)
                reply = response_for({"jsonrpc": "2.0", "id": 17, "method": "tools/call",
                                      "params": {"name": tool, "arguments": {}}}, NoStudio())
                self.assertTrue(reply["result"]["isError"])
        self.assertIn("pausio_import_montage_asset", names)


if __name__ == "__main__":
    unittest.main()
