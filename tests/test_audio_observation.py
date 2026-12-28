"""Agent audio sampling: actual WAV, exact sample clock, MCP audio blocks.

The v10 single-source consent endpoints (`/api/observation/audio*`) and the
`pausio_get_audio_context` tool were removed at the switch to v3; take and
proposal audio is read under the project AI Director grant
(tests/test_production_mcp_analysis.py, tests/test_production_mcp.py).
"""
from __future__ import annotations

import base64
import io
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from pausio.local_mcp import TOOLS, response_for
from pausio.mcp_audio_observation import AudioContextError, _levels, mcp_audio_result


def fixture_wav() -> bytes:
    from pausio.audio_observation import SAMPLE_RATE
    out=io.BytesIO()
    with wave.open(out,"wb") as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(SAMPLE_RATE)
        wav.writeframes(b"\x00\x00\x00\x20"*800)
    return out.getvalue()


class NoStudio:
    def request(self, *args, **kwargs):
        raise AssertionError("a removed tool must not reach Studio")


class AudioMCPShapeTests(unittest.TestCase):
    def test_levels_and_audio_block_without_base64_in_metadata(self):
        raw = fixture_wav()
        levels = _levels(raw)
        self.assertEqual((levels["sample_rate_hz"], levels["channels"], levels["actual_duration_ms"]), (16000, 1, 100))
        self.assertGreater(levels["peak_dbfs"], -120)
        result = mcp_audio_result({"levels": levels, "data_base64": base64.b64encode(raw).decode()})
        self.assertFalse(result["isError"])
        self.assertEqual((result["content"][1]["type"], result["content"][1]["mimeType"]), ("audio", "audio/wav"))
        self.assertNotIn("data_base64", str(result["structuredContent"]))

    def test_non_pcm16_mono_16k_wav_is_rejected(self):
        out = io.BytesIO()
        with wave.open(out, "wb") as wav:
            wav.setnchannels(2); wav.setsampwidth(2); wav.setframerate(48000)
            wav.writeframes(b"\x00" * 400)
        with self.assertRaises(AudioContextError):
            _levels(out.getvalue())

    def test_v10_audio_context_tool_is_gone(self):
        self.assertNotIn("pausio_get_audio_context", {t["name"] for t in TOOLS})
        reply = response_for({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                              "params": {"name": "pausio_get_audio_context", "arguments": {}}}, NoStudio())
        self.assertTrue(reply["result"]["isError"])
        self.assertIn("removed", reply["result"]["content"][0]["text"])


@unittest.skipUnless(shutil.which("ffmpeg"), "Real FFmpeg needed")
class AudioSampleClockTests(unittest.TestCase):
    def test_exact_maximum_aac_stereo_sample_bound(self):
        from pausio.audio_observation import audio_wav, SAMPLE_RATE
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/"source.mp4"
            subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-f","lavfi","-i",
                            "color=black:s=128x192:r=30000/1001:d=8","-f","lavfi","-i",
                            "sine=frequency=440:sample_rate=48000:duration=8",
                            "-c:v","libx264","-threads:v","1","-c:a","aac","-ac","2","-shortest",str(source)],
                           check=True,timeout=30)
            for duration in (6000,5999,501):
                with wave.open(io.BytesIO(audio_wav(source,1001,duration,library_input=True)),"rb") as wav:
                    self.assertEqual(wav.getframerate(),SAMPLE_RATE)
                    self.assertEqual(wav.getnframes(),duration*16)


if __name__ == "__main__":
    unittest.main()
