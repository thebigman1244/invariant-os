"""Package an installed virtual disk for the native UEFI installer."""

import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from zlib import crc32

from build import ROOT, assemble, pe32_plus
from disk import (
    DISK_SECTORS,
    GPT_LOCATIONS,
    INSTALLED_VOLUME_FIRST_LBA,
    SECTOR_SIZE,
    open_regular_image,
    read_at,
    validate_install_volume,
    installed_gpt_geometry,
    write_disk,
)


PAYLOAD_MAGIC = b"INVINS01"
PAYLOAD_HEADER = struct.Struct("<8sIIII")
PAYLOAD_RECORD = struct.Struct("<Q512s")
MAX_RECORDS = 1024
MAX_PAYLOAD_BYTES = PAYLOAD_HEADER.size + MAX_RECORDS * PAYLOAD_RECORD.size
INSTALL_NAME = b"INSTALL BIN"
READ_SECTORS = 128


def encode_install_payload(installed_image_path: Path) -> bytes:
    """Encode every nonzero sector of a validated fixed-layout disk image."""
    records = bytearray()
    empty_sector = bytes(SECTOR_SIZE)
    with open_regular_image(installed_image_path) as image:
        original = os.fstat(image.fileno())
        intact, volume_size = installed_gpt_geometry(image)
        if intact != len(GPT_LOCATIONS):
            raise ValueError("Installer source requires both installed GPT copies")
        validate_install_volume(read_at(image, INSTALLED_VOLUME_FIRST_LBA, volume_size))

        image.seek(0)
        for start_lba in range(0, DISK_SECTORS, READ_SECTORS):
            sector_count = min(READ_SECTORS, DISK_SECTORS - start_lba)
            block = image.read(sector_count * SECTOR_SIZE)
            if len(block) != sector_count * SECTOR_SIZE:
                raise ValueError("Truncated installer source image")
            for index in range(sector_count):
                offset = index * SECTOR_SIZE
                sector = block[offset:offset + SECTOR_SIZE]
                if sector == empty_sector:
                    continue
                if len(records) == MAX_RECORDS * PAYLOAD_RECORD.size:
                    raise ValueError("Installer source exceeds 1024 nonzero sectors")
                records += PAYLOAD_RECORD.pack(start_lba + index, sector)
        current = os.fstat(image.fileno())
        if (current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (
                original.st_size, original.st_mtime_ns, original.st_ctime_ns):
            raise ValueError("Installer source changed during encoding")

    count = len(records) // PAYLOAD_RECORD.size
    return PAYLOAD_HEADER.pack(PAYLOAD_MAGIC, 1, count, crc32(records), 0) + records


def build_native_media(media_path: Path, installed_image_path: Path, clang: str) -> None:
    """Publish a fresh virtual boot disk containing the EFI installer and its payload."""
    if os.path.lexists(media_path):
        raise FileExistsError(f"Installer media destination already exists: {media_path}")
    build_native_media_from_payload(media_path, encode_install_payload(installed_image_path), clang)


def validate_install_payload(payload: bytes) -> None:
    """Check the sparse payload envelope and canonical sector layout."""
    if not PAYLOAD_HEADER.size <= len(payload) <= MAX_PAYLOAD_BYTES:
        raise ValueError("Invalid installer payload size")
    magic, version, count, digest, reserved = PAYLOAD_HEADER.unpack_from(payload)
    records = memoryview(payload)[PAYLOAD_HEADER.size:]
    if (magic != PAYLOAD_MAGIC or version != 1 or reserved or not 3 <= count <= MAX_RECORDS
            or len(records) != count * PAYLOAD_RECORD.size or crc32(records) != digest):
        raise ValueError("Invalid installer payload header or checksum")

    previous = -1
    zero = bytes(SECTOR_SIZE)
    for lba, sector in PAYLOAD_RECORD.iter_unpack(records):
        if not previous < lba < DISK_SECTORS or sector == zero:
            raise ValueError("Invalid installer payload sector records")
        previous = lba
    first, = struct.unpack_from("<Q", records, 0)
    second, = struct.unpack_from("<Q", records, PAYLOAD_RECORD.size)
    if (first, second, previous) != (0, 1, DISK_SECTORS - 1):
        raise ValueError("Installer payload is missing required disk sectors")


def build_native_media_from_payload(media_path: Path, payload: bytes, clang: str) -> None:
    """Transport an existing sparse payload with the unchanged UEFI installer."""
    if os.path.lexists(media_path):
        raise FileExistsError(f"Installer media destination already exists: {media_path}")
    validate_install_payload(payload)
    with TemporaryDirectory(prefix="invariant-installer-media-") as scratch:
        efi = pe32_plus(assemble(ROOT / "boot" / "installer.s", clang, Path(scratch)))
        write_disk(media_path, efi, payload, root_name=INSTALL_NAME, exclusive=True)
