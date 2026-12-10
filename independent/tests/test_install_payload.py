"""Check the hosted transport boundary for a sparse installer payload."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zlib import crc32

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from directory_volume import Entry, EntryType, Snapshot, create_volume
from disk import DISK_SECTORS, SECTOR_SIZE
from install_media import PAYLOAD_HEADER, PAYLOAD_MAGIC, PAYLOAD_RECORD, validate_install_payload
from native_install import read_install_input


def make_payload(sectors):
    records = b"".join(PAYLOAD_RECORD.pack(lba, sector) for lba, sector in sectors)
    return PAYLOAD_HEADER.pack(PAYLOAD_MAGIC, 1, len(sectors), crc32(records), 0) + records


class InstallPayloadTests(unittest.TestCase):
    def setUp(self):
        sector = b"\x01" * SECTOR_SIZE
        self.records = ((0, sector), (1, sector), (DISK_SECTORS - 1, sector))
        self.payload = make_payload(self.records)

    def test_transport_accepts_canonical_envelope_only(self):
        validate_install_payload(self.payload)
        duplicate = self.records[:2] + self.records[1:]
        zero_sector = self.records[:2] + ((5, bytes(SECTOR_SIZE)),) + self.records[2:]
        outside_disk = self.records + ((DISK_SECTORS, self.records[0][1]),)
        bad_crc = self.payload[:-1] + b"\x02"
        for invalid in (bad_crc, self.payload + b"\0", make_payload(duplicate),
                        make_payload(zero_sector), make_payload(outside_disk)):
            with self.subTest(size=len(invalid)):
                with self.assertRaises(ValueError):
                    validate_install_payload(invalid)

    def test_installer_reads_only_the_selected_committed_file(self):
        volume = create_volume(Snapshot((
            Entry(2, 1, EntryType.DIRECTORY, "notes"),
            Entry(3, 2, EntryType.FILE, "INSTALL.BIN", self.payload),
        ), 4, version=5))
        with TemporaryDirectory() as directory:
            typed = Path(directory) / "source.raw"
            raw = Path(directory) / "INSTALL.BIN"
            typed.write_bytes(volume)
            raw.write_bytes(self.payload)
            self.assertEqual(read_install_input(typed, "/notes/INSTALL.BIN"), self.payload)
            self.assertEqual(read_install_input(raw), self.payload)
            with self.assertRaises(ValueError):
                read_install_input(typed, "/notes")
            with self.assertRaises(FileNotFoundError):
                read_install_input(typed, "/absent")
            self.assertEqual(typed.read_bytes(), volume)
