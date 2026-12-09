import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import disk
from install import default_install_volume
import install_media


class InstallMediaTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.source = self.directory / "reference.raw"
        self.media = self.directory / "media.raw"
        self.loader = b"BOOT" + bytes(512)
        disk.write_disk(self.source, self.loader, b"KERNEL" + bytes(512),
                        volume=default_install_volume())

    def test_payload_reconstructs_every_sector(self):
        payload = install_media.encode_install_payload(self.source)
        magic, version, count, checksum, reserved = struct.unpack_from("<8sIIII", payload)
        self.assertEqual((magic, version, reserved), (b"INVINS01", 1, 0))
        self.assertTrue(0 < count <= 1024)
        records = payload[24:]
        self.assertEqual(len(records), count * 520)
        self.assertEqual(zlib.crc32(records), checksum)
        with self.source.open("rb") as image:
            source_digest = hashlib.file_digest(image, "sha256").digest()
        rebuilt = hashlib.sha256()
        next_lba = 0
        for lba, data in struct.iter_unpack("<Q512s", records):
            if next_lba == 0:
                self.assertEqual(lba, 0)
            self.assertTrue(next_lba <= lba < 131072)
            self.assertTrue(any(data))
            rebuilt.update(bytes((lba - next_lba) * 512))
            rebuilt.update(data)
            next_lba = lba + 1
        rebuilt.update(bytes((131072 - next_lba) * 512))
        self.assertEqual(rebuilt.digest(), source_digest)

    def test_media_has_efi_and_root_payload_in_fat(self):
        installer_code = b"native installer"
        with patch.object(install_media, "assemble", return_value=installer_code) as assemble:
            install_media.build_native_media(self.media, self.source, "test-clang")
        self.assertEqual(assemble.call_args.args[:2],
                         (install_media.ROOT / "boot" / "installer.s", "test-clang"))

        def read_entry(image, entry):
            _, attributes = struct.unpack_from("<11sB", entry)
            self.assertEqual(attributes, 0x20)
            high, = struct.unpack_from("<H", entry, 20)
            low, size = struct.unpack_from("<HI", entry, 26)
            cluster = (high << 16) | low
            chunks = bytearray()
            while len(chunks) < size:
                chunks.extend(disk.read_at(image, disk.DATA_LBA + cluster - 2, 512))
                image.seek((disk.ESP_FIRST_LBA + disk.RESERVED_SECTORS) * 512 + 4 * cluster)
                cluster, = struct.unpack("<I", image.read(4))
            self.assertEqual(cluster, disk.END_OF_CHAIN)
            return bytes(chunks[:size])

        with self.media.open("rb") as image:
            root = disk.read_at(image, disk.DATA_LBA, 512)
            boot = disk.read_at(image, disk.DATA_LBA + 2, 512)
            self.assertEqual(root[64:75], b"INSTALL BIN")
            self.assertEqual(boot[64:75], b"BOOTX64 EFI")
            self.assertEqual(read_entry(image, root[64:96]),
                             install_media.encode_install_payload(self.source))
            self.assertEqual(read_entry(image, boot[64:96]), install_media.pe32_plus(installer_code))

    def test_invalid_reference_stops_before_assembly(self):
        with self.source.open("r+b") as image:
            image.seek(disk.LAST_LBA * 512)
            image.write(b"X")
        with patch.object(install_media, "assemble") as assemble:
            with self.assertRaisesRegex(ValueError, "both installed GPT copies"):
                install_media.build_native_media(self.media, self.source, "unused")
            assemble.assert_not_called()
        self.assertFalse(self.media.exists())
        with self.source.open("r+b") as image:
            image.seek(disk.LAST_LBA * 512)
            image.write(b"E")
            image.seek(disk.INSTALLED_VOLUME_FIRST_LBA * 512)
            image.write(b"X")
        with self.assertRaisesRegex(ValueError, "generation volume"):
            install_media.encode_install_payload(self.source)
        with self.source.open("r+b") as image:
            image.truncate(131072 * 512 - 1)
        with self.assertRaisesRegex(ValueError, "disk size"):
            install_media.encode_install_payload(self.source)

    def test_oversized_sparse_payload_rejected(self):
        with self.source.open("r+b") as image:
            disk.write_at(image, 10000, b"x" * (1025 * 512))
        with self.assertRaisesRegex(ValueError, "1024 nonzero sectors"):
            install_media.encode_install_payload(self.source)

    def test_media_destination_collision(self):
        self.media.symlink_to(self.source)
        with patch.object(install_media, "assemble") as assemble:
            with self.assertRaises(FileExistsError):
                install_media.build_native_media(self.media, self.source, "unused")
            assemble.assert_not_called()
        self.assertTrue(self.media.is_symlink())
        self.assertEqual(disk.read_installed_volume(self.source), default_install_volume())

        self.media.unlink()
        real_link = disk.os.link

        def collide(temporary, final):
            final.write_bytes(b"appeared")
            real_link(temporary, final)

        with patch.object(disk.os, "link", side_effect=collide):
            with self.assertRaises(FileExistsError):
                disk.write_disk(self.media, b"efi", b"payload",
                                root_name=b"INSTALL BIN", exclusive=True)
        self.assertEqual(self.media.read_bytes(), b"appeared")
        self.assertEqual(set(self.directory.iterdir()), {self.media, self.source})
