import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zlib import crc32

from directory_volume import Entry, EntryType
from generations import MAX_GENERATION
from mkvolume import directory_image
from run_qemu import verify_export

import volume_v6 as v6


def fixture(data):
    return v6.Snapshot(
        (Entry(2, 1, EntryType.DIRECTORY, "build"),
         Entry(3, 2, EntryType.FILE, "kernel.bin", data),
         Entry(4, 1, EntryType.FILE, "README", b"untouched")),
        next_object_id=5,
    )


class VolumeV6Tests(unittest.TestCase):
    def test_export_requires_the_unchanged_previous_slot_for_one_commit(self):
        original = v6.create_volume(fixture(b"original"))
        next_slot = v6.encode_slot(fixture(b"published"), 1, 2)
        valid = original[:v6.SLOT_STARTS[1]] + next_slot
        self.assertEqual(verify_export(original, valid, 1), 2)
        changed = v6.MARKER + v6.encode_slot(fixture(b"changed prior"), 0, 1) + next_slot
        with self.assertRaisesRegex(ValueError, "changed the previous committed slot"):
            verify_export(original, changed, 1)
        missing = v6.MARKER + bytes(v6.SLOT_BYTES) + next_slot
        with self.assertRaisesRegex(ValueError, "commit footer"):
            verify_export(original, missing, 1)

    def test_tree_formatter_accepts_more_records_and_full_size_input(self):
        payload = bytes(range(256)) * 256
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for index in range(9):
                (root / f"small-{index}").write_bytes(bytes([index]))
            (root / "full.bin").write_bytes(payload)
            snapshot = v6.recover_volume(directory_image(root, version=6)).snapshot
            self.assertEqual(len(snapshot.entries), 10)
            self.assertEqual(snapshot.lookup("/full.bin").data, payload)
            with self.assertRaisesRegex(ValueError, "at most 8 records"):
                directory_image(root)
            (root / "full.bin").write_bytes(payload + b"\0")
            with self.assertRaisesRegex(ValueError, "65536 bytes"):
                directory_image(root, version=6)

    def test_recovery_across_publication_boundaries(self):
        old = fixture(b"previous")
        payload = bytes(range(256)) * 256
        updated = fixture(payload)
        volume = bytearray(v6.create_volume(old))
        self.assertEqual(v6.recover_volume(volume).snapshot, old)
        invalidation, body, footer = v6.replacement_writes(volume, updated)
        for offset, data in (invalidation, body):
            volume[offset:offset + len(data)] = data
            self.assertEqual(v6.recover_volume(volume).snapshot, old)
        offset, data = footer
        volume[offset:offset + 20] = data[:20]
        self.assertEqual(v6.recover_volume(volume).snapshot, old)
        volume[offset:offset + len(data)] = data
        commit = v6.recover_volume(volume)
        self.assertEqual((commit.slot, commit.generation), (1, 2))
        self.assertEqual(commit.snapshot.lookup("/build/kernel.bin").data, payload)
        self.assertEqual(commit.snapshot.lookup("/README").data, b"untouched")

        smaller = fixture(payload[:39623])
        invalidation, body, footer = v6.replacement_writes(volume, smaller)
        for offset, data in (invalidation, body):
            volume[offset:offset + len(data)] = data
            self.assertEqual(v6.recover_volume(volume), commit)
        offset, data = footer
        volume[offset:offset + len(data)] = data
        recovered = v6.recover_volume(volume)
        self.assertEqual((recovered.slot, recovered.generation, recovered.snapshot), (0, 3, smaller))

    def test_corrupt_newest_slot_falls_back(self):
        old = fixture(b"previous")
        volume = bytearray(v6.create_volume(old))
        updated = fixture(b"new")
        for offset, data in v6.replacement_writes(volume, updated):
            volume[offset:offset + len(data)] = data
        slot = v6.SLOT_STARTS[1]
        for sector, expected_error in ((v6.DATA_FIRST, "sector checksum"),
                                       (v6.CHECKSUM_FIRST, "checksum table"),
                                       (v6.FOOTER_SECTOR, "footer")):
            with self.subTest(sector=sector):
                damaged = bytearray(volume)
                damaged[slot + sector * v6.SECTOR] ^= 1
                with self.assertRaisesRegex(ValueError, expected_error):
                    v6.decode_slot(damaged[slot:slot + v6.SLOT_BYTES], 1)
                self.assertEqual(v6.recover_volume(damaged).snapshot, old)

    def test_rejects_invalid_geometry_even_with_valid_checksums(self):
        data = bytearray(v6.encode_slot(fixture(b"payload"), 0, 1))
        header = list(v6.HEADER.unpack_from(data))
        header[3] += 1  # Declared directory sector count.
        v6.HEADER.pack_into(data, 0, *header)
        table_start = v6.CHECKSUM_FIRST * v6.SECTOR
        footer_start = v6.FOOTER_SECTOR * v6.SECTOR
        v6.SECTOR_CRC.pack_into(data, table_start, crc32(data[:v6.SECTOR]))
        v6.FOOTER.pack_into(data, footer_start, v6.FOOTER_MAGIC, 0, 1, crc32(data[table_start:footer_start]))
        footer_end = footer_start + v6.FOOTER.size
        v6.SECTOR_CRC.pack_into(data, footer_end, crc32(data[footer_start:footer_end]))
        with self.assertRaisesRegex(ValueError, "geometry"):
            v6.decode_slot(data, 0)

    def test_scope_of_format_and_size_limits(self):
        with self.assertRaisesRegex(ValueError, "65536 bytes"):
            fixture(bytes(65537))
        image = v6.create_volume(fixture(bytes(65536)))
        for damaged in (image[:-1], b"INVSL005" + image[8:], image[:v6.SECTOR] + bytes(2 * v6.SLOT_BYTES)):
            with self.assertRaises(ValueError):
                v6.recover_volume(damaged)
        for other in (b"a", b"b"):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "duplicate committed"):
                v6.recover_volume(v6.MARKER + v6.encode_slot(fixture(b"a"), 0, 1)
                                  + v6.encode_slot(fixture(other), 1, 1))
        exhausted = v6.MARKER + v6.encode_slot(fixture(b"a"), 0, MAX_GENERATION) + bytes(v6.SLOT_BYTES)
        with self.assertRaisesRegex(ValueError, "generation"):
            v6.replacement_writes(exhausted, fixture(b"b"))


if __name__ == "__main__":
    unittest.main()
