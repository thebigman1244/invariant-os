"""Verify typed directory records and recovery with adversarial slot fixtures."""

from dataclasses import replace
from pathlib import Path
import struct
import sys
import unittest
from zlib import crc32

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import directory_volume as v3
from generations import SLOT_SIZE, SLOT_STARTS, committed_slots, slot_footer
from mkvolume import SECTOR


def repair_directory_checksum(payload):
    struct.pack_into("<I", payload, 16, crc32(payload[SECTOR:2 * SECTOR]))
    return payload


class DirectoryVolumeTests(unittest.TestCase):
    def setUp(self):
        self.binary = bytes(range(256)) * 2
        # IDs need not follow tree order. Equal names in different directories
        # resolve independently through their parent object IDs.
        self.snapshot = v3.Snapshot((
            v3.Entry(2, 5, v3.EntryType.FILE, "sample", self.binary),
            v3.Entry(3, 1, v3.EntryType.DIRECTORY, "docs"),
            v3.Entry(4, 3, v3.EntryType.FILE, "sample", b"documentation"),
            v3.Entry(5, 1, v3.EntryType.DIRECTORY, "data"),
            v3.Entry(6, 3, v3.EntryType.FILE, "empty"),
        ), next_object_id=7)
        self.payload = v3.encode_payload(self.snapshot)

    def test_typed_paths_and_golden_fields(self):
        actual = v3.decode_payload(self.payload)
        self.assertEqual(actual, self.snapshot)
        self.assertEqual(actual.lookup("/").object_id, 1)
        self.assertEqual(actual.lookup("/data/sample").data, self.binary)
        self.assertEqual(actual.lookup("/docs/sample").data, b"documentation")
        self.assertEqual(actual.lookup("/docs/empty").kind, v3.EntryType.FILE)
        self.assertEqual(actual.lookup("/data").kind, v3.EntryType.DIRECTORY)
        record = self.payload[SECTOR:SECTOR + 64]
        self.assertEqual(record[:32], b"sample".ljust(32, b"\0"))
        self.assertEqual(struct.unpack_from("<QIIHHB", record, 32),
                         (2, SECTOR, crc32(self.binary), 2, 5, 2))
        self.assertEqual(record[53:], bytes(11))
        self.assertEqual(len(self.payload), SLOT_SIZE)

    def test_distinct_ascii_case_is_preserved_under_one_parent(self):
        snapshot = replace(self.snapshot, entries=(
            *self.snapshot.entries,
            v3.Entry(7, 3, v3.EntryType.FILE, "SAMPLE", b"upper"),
        ), next_object_id=8)
        decoded = v3.decode_payload(v3.encode_payload(snapshot))
        self.assertEqual(decoded.lookup("/docs/SAMPLE").data, b"upper")
        self.assertEqual(decoded.lookup("/docs/sample").data, b"documentation")

    def test_distinct_missing_type_and_malformed_paths(self):
        with self.assertRaises(FileNotFoundError):
            self.snapshot.lookup("/elsewhere/sample")
        with self.assertRaises(NotADirectoryError):
            self.snapshot.lookup("/data/sample/another")
        for path in ("", "docs", "/docs/", "//docs", "/./docs", "/docs/../data",
                     "/docs/with space", "/raw\\path", "/docs/n\x00ame", "/snow-☃",
                     "/" + "x" * 32, "/a/b/c/d/e/f/g/h/i"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.snapshot.lookup(path)

    def test_rejects_a_forged_directory_graph_with_valid_crc(self):
        # Mutate typed identities and then repair the table CRC so each
        # failure exercises validation beyond the checksum gate.
        offset = SECTOR
        for field, fmt, value in (
            (48, "<H", 3),       # Duplicate object ID.
            (50, "<H", 999),     # Missing parent.
            (50, "<H", 4),       # Parent is a regular file.
            (52, "<B", 3),       # Unknown record type.
            (53, "<B", 1),       # Nonzero reserved byte.
            (52, "<B", 1),       # Directory with file extent.
        ):
            with self.subTest(field=field, value=value):
                malformed = bytearray(self.payload)
                struct.pack_into(fmt, malformed, offset + field, value)
                with self.assertRaises(ValueError):
                    v3.decode_payload(repair_directory_checksum(malformed))
        cycle = bytearray(self.payload)
        struct.pack_into("<H", cycle, offset + 64 + 50, 5)
        struct.pack_into("<H", cycle, offset + 3 * 64 + 50, 3)
        with self.assertRaisesRegex(ValueError, "cycle"):
            v3.decode_payload(repair_directory_checksum(cycle))

    def test_rejects_duplicate_sibling_names_and_data_extents(self):
        duplicate = bytearray(self.payload)
        struct.pack_into("<H", duplicate, SECTOR + 2 * 64 + 50, 5)
        with self.assertRaisesRegex(ValueError, "duplicate name"):
            v3.decode_payload(repair_directory_checksum(duplicate))
        duplicate = bytearray(self.payload)
        struct.pack_into("<Q", duplicate, SECTOR + 2 * 64 + 32, 2)
        with self.assertRaisesRegex(ValueError, "duplicate or invalid file extent"):
            v3.decode_payload(repair_directory_checksum(duplicate))

    def test_file_crc_padding_and_unallocated_bytes_are_checked(self):
        for byte_offset in (2 * SECTOR, 3 * SECTOR + 50, 9 * SECTOR + 100):
            with self.subTest(byte_offset=byte_offset):
                corrupted = bytearray(self.payload)
                corrupted[byte_offset] ^= 1
                with self.assertRaises(ValueError):
                    v3.decode_payload(corrupted)

    def test_multi_sector_extents_share_exact_data_capacity(self):
        first = (bytes(range(256)) * 3)[:-1]
        second = bytes(range(256)) * 12
        empty = self.snapshot.lookup("/docs/empty")
        first_entry = replace(self.snapshot.entries[0], data=first)
        second_entry = replace(self.snapshot.entries[2], data=second)
        snapshot = replace(self.snapshot, entries=(first_entry, self.snapshot.entries[1],
                                                   second_entry, self.snapshot.entries[3], empty))
        payload = v3.encode_payload(snapshot)
        self.assertEqual(len(payload), SLOT_SIZE)
        self.assertEqual(struct.unpack_from("<QII", payload, SECTOR + 32),
                         (2, len(first), crc32(first)))
        self.assertEqual(struct.unpack_from("<QII", payload, SECTOR + 2 * 64 + 32),
                         (4, len(second), crc32(second)))
        self.assertEqual(payload[2 * SECTOR:4 * SECTOR], first.ljust(2 * SECTOR, b"\0"))
        self.assertEqual(payload[4 * SECTOR:], second)
        self.assertEqual(v3.decode_payload(payload), snapshot)
        with self.assertRaisesRegex(ValueError, "8-sector data area"):
            replace(snapshot, entries=(*snapshot.entries[:-1], replace(empty, data=b"x")))
        with self.assertRaisesRegex(ValueError, "4096 bytes"):
            v3.Snapshot((v3.Entry(2, 1, v3.EntryType.FILE, "large", bytes(4097)),), 3)

    def test_multi_sector_overlap_bounds_crc_and_final_padding(self):
        first = replace(self.snapshot.entries[0], data=self.binary + b"X")
        second = replace(self.snapshot.entries[2], data=b"X")
        snapshot = replace(self.snapshot, entries=(first, self.snapshot.entries[1],
                                                   second, self.snapshot.entries[3]))
        payload = v3.encode_payload(snapshot)
        for index, bad_lba in ((2, 3), (0, 9)):
            with self.subTest(index=index, bad_lba=bad_lba):
                malformed = bytearray(payload)
                struct.pack_into("<Q", malformed, SECTOR + index * 64 + 32, bad_lba)
                with self.assertRaisesRegex(ValueError, "duplicate or invalid file extent"):
                    v3.decode_payload(repair_directory_checksum(malformed))
        for index in (3 * SECTOR, 3 * SECTOR + 1):
            with self.subTest(index=index):
                malformed = bytearray(payload)
                malformed[index] ^= 1
                with self.assertRaisesRegex(ValueError, "incorrect file CRC or padding"):
                    v3.decode_payload(malformed)

    def test_expanded_two_page_extent_retains_the_existing_v4_markers(self):
        data = bytes(range(256)) * 32
        entry = v3.Entry(2, 1, v3.EntryType.FILE, "two-pages", data)
        snapshot = v3.Snapshot((entry,), 3, expanded=True)
        image = v3.create_volume(snapshot, expanded=True)
        self.assertEqual(image[:SECTOR], v3.EXPANDED_VOLUME_MARKER)
        self.assertIs(v3.volume_format(image), v3.V4_FORMAT)
        self.assertEqual(v3.HEADER.unpack_from(image, SECTOR)[:2], (b"INVFS004", 4))
        self.assertEqual(struct.unpack_from("<QII", image, 2 * SECTOR + 32),
                         (2, 8192, crc32(data)))
        slot, decoded = v3.recover_volume(image)
        self.assertEqual(slot.generation, 1)
        self.assertTrue(decoded.expanded)
        self.assertEqual(decoded.lookup("/two-pages").data, data)
        self.assertEqual(v3.create_volume(decoded, expanded=True), image)
        with self.assertRaisesRegex(ValueError, "4096 bytes"):
            v3.encode_payload(snapshot)
        with self.assertRaisesRegex(ValueError, "8192 bytes"):
            replace(snapshot, entries=(replace(entry, data=data + b"x"),))
        with self.assertRaisesRegex(ValueError, "expected an Invariant generation volume"):
            v3.recover_volume(v3.VOLUME_MARKER + image[SECTOR:])

    def test_expanded_recovery_rejects_an_oversized_file_with_valid_checksums(self):
        entry = v3.Entry(2, 1, v3.EntryType.FILE, "notes", b"old")
        previous = v3.Snapshot((entry,), 3, expanded=True)
        image = bytearray(v3.create_volume(previous, expanded=True))
        data = b"a" * 8192
        newer = replace(previous, entries=(replace(entry, data=data),))
        (start, payload), (footer_start, footer) = v3.replacement_writes(image, newer)
        image[start:footer_start] = payload
        image[footer_start:footer_start + SECTOR] = footer
        self.assertEqual(v3.recover_volume(image)[1], newer)

        malformed = bytearray(payload)
        malformed[2 * SECTOR + len(data)] = ord("x")
        struct.pack_into("<II", malformed, SECTOR + 40, len(data) + 1, crc32(data + b"x"))
        repair_directory_checksum(malformed)
        with self.assertRaisesRegex(ValueError, "8192 bytes"):
            v3.decode_payload(malformed)
        image[start:footer_start] = malformed
        image[footer_start:footer_start + SECTOR] = v3.expanded_slot_footer(2, malformed)
        slot, decoded = v3.recover_volume(image)
        self.assertEqual(slot.generation, 1)
        self.assertEqual(decoded, previous)

    def test_unsorted_records_decode_to_stable_object_order(self):
        reordered = bytearray(self.payload)
        first = reordered[SECTOR:SECTOR + 64]
        second = reordered[SECTOR + 64:SECTOR + 128]
        reordered[SECTOR:SECTOR + 128] = second + first
        self.assertEqual(v3.decode_payload(repair_directory_checksum(reordered)), self.snapshot)
        self.assertEqual(v3.encode_payload(v3.decode_payload(reordered)), self.payload)

    def test_generation_selection_rejects_torn_and_invalid_newest_slots(self):
        image = v3.create_volume(self.snapshot)
        changed = replace(self.snapshot, entries=(
            replace(self.snapshot.entries[0], data=b"latest"),
            *self.snapshot.entries[1:],
        ))
        (offset, payload), (footer_offset, footer) = v3.replacement_writes(image, changed)
        staged = bytearray(image)
        staged[offset:offset + SLOT_SIZE] = payload
        self.assertEqual(v3.recover_volume(staged)[0].generation, 1)
        staged[footer_offset:footer_offset + 56] = footer[:56]
        self.assertEqual(v3.recover_volume(staged)[0].generation, 1)
        staged[footer_offset:footer_offset + SECTOR] = footer
        self.assertEqual(v3.recover_volume(staged)[0].generation, 2)
        self.assertEqual(v3.recover_volume(staged)[1].lookup("/data/sample").data, b"latest")

        # A correctly checksummed slot still loses if its inner tree is invalid.
        invalid = bytearray(payload)
        struct.pack_into("<H", invalid, SECTOR + 50, 0)
        repair_directory_checksum(invalid)
        staged[offset:offset + SLOT_SIZE] = invalid
        staged[footer_offset:footer_offset + SECTOR] = slot_footer(2, invalid)
        self.assertEqual(v3.recover_volume(staged), v3.recover_volume(image))

    def test_wrappers_are_distinct_and_duplicate_generations_are_ambiguous(self):
        image = v3.create_volume(self.snapshot)
        with self.assertRaises(ValueError):
            committed_slots(image, validate_payloads=True)
        duplicate = bytearray(image)
        offset = SLOT_STARTS[1]
        duplicate[offset:offset + SLOT_SIZE] = self.payload
        duplicate[offset + SLOT_SIZE:] = slot_footer(1, self.payload)
        with self.assertRaisesRegex(ValueError, "duplicate committed generation"):
            v3.recover_volume(duplicate)

    def test_ids_survive_rename_and_cannot_be_reused_or_retyped(self):
        image = v3.create_volume(self.snapshot)
        rename = replace(self.snapshot, entries=(
            replace(self.snapshot.entries[0], name="renamed"),
            *self.snapshot.entries[1:],
        ))
        self.assertEqual(rename.lookup("/data/renamed").object_id, 2)
        self.assertEqual(len(v3.replacement_writes(image, rename)), 2)
        removed = replace(self.snapshot, entries=self.snapshot.entries[1:])
        updated = bytearray(image)
        for offset, data in v3.replacement_writes(image, removed):
            updated[offset:offset + len(data)] = data
        with self.assertRaisesRegex(ValueError, "reused"):
            v3.replacement_writes(updated, self.snapshot)
        with self.assertRaisesRegex(ValueError, "changed type"):
            retyped = replace(self.snapshot, entries=(
                replace(self.snapshot.entries[0], kind=v3.EntryType.DIRECTORY, data=b""),
                *self.snapshot.entries[1:],
            ))
            v3.replacement_writes(image, retyped)


if __name__ == "__main__":
    unittest.main()
