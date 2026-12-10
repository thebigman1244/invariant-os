import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import disk
from directory_volume import Entry, EntryType, Snapshot, create_volume as create_typed_volume, recover_volume
from generations import create_volume
import install
from language.compiler import compile_source
from mkvolume import volume_image


class InstalledDiskTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.image = self.directory / "installed.raw"
        self.volume = install.default_install_volume()

    def write_image(self, volume=None):
        disk.write_disk(self.image, b"loader", b"kernel",
                        volume=self.volume if volume is None else volume)

    def test_fixed_layout_crc_and_default_apps(self):
        self.write_image()
        self.assertEqual(self.image.stat().st_size, 131072 * 512)
        with self.image.open("rb") as image:
            for location, other, table_location in ((1, 131071, 2), (131071, 1, 131039)):
                image.seek(location * 512)
                header = bytearray(image.read(512))
                self.assertEqual(header[:8], b"EFI PART")
                header_size, saved_crc = struct.unpack_from("<II", header, 12)
                self.assertEqual(header_size, 92)
                struct.pack_into("<I", header, 16, 0)
                self.assertEqual(zlib.crc32(header[:header_size]), saved_crc)
                self.assertEqual(struct.unpack_from("<QQ", header, 24), (location, other))
                self.assertEqual(struct.unpack_from("<Q", header, 72)[0], table_location)
                image.seek(table_location * 512)
                table = image.read(128 * 128)
                self.assertEqual(zlib.crc32(table), struct.unpack_from("<I", header, 88)[0])
                self.assertEqual(struct.unpack_from("<QQ", table, 32), (2048, 129023))
                kind, identity, first, last, attrs, name = struct.unpack_from(
                    "<16s16sQQQ72s", table, 128)
                self.assertEqual(uuid.UUID(bytes_le=kind),
                                 uuid.UUID("0963b5e0-23fa-56e5-aae2-fc1fdf5c0bc9"))
                self.assertEqual(uuid.UUID(bytes_le=identity),
                                 uuid.UUID("0e6c396d-b12d-52f0-81d6-9bb1a5e5e59b"))
                self.assertEqual((first, last, attrs), (129024, 129046, 0))
                self.assertEqual(name.decode("utf-16le").rstrip("\0"), "Invariant Volume")
                self.assertFalse(any(table[256:]))
            image.seek(2048 * 512)
            boot_sector = image.read(512)
            self.assertEqual(struct.unpack_from("<I", boot_sector, 32)[0], 129023 - 2048 + 1)
            image.seek((2048 + 6) * 512)
            self.assertEqual(image.read(512), boot_sector)
        volume = disk.read_installed_volume(self.image)
        self.assertEqual(volume, self.volume)
        slot, snapshot = recover_volume(volume)
        self.assertEqual(slot.generation, 1)
        self.assertEqual(snapshot.lookup("/notes/welcome.txt").data, b"Welcome to Invariant OS.\n")
        self.assertEqual(snapshot.lookup("/app.ivx").data,
                         compile_source("task status { 70 3 add to_status exit }"))
        with self.assertRaises(FileNotFoundError):
            snapshot.lookup("/service.ivx")

    def test_gpt_recovery_requires_independent_copies_and_valid_mbr(self):
        self.write_image()
        with self.image.open("r+b") as image:
            image.seek(512)
            image.write(b"X")
        self.assertEqual(disk.read_installed_volume(self.image), self.volume)
        with self.image.open("r+b") as image:
            image.seek(131039 * 512)
            image.write(b"X")
        with self.assertRaisesRegex(ValueError, "No valid installed GPT copy"):
            disk.read_installed_volume(self.image)
        with self.image.open("r+b") as image:
            image.seek(512)
            image.write(b"E")
        self.assertEqual(disk.read_installed_volume(self.image), self.volume)
        with self.image.open("r+b") as image:
            image.seek(510)
            image.write(b"X")
        with self.assertRaisesRegex(ValueError, "protective MBR"):
            disk.read_installed_volume(self.image)

    def test_checks_partition_identity_even_with_valid_crcs(self):
        self.write_image()
        table = bytearray(disk.gpt_table(installed=True))
        struct.pack_into("<Q", table, 128 + 40, 129047)
        for copies in (disk.GPT_LOCATIONS[:1], disk.GPT_LOCATIONS[1:], disk.GPT_LOCATIONS):
            with self.subTest(copies=copies), self.image.open("r+b") as image:
                disk.write_gpt(image, installed=True)
                for current, alternate, table_lba in copies:
                    disk.write_at(image, table_lba, table)
                    disk.write_at(image, current, disk.gpt_header(current, alternate, table_lba, table))
                image.flush()
                with self.assertRaisesRegex(ValueError, "Conflicting installed GPT geometry"):
                    disk.restore_installed_gpt(image)
                with self.assertRaisesRegex(ValueError, "Conflicting installed GPT geometry"):
                    disk.read_installed_volume(self.image)

    def test_restore_repairs_only_gpt_bytes_from_valid_copy(self):
        self.write_image()
        before = self.image.read_bytes()
        with self.image.open("r+b") as image:
            self.assertFalse(disk.restore_installed_gpt(image))
            image.seek(512 + 16)
            rst = image.read(1)
            image.seek(-1, os.SEEK_CUR)
            image.write(bytes([rst[0] ^ 1]))
            image.flush()
            self.assertTrue(disk.restore_installed_gpt(image))
        self.assertEqual(self.image.read_bytes(), before)

    def test_expanded_gpt_repair_and_conflicting_canonical_layout(self):
        _, snapshot = recover_volume(self.volume)
        volume = create_typed_volume(snapshot, expanded=True)
        self.write_image(volume)
        with self.image.open("r+b") as image:
            self.assertEqual(disk.installed_gpt_geometry(image), (2, len(volume)))
            primary, alternate, table_lba = disk.GPT_LOCATIONS[0]
            standard_table = disk.gpt_table(installed=True)
            disk.write_at(image, table_lba, standard_table)
            disk.write_at(image, primary,
                          disk.gpt_header(primary, alternate, table_lba, standard_table))
            image.flush()
            with self.assertRaisesRegex(ValueError, "Conflicting installed GPT geometry"):
                disk.restore_installed_gpt(image)
            disk.write_at(image, primary, b"X")
            image.flush()
            self.assertEqual(disk.installed_gpt_geometry(image), (1, len(volume)))
            self.assertTrue(disk.restore_installed_gpt(image))
            image.flush()
            self.assertEqual(disk.installed_gpt_geometry(image), (2, len(volume)))
        self.assertEqual(disk.read_installed_volume(self.image), volume)

    def test_legacy_generation_round_trip_and_bad_volume_rejection(self):
        for bad in (volume_image({"test": b"legacy flat"}), self.volume[:-1],
                    self.volume[:1024] + b"x" + self.volume[1025:],
                    create_volume({"test": b"legacy generation"})[:512].ljust(len(self.volume), b"\0")):
            with self.subTest(size=len(bad), marker=bad[:8]):
                with self.assertRaises(ValueError):
                    self.write_image(bad)
                self.assertFalse(self.image.exists())
        legacy = create_volume({"test": b"legacy generation"})
        self.write_image(legacy)
        self.assertEqual(disk.read_installed_volume(self.image), legacy)

    def test_expanded_install_round_trips_an_8192_byte_file(self):
        data = bytes(range(256)) * 32
        tree = Snapshot((Entry(2, 1, EntryType.FILE, "source.iv", data),), 3, expanded=True)
        volume = create_typed_volume(tree, expanded=True)
        self.write_image(volume)
        installed = disk.read_installed_volume(self.image)
        self.assertEqual(installed, volume)
        self.assertEqual(recover_volume(installed)[1].lookup("/source.iv").data, data)

    def test_nonregular_and_wrong_layout_inputs(self):
        disk.write_disk(self.image, b"loader", b"kernel")
        with self.assertRaisesRegex(ValueError, "Conflicting installed GPT geometry"):
            disk.read_installed_volume(self.image)
        alias = self.directory / "alias.raw"
        alias.symlink_to(self.image)
        fifo = self.directory / "fifo.raw"
        os.mkfifo(fifo)
        for path in (alias, fifo, self.directory):
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, "regular file"):
                    disk.read_installed_volume(path)
        self.image.write_bytes(b"truncated")
        with self.assertRaisesRegex(ValueError, "disk size"):
            disk.read_installed_volume(self.image)

    def test_destination_collision_does_not_replace_any_path(self):
        self.image.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.write_image()
        self.assertEqual(self.image.read_bytes(), b"existing")
        self.image.unlink()
        self.image.symlink_to(self.directory / "missing.raw")
        with self.assertRaises(FileExistsError):
            self.write_image()
        self.assertTrue(self.image.is_symlink())
        self.image.unlink()

        original_link = os.link

        def collide(temp, final):
            Path(final).write_bytes(b"appeared")
            original_link(temp, final)

        with patch.object(disk.os, "link", side_effect=collide):
            with self.assertRaises(FileExistsError):
                self.write_image()
        self.assertEqual(self.image.read_bytes(), b"appeared")
        self.assertEqual(list(self.directory.iterdir()), [self.image])

    def test_installer_build_profile_and_supplied_image(self):
        source = self.directory / "source.raw"
        legacy = create_volume({"test": b"legacy generation"})
        source.write_bytes(legacy + b"extra")
        with patch.object(install, "assemble_kernel", return_value=b"kernel") as build_kernel:
            with patch.object(install, "assemble", return_value=b"loader"):
                with self.assertRaisesRegex(ValueError, "complete 23-sector"):
                    install.build_installed_disk(self.image, "compiler", source)
                build_kernel.assert_not_called()
                source.write_bytes(legacy)
                install.build_installed_disk(self.image, "compiler", source)
        build_kernel.assert_called_once()
        self.assertEqual(build_kernel.call_args.args[0], "compiler")
        self.assertEqual(build_kernel.call_args.kwargs, {"console": True, "installed_disk": True})
        self.assertEqual(disk.read_installed_volume(self.image), legacy)
        self.assertEqual(source.read_bytes(), legacy)
