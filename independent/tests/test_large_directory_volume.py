"""Host format, capacity, and journal recovery checks for typed V5 volumes."""

from dataclasses import replace
from pathlib import Path
import struct
import sys
import unittest
from zlib import crc32

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from directory_volume import (Entry, EntryType, Snapshot, create_volume, large_slot_footer,
                              recover_volume, replacement_writes, volume_format, volume_size_for_marker)


SECTOR = 512
FILE_BYTES = 16384
SLOT_SECTORS = 122
SLOT_BYTES = SLOT_SECTORS * SECTOR


def full_snapshot():
    data = bytes((offset & 255) ^ (offset >> 8) for offset in range(FILE_BYTES))
    return Snapshot((
        Entry(2, 1, EntryType.DIRECTORY, "data"),
        Entry(3, 2, EntryType.FILE, "a.bin", data),
        Entry(4, 2, EntryType.FILE, "b.bin", data[::-1]),
        Entry(5, 1, EntryType.FILE, "c.bin", data),
        Entry(6, 2, EntryType.FILE, "tail.bin", data[:24 * SECTOR]),
    ), 7, version=5)


class LargeDirectoryVolumeTests(unittest.TestCase):
    def test_v5_golden_layout_round_trips_all_120_data_sectors(self):
        expected = full_snapshot()
        image = create_volume(expected, version=5)
        self.assertEqual(len(image), 247 * SECTOR)
        self.assertEqual(image[:SECTOR], b"INVSL005".ljust(SECTOR, b"\0"))
        self.assertEqual(volume_size_for_marker(image[:SECTOR]), len(image))
        layout = volume_format(image)
        self.assertEqual((layout.version, layout.max_file_bytes, layout.data_sectors), (5, FILE_BYTES, 120))
        self.assertEqual(layout.slot_starts, (SECTOR, 124 * SECTOR))
        payload = image[SECTOR:123 * SECTOR]
        self.assertEqual(payload[:8], b"INVFS005")
        tail_record = SECTOR + 4 * 64
        lba, length = struct.unpack_from("<QI", payload, tail_record + 32)
        self.assertEqual((lba, length), (98, 24 * SECTOR))
        self.assertEqual(payload[lba * SECTOR:], expected.lookup("/data/tail.bin").data)

        footer = image[123 * SECTOR:124 * SECTOR]
        magic, generation, *sector_checksums = struct.unpack_from("<8sQ122I", footer)
        self.assertEqual((magic, generation), (b"INVCOM05", 1))
        self.assertEqual(sector_checksums, [crc32(payload[n:n + SECTOR]) for n in range(0, SLOT_BYTES, SECTOR)])
        self.assertEqual(struct.unpack_from("<I", footer, 504)[0], crc32(footer[:504]))
        self.assertEqual(footer[508:], bytes(4))
        self.assertFalse(any(image[124 * SECTOR:]))
        active, recovered = recover_volume(image)
        self.assertEqual((active.offset, active.generation, recovered.version), (SECTOR, 1, 5))
        self.assertEqual(recovered, expected)

    def test_file_and_aggregate_bounds_preserve_v3_and_v4(self):
        cap_by_version = ((3, 4096, b"INVSL003"), (4, 8192, b"INVSL004"), (5, FILE_BYTES, b"INVSL005"))
        for version, cap, marker in cap_by_version:
            with self.subTest(version=version):
                entry = Entry(2, 1, EntryType.FILE, "edge.bin", b"X" * cap)
                snapshot = Snapshot((entry,), 3, version=version)
                image = create_volume(snapshot, version=version)
                self.assertEqual(image[:8], marker)
                active, recovered = recover_volume(image)
                self.assertEqual(active.generation, 1)
                self.assertEqual(volume_format(image).version, version)
                self.assertEqual(recovered.lookup("/edge.bin"), entry)
                with self.assertRaisesRegex(ValueError, f"file exceeds {cap} bytes"):
                    Snapshot((replace(entry, data=entry.data + b"X"),), 3, version=version)

        full = full_snapshot()
        with self.assertRaisesRegex(ValueError, "120-sector data area"):
            replace(full, entries=full.entries + (Entry(7, 2, EntryType.FILE, "overflow.bin", b"X"),),
                    next_object_id=8)
        with self.assertRaises(ValueError):
            recover_volume(create_volume(full) + bytes(SECTOR))

    def test_commit_and_fallback_check_highest_sector(self):
        original = full_snapshot()
        tail = original.entries[-1]
        updated = replace(original, entries=(*original.entries[:-1], replace(tail, data=tail.data[::-1])))
        image = bytearray(create_volume(original))
        (payload_offset, payload), (footer_offset, footer) = replacement_writes(image, updated)
        self.assertEqual((payload_offset, footer_offset), (124 * SECTOR, 246 * SECTOR))
        image[payload_offset:footer_offset] = payload
        active, recovered = recover_volume(image)
        self.assertEqual((active.generation, recovered), (1, original))
        image[footer_offset:] = footer
        active, recovered = recover_volume(image)
        self.assertEqual((active.generation, recovered), (2, updated))

        image[footer_offset - 1] ^= 1
        active, recovered = recover_volume(image)
        self.assertEqual((active.generation, recovered), (1, original))
        # Re-sign the outer sectors so the inner file checksum must reject it.
        image[footer_offset:] = large_slot_footer(2, image[payload_offset:footer_offset])
        active, recovered = recover_volume(image)
        self.assertEqual((active.generation, recovered), (1, original))


if __name__ == "__main__":
    unittest.main()
