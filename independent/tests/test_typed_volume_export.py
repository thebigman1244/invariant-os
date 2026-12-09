"""Host export validation must select a recoverable typed snapshot."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from directory_volume import Entry, EntryType, Snapshot, create_volume, replacement_writes
from generations import SLOT_SIZE, create_volume as create_legacy_volume, replace_volume, slot_footer
from mkvolume import SECTOR
from run_qemu import export_generation, verify_export


class TypedVolumeExportTests(unittest.TestCase):
    def setUp(self):
        entry = Entry(2, 1, EntryType.FILE, "state.txt", b"first")
        self.initial = create_volume(Snapshot((entry,), 3))
        updated = Snapshot((Entry(2, 1, EntryType.FILE, "state.txt", b"second"),), 3)
        (self.start, payload), (self.footer, footer) = replacement_writes(self.initial, updated)
        self.updated = bytearray(self.initial)
        self.updated[self.start:self.start + SLOT_SIZE] = payload
        self.updated[self.footer:self.footer + SECTOR] = footer

    def test_rank_recoverable_typed_slots(self):
        self.assertEqual(export_generation(self.updated), 2)
        malformed = bytearray(self.updated)
        struct.pack_into("<I", malformed, self.start + 20, 1)
        malformed[self.footer:self.footer + SECTOR] = slot_footer(
            2, malformed[self.start:self.footer])
        self.assertEqual(export_generation(malformed), 1)

    def test_accepts_unchanged_or_advancing_typed_volume(self):
        self.assertEqual(verify_export(self.initial, self.initial, 1), 1)
        self.assertEqual(verify_export(self.initial, self.updated, 1), 2)

    def test_rejects_cross_format_output_even_with_valid_newer_generation(self):
        legacy = create_legacy_volume({"state.txt": b"legacy"})
        legacy_updated = replace_volume(legacy, {"state.txt": b"updated legacy"})
        self.assertEqual(export_generation(legacy_updated), 2)
        with self.assertRaisesRegex(ValueError, "changed the volume format"):
            verify_export(self.initial, legacy_updated, 1)
        with self.assertRaisesRegex(ValueError, "changed the volume format"):
            verify_export(legacy, self.updated, 1)

    def test_rejects_corrupted_or_in_place_mutated_output(self):
        mutated = bytearray(self.updated)
        mutated[self.footer + 100] = 1
        self.assertEqual(export_generation(mutated), 1)
        with self.assertRaisesRegex(ValueError, "expected committed volume"):
            verify_export(self.initial, mutated, 1)
        with self.assertRaisesRegex(ValueError, "expected committed volume"):
            verify_export(self.updated, self.initial, 2)
        destroyed = bytearray(self.initial)
        destroyed[SECTOR + 7] ^= 1
        with self.assertRaisesRegex(ValueError, "no valid committed directory snapshot"):
            verify_export(self.initial, destroyed, 1)


if __name__ == "__main__":
    unittest.main()
