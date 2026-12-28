"""SP-06 private experiment log: storage bounds/atomicity and real Studio/MCP behavior."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from pausio import montage_experiments as mx
from pausio.media_library import LibraryError

NOTE = "Nota privata del creatore"


def entry(i, verdict="kept"):
    ref = {"history_index": i, "digest": format(i, "064x")}
    return {"id": format(i, "032x"), "recorded_at": i, "actor": "studio", "revision": i, "baseline": ref,
            "candidate": ref, "active_after": ref, "variable": "cut_timing", "verdict": verdict,
            "note": NOTE if i % 2 else None, "measures": {"duration_ms": -i}, "evidence_unavailable": []}


class Storage(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_bounded_newest_first_private_and_atomic(self):
        for i in range(mx.KEEP + 7):
            mx.append(self.folder, entry(i))
        rows = mx.read(self.folder)
        self.assertEqual(len(rows), mx.KEEP)
        self.assertEqual([r["recorded_at"] for r in rows][:2], [7, 8])  # oldest dropped
        self.assertEqual(oct((self.folder / "experiments.json").stat().st_mode & 0o777), "0o600")
        self.assertEqual([p.name for p in self.folder.iterdir()], ["experiments.json"])  # no staged leftovers
        # A crash while writing the new log leaves the previous one intact.
        before = (self.folder / "experiments.json").read_bytes()
        with mock.patch("pausio.montage_experiments.os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                mx.append(self.folder, entry(999))
        self.assertEqual((self.folder / "experiments.json").read_bytes(), before)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["experiments.json"])

    def test_malformed_and_oversized_logs_read_empty_and_bad_rows_are_skipped(self):
        path = self.folder / "experiments.json"
        for raw in ("{", "[]", json.dumps({"schema_version": 2, "entries": []})):
            path.write_text(raw)
            self.assertEqual(mx.read(self.folder), [])
        good, bad = entry(1), {**entry(2), "verdict": "approved"}
        path.write_text(json.dumps({"schema_version": 1, "entries": [good, bad, "x", {**entry(3), "baseline": {}}]}))
        self.assertEqual(mx.read(self.folder), [good])
        path.write_bytes(b" " * (mx.MAX_FILE_BYTES + 1))
        self.assertEqual(mx.read(self.folder), [])

    def test_public_projection_and_summary_never_include_notes(self):
        rows = [entry(i, ("kept", "reverted", "undecided")[i % 3]) for i in range(15)]
        summary = mx.summary(rows)
        self.assertEqual(summary["count"], 15)
        self.assertEqual(summary["by_verdict"], {"kept": 5, "reverted": 5, "undecided": 5})
        self.assertEqual([r["recorded_at"] for r in summary["recent"]], list(range(14, 4, -1)))
        self.assertNotIn(NOTE, json.dumps(summary))
        self.assertTrue(summary["recent"][0]["has_note"] is False and summary["recent"][1]["has_note"] is True)

    def test_note_validation(self):
        self.assertIsNone(mx._note(None))
        self.assertIsNone(mx._note("   "))
        self.assertEqual(mx._note(" ok "), "ok")
        for bad in ("x" * (mx.NOTE_MAX + 1), "a\nb", "\x00", 3):
            with self.assertRaises(LibraryError):
                mx._note(bad)


class Visibility(unittest.TestCase):
    def test_entries_without_a_recorded_footprint_are_hidden_from_agents(self):
        from pausio import montage_experiments as mx
        legacy = {"verdict": "kept", "measures": {}, "evidence_unavailable": []}
        scope = {"takes": frozenset({"a" * 64}), "composition": frozenset(), "text": True}
        self.assertFalse(mx.visible(legacy, scope))
        self.assertTrue(mx.visible(legacy, None))


if __name__ == "__main__":
    unittest.main()
