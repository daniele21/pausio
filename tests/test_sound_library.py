"""Private catalogue tests. No Drive mount, network or proprietary audio required."""

import hashlib
import io
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from pausio import sound_library as sounds
from pausio import sound_profile as profile
from pausio.media_library import LibraryError, MediaLibrary


def fixture():
    data = io.BytesIO()
    with wave.open(data, "wb") as w:
        w.setparams((2, 2, 48000, 0, "NONE", "NONE"))
        w.writeframes(b"\x00\x02" * 5760)
    return data.getvalue()


class SoundLibraryTests(unittest.TestCase):
    def test_manifest(self):
        self.assertEqual(len(sounds.CATALOG), 75)
        self.assertEqual(len({r["sha256"] for r in sounds.CATALOG.values()}), 75)
        self.assertEqual(
            set(sounds.CATALOG), set().union(*(profile.options(k)[2:] for k in profile.FIELDS))
        )
        for key, row in sounds.CATALOG.items():
            self.assertLess(row["peak_ms"], row["duration_ms"])
            self.assertEqual(row["rights_status"], "unverified")
            self.assertTrue(all(Path(p).name == p for p in sounds.relative_path(row)))
            if key.endswith("-I"):
                self.assertEqual(row["rise_ms"], sounds.lookup(key[:-1] + "D")["duration_ms"])
                self.assertIn(row["embedded_hit"], sounds.CATALOG)

    def test_conflicts_and_closed_schema(self):
        value = profile.defaults()
        value["slots"]["riser"]["sound"] = "R02-I"
        value["intensity"] = "expressive"
        profile.validate(value)
        result = profile.resolve(value, "B")
        self.assertNotIn("hook", result)
        self.assertNotIn("outro_a", result)
        self.assertEqual(result["outro_b"], "B1")
        self.assertEqual(result["U03"], "U03-E")
        value["intensity"] = "off"
        self.assertEqual(profile.resolve(value, "A"), {})
        for change in (
            {"sound": "H1"},
            {"sound": "../secret"},
            {"gain_db": True},
            {"gain_db": 13},
            {"offset_ms": 5001},
            {"url": "invalid"},
        ):
            with self.subTest(change=change), self.assertRaises(LibraryError):
                v = profile.defaults()
                v["slots"]["music"].update(change)
                profile.validate(v)

    def test_quality_settings_are_bounded(self):
        for key, bad in (
            ("silence_db", -81),
            ("silence_ms", 0),
            ("sync_tolerance_ms", 501),
            ("peak_tenths", True),
            ("filter", "anull"),
        ):
            with self.subTest(key=key), self.assertRaises(LibraryError):
                settings = profile.defaults()
                settings["quality"][key] = bad
                profile.validate(settings)
        old = profile.defaults()
        del old["quality"]
        profile.validate(old)

    def test_resumable_cache_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp, MediaLibrary(Path(tmp) / "studio") as lib:
            source = Path(tmp) / "drive"
            data = fixture()
            row = dict(sounds.lookup("U07-M"), sha256=hashlib.sha256(data).hexdigest())
            f = source.joinpath(*sounds.relative_path(row))
            f.parent.mkdir(parents=True)
            with (
                patch.dict(os.environ, {sounds.DRIVE_ENV: str(source)}),
                patch.dict(sounds.CATALOG, {"U07-M": row}, clear=True),
            ):
                key = "U07-M"
                self.assertIn(key, sounds.sync(lib)["failed"])
                f.write_bytes(data[:-1])
                self.assertIn(key, sounds.sync(lib)["failed"])
                other = source / "another.wav"
                other.write_bytes(data)
                f.unlink()
                f.symlink_to(other)
                self.assertIn(key, sounds.sync(lib)["failed"])
                f.unlink()
                f.write_bytes(data)
                with patch("pausio.sound_library.os.replace", side_effect=OSError):
                    self.assertIn(key, sounds.sync(lib)["failed"])
                self.assertFalse(list(sounds.cache_dir(lib).iterdir()))
                self.assertEqual(sounds.sync(lib)["added"], [key])
                self.assertEqual(sounds.sync(lib)["unchanged"], [key])
                path = sounds.cache_dir(lib) / sounds.filename(row)
                path.write_bytes(data[:-4])
                with self.assertRaises(LibraryError):
                    sounds.cached(lib, row)
                self.assertEqual(sounds.sync(lib)["added"], [key])
                f.unlink()
                self.assertEqual(sounds.cached(lib, row), data)

    def test_import_over_32_and_share_without_session_copy(self):
        from pausio import composition_assets as assets

        with tempfile.TemporaryDirectory() as tmp, MediaLibrary(Path(tmp) / "studio") as lib:
            lib.create_session("one")
            lib.create_session("two")
            raw = fixture()
            with patch.object(assets, "probe_audio", return_value=60):
                for i in range(40):
                    data = raw[:-2] + i.to_bytes(2, "little")
                    assets.ingest(lib, "one", f"fx{i}.wav", io.BytesIO(data), len(data), "sfx")
            self.assertEqual(len(assets.catalog(lib, "one")), 40)
            self.assertEqual(assets.catalog(lib, "two"), [])
            row = dict(
                sounds.lookup("U07-M"), sha256=hashlib.sha256(raw).hexdigest(), size_bytes=len(raw)
            )
            with patch.dict(sounds.CATALOG, {"U07-M": row}):
                path = sounds.cache_dir(lib) / sounds.filename(row)
                path.write_bytes(raw)
                self.assertEqual(len(assets.catalog(lib, "one")), 41)
                self.assertEqual(len(assets.catalog(lib, "two")), 1)
                for session in ("one", "two"):
                    item = assets.get(lib, session, row["sha256"])
                    self.assertEqual(assets.path(lib, session, item), path)
                again = assets.ingest(lib, "two", "repeat.wav", io.BytesIO(raw), len(raw), "sfx")
                self.assertEqual(again["brand_sound_id"], "U07-M")
                self.assertEqual(
                    lib.db.execute("SELECT COUNT(*) FROM composition_assets").fetchone()[0], 40
                )
                path.write_bytes(raw[:-1] + b"x")
                self.assertEqual(assets.catalog(lib, "two"), [])
                with self.assertRaises(LibraryError):
                    assets.path(lib, "two", item)
