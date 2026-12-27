"""Measure the actual music band, separate from the key and from AAC quantization."""

import array
import math
import shutil
import subprocess
import unittest

from pausio import smart_mix
from pausio.audio_master import mix_chains
from pausio.media_library import LibraryError
from pausio.project_commands import (
    MULTI_SOURCE_MEDIA,
    ProjectFormatError,
    ProjectTape,
    default_audio_mix,
    validate_audio_mix,
)
from pausio.sound_library import CATALOG
from pausio.sound_profile import defaults, validate


def signal(key, bus="music", muted=False):
    silence = "anullsrc=r=48000:cl=stereo:d=3"
    pulse = "sine=frequency=1000:duration=1:sample_rate=48000,volume=2,adelay=800:all=1,apad=whole_dur=3"
    bed = "sine=frequency=400:duration=3:sample_rate=48000"
    sources = [pulse if key == "voice" else silence, bed]
    row = {"start_ms": 0, "duration_ms": 3000, "bus": bus, "gain_db": 0, "asset_sha256": "a" * 64}
    effects = [(None, row)]
    if key != "voice":
        sources.append(pulse)
        effects.append((None, {**row, "bus": key, "muted": muted}))
    cfg = {
        **smart_mix.DEFAULT,
        "release_ms": 150,
        "music_duck_db": 12,
        "effect_duck_db": 6,
        "accent_duck_db": 6,
    }
    chains = mix_chains(
        effects,
        {**default_audio_mix(), "smart_mix": cfg, "voice_muted": muted},
        3000,
        1,
        voice="[0:a]",
    )
    chains.append("[mixeda]" + smart_mix.limiter(cfg) + "[out]")
    args = ["ffmpeg", "-v", "error", "-nostdin"]
    for source in sources:
        args += ["-f", "lavfi", "-i", source]
    result = subprocess.run(
        [
            *args,
            "-filter_complex",
            ";".join(chains),
            "-map",
            "[out]",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        timeout=12,
        check=True,
    )
    return array.array("f", result.stdout)


def band(samples, t):
    start = round(t * 48000)
    amp = sum(
        v * math.sin(2 * math.pi * i / 120) for i, v in enumerate(samples[start : start + 4800])
    )
    return 20 * math.log10(abs(amp) / 2400)


class MixTest(unittest.TestCase):
    def test_strict_replay_and_settings(self):
        mix = {**default_audio_mix(), "smart_mix": smart_mix.DEFAULT}
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append("audio.mixer.configure", mix)
        self.assertEqual(tape.undo().view.audio_mix, default_audio_mix())
        self.assertEqual(tape.undo().redo().view.audio_mix, mix)
        self.assertEqual(smart_mix.resolve(mix, defaults()), mix)
        self.assertEqual(
            smart_mix.resolve(mix, {"smart_mix": {"mode": "off"}}), default_audio_mix()
        )
        for opts in (
            {"attack_ms": False},
            {"release_ms": 0},
            {"ceiling_db": 1},
            {"filter": "anull"},
        ):
            row = {**smart_mix.DEFAULT, **opts}
            with self.assertRaises(ProjectFormatError):
                validate_audio_mix({**mix, "smart_mix": row})
            with self.assertRaises(LibraryError):
                validate({**defaults(), "smart_mix": {**row, "mode": "on"}})

    def test_measured_brand_assets_only(self):
        for row in CATALOG.values():
            self.assertTrue(-60 < row["max_momentary_lufs"] < 0)
        for key, expected in (("H1", 4), ("H2", -4), ("01", 0)):
            clip = {"bus": "sfx", "asset_sha256": CATALOG[key]["sha256"]}
            self.assertEqual(smart_mix.correction(clip, smart_mix.DEFAULT), expected)
            self.assertEqual(
                smart_mix.correction({**clip, "bus": "voiceover"}, smart_mix.DEFAULT), 0
            )

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg")
    def test_ducking_recovery_and_muted_key(self):
        for key, bus, depth in (
            ("voice", "music", 12),
            ("voiceover", "music", 12),
            ("sfx", "music", 6),
            ("voice", "sfx", 6),
        ):
            with self.subTest(key=key, bus=bus):
                samples = signal(key, bus)
                self.assertAlmostEqual(len(samples), 144000, delta=2)
                drop = band(samples, 0.3) - band(samples, 1.3)
                self.assertTrue(depth * 0.55 < drop <= depth + 0.1, drop)
                self.assertAlmostEqual(band(samples, 0.3), band(samples, 2.7), delta=0.2)
        samples = signal("voiceover", muted=True)
        self.assertAlmostEqual(band(samples, 0.3), band(samples, 1.3), delta=0.1)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg")
    def test_ceiling_under_overload(self):
        result = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=1000:duration=1:sample_rate=48000",
                "-af",
                "volume=20," + smart_mix.limiter({**smart_mix.DEFAULT, "ceiling_db": -6}),
                "-f",
                "f32le",
                "-",
            ],
            capture_output=True,
            timeout=10,
            check=True,
        )
        data = array.array("f", result.stdout)
        self.assertAlmostEqual(20 * math.log10(max(map(abs, data))), -6, delta=0.1)
        self.assertAlmostEqual(len(data), 48000, delta=1)
