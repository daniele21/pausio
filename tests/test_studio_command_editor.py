"""Studio human command batches: dry run ("Verifica") and descriptor parity.

The dry run must validate exactly what ``command-batch`` would apply (same
montage_batch builder and reducer) and never persist, stage or touch history.
"""
from __future__ import annotations

import unittest

from pausio import montage_batch, studio_command_editor
from pausio.montage_access import MONTAGE_EDIT_TYPES


class HumanAllowlist(unittest.TestCase):
    def test_human_batch_uses_the_v11_allowlist_without_final_approval(self):
        self.assertEqual(studio_command_editor.HUMAN_BATCH_TYPES, MONTAGE_EDIT_TYPES)
        self.assertNotIn("timeline.approve", studio_command_editor.HUMAN_BATCH_TYPES)

    def test_actor_changes_wording_only(self):
        self.assertEqual(set(montage_batch._MESSAGES["agent"]), set(montage_batch._MESSAGES["human"]))


