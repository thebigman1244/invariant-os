"""Write the fixed GPT/FAT32 boot disk from build artifacts without mounting it."""

from contextlib import contextmanager
import os
import re
import stat
import struct
import tempfile
import uuid
import zlib
from pathlib import Path
from typing import BinaryIO

from directory_volume import (
    EXPANDED_DISK_SIZE,
    EXPANDED_VOLUME_MARKER,
    LARGE_DISK_SIZE,
    LARGE_VOLUME_MARKER,
    VOLUME_MARKER as TYPED_MARKER,
    recover_volume,
)
from generations import DISK_SIZE as GENERATION_VOLUME_SIZE, committed_slots


SECTOR_SIZE = 512
DISK_SECTORS = 128 * 1024
GPT_ENTRY_COUNT = 128
GPT_ENTRY_SIZE = 128
GPT_TABLE_SECTORS = GPT_ENTRY_COUNT * GPT_ENTRY_SIZE // SECTOR_SIZE
LAST_LBA = DISK_SECTORS - 1
LAST_USABLE_LBA = LAST_LBA - GPT_TABLE_SECTORS - 1
ESP_FIRST_LBA = 2048
ESP_SECTORS = LAST_USABLE_LBA - ESP_FIRST_LBA + 1
ESP_TYPE = uuid.UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b")
DISK_ID = uuid.UUID("7b01c43f-1338-598b-8349-31d836401c61")
ESP_ID = uuid.UUID("2691c69e-0d8b-5edc-bc86-9a2bcf4584bd")
INSTALLED_ESP_LAST_LBA = 129023
INSTALLED_VOLUME_FIRST_LBA = 129024
INSTALLED_VOLUME_LAST_LBA = 129046
INSTALLED_VOLUME_TYPE = uuid.UUID("0963b5e0-23fa-56e5-aae2-fc1fdf5c0bc9")
INSTALLED_VOLUME_ID = uuid.UUID("0e6c396d-b12d-52f0-81d6-9bb1a5e5e59b")
INSTALLED_VOLUME_SIZE = (INSTALLED_VOLUME_LAST_LBA - INSTALLED_VOLUME_FIRST_LBA + 1) * SECTOR_SIZE
INSTALLED_VOLUME_SIZES = (INSTALLED_VOLUME_SIZE, EXPANDED_DISK_SIZE, LARGE_DISK_SIZE)
GPT_LOCATIONS = ((1, LAST_LBA, 2), (LAST_LBA, 1, LAST_LBA - GPT_TABLE_SECTORS))

RESERVED_SECTORS = 32
FAT_COUNT = 2
# Allow one entry per cluster and align the start of the data region to 4 KiB.
FAT_SECTORS = 996
DATA_LBA = ESP_FIRST_LBA + RESERVED_SECTORS + FAT_COUNT * FAT_SECTORS
CLUSTER_COUNT = ESP_SECTORS - RESERVED_SECTORS - FAT_COUNT * FAT_SECTORS
ROOT_CLUSTER, EFI_CLUSTER, BOOT_CLUSTER = 2, 3, 4
FIRST_FILE_CLUSTER = 5
END_OF_CHAIN = 0x0FFFFFFF
VOLUME_LABEL = b"INVARIANT  "
FAT_EPOCH_DATE = 0x0021  # 1980-01-01
KERNEL_NAME = b"KERNEL  BIN"
SHORT_NAME = re.compile(rb"[A-Z0-9_]+")


def write_at(image: BinaryIO, lba: int, data: bytes | bytearray) -> None:
    image.seek(lba * SECTOR_SIZE)
    image.write(data)


def gpt_header(current: int, alternate: int, table_lba: int, table: bytes) -> bytes:
    header = bytearray(SECTOR_SIZE)
    struct.pack_into(
        "<8sIIIIQQQQ16sQIII", header, 0,
        b"EFI PART", 0x00010000, 92, 0, 0, current, alternate,
        2 + GPT_TABLE_SECTORS, LAST_USABLE_LBA, DISK_ID.bytes_le,
        table_lba, GPT_ENTRY_COUNT, GPT_ENTRY_SIZE, zlib.crc32(table),
    )
    struct.pack_into("<I", header, 16, zlib.crc32(header[:92]))
    return bytes(header)


def protective_mbr() -> bytes:
    mbr = bytearray(SECTOR_SIZE)
    struct.pack_into(
        "<B3sB3sII", mbr, 446,
        0, b"\x00\x02\x00", 0xEE, b"\xff\xff\xff", 1, LAST_LBA,
    )
    mbr[510:512] = b"\x55\xaa"
    return bytes(mbr)


def gpt_entry(type_id, identity, first, last, name):
    encoded = name.encode("utf-16le")
    if not 2 + GPT_TABLE_SECTORS <= first <= last <= LAST_USABLE_LBA or len(encoded) > 72:
        raise ValueError("Partition layout exceeds the fixed GPT limits")
    return struct.pack("<16s16sQQQ72s", type_id.bytes_le, identity.bytes_le,
                       first, last, 0, encoded)


def gpt_table(*, installed=False, volume_size=INSTALLED_VOLUME_SIZE):
    esp_last = INSTALLED_ESP_LAST_LBA if installed else LAST_USABLE_LBA
    table = gpt_entry(ESP_TYPE, ESP_ID, ESP_FIRST_LBA, esp_last, "EFI System")
    if installed:
        if (INSTALLED_VOLUME_FIRST_LBA != esp_last + 1
                or volume_size not in INSTALLED_VOLUME_SIZES):
            raise ValueError("Invalid installed volume placement")
        volume_last = INSTALLED_VOLUME_FIRST_LBA + volume_size // SECTOR_SIZE - 1
        table += gpt_entry(INSTALLED_VOLUME_TYPE, INSTALLED_VOLUME_ID,
                           INSTALLED_VOLUME_FIRST_LBA, volume_last,
                           "Invariant Volume")
    return table.ljust(GPT_ENTRY_COUNT * GPT_ENTRY_SIZE, b"\0")


def write_gpt(image: BinaryIO, *, installed=False, volume_size=INSTALLED_VOLUME_SIZE) -> None:
    table = gpt_table(installed=installed, volume_size=volume_size)
    write_at(image, 0, protective_mbr())
    for current, alternate, table_lba in GPT_LOCATIONS:
        write_at(image, table_lba, table)
        write_at(image, current, gpt_header(current, alternate, table_lba, table))


def fat_boot_sector(esp_sectors=ESP_SECTORS) -> bytes:
    boot = bytearray(SECTOR_SIZE)
    boot[:11] = b"\xeb\x58\x90INVARNT "
    struct.pack_into(
        "<HBHBHHBHHHII", boot, 11,
        SECTOR_SIZE, 1, RESERVED_SECTORS, FAT_COUNT, 0, 0, 0xF8, 0,
        63, 255, ESP_FIRST_LBA, esp_sectors,
    )
    struct.pack_into("<IHHIHH", boot, 36, FAT_SECTORS, 0, 0, ROOT_CLUSTER, 1, 6)
    struct.pack_into("<BBBI11s8s", boot, 64, 0x80, 0, 0x29, 0x494E5601,
                     VOLUME_LABEL, b"FAT32   ")
    boot[90:92] = b"\xeb\xfe"
    boot[510:512] = b"\x55\xaa"
    return bytes(boot)


def fat_info(next_cluster: int, cluster_count=CLUSTER_COUNT) -> bytes:
    info = bytearray(SECTOR_SIZE)
    free_count = cluster_count - (next_cluster - ROOT_CLUSTER)
    struct.pack_into("<I", info, 0, 0x41615252)
    struct.pack_into("<III", info, 484, 0x61417272, free_count,
                     next_cluster if free_count else 0xFFFFFFFF)
    struct.pack_into("<I", info, 508, 0xAA550000)
    return bytes(info)


def directory_entry(name: bytes, attributes: int, cluster: int = 0, size: int = 0) -> bytes:
    return struct.pack(
        "<11sBBB7HI", name, attributes, 0, 0, 0, FAT_EPOCH_DATE, FAT_EPOCH_DATE,
        cluster >> 16, 0, FAT_EPOCH_DATE, cluster & 0xFFFF, size,
    )


def write_cluster(image: BinaryIO, cluster: int, data: bytes) -> None:
    write_at(image, DATA_LBA + cluster - ROOT_CLUSTER, data)


def clusters_for(size: int) -> int:
    return (size + SECTOR_SIZE - 1) // SECTOR_SIZE


def write_fat(image: BinaryIO, loader: bytes, kernel: bytes | None,
              *, esp_sectors=ESP_SECTORS, root_name=KERNEL_NAME) -> None:
    base = root_name[:8].rstrip(b" ")
    extension = root_name[8:].rstrip(b" ")
    if (len(root_name) != 11 or root_name == b"EFI        "
            or not SHORT_NAME.fullmatch(base)
            or (extension and not SHORT_NAME.fullmatch(extension))):
        raise ValueError("Invalid FAT short root file name")
    cluster_count = esp_sectors - RESERVED_SECTORS - FAT_COUNT * FAT_SECTORS
    if not 65525 <= cluster_count <= FAT_SECTORS * SECTOR_SIZE // 4 - ROOT_CLUSTER:
        raise ValueError("EFI System Partition does not fit the fixed FAT32 layout")
    loader_clusters = clusters_for(len(loader))
    kernel_clusters = clusters_for(len(kernel)) if kernel is not None else 0
    next_cluster = FIRST_FILE_CLUSTER + loader_clusters + kernel_clusters
    if next_cluster > cluster_count + ROOT_CLUSTER:
        raise ValueError("Boot files exceed the EFI System Partition capacity")

    boot = fat_boot_sector(esp_sectors)
    info = fat_info(next_cluster, cluster_count)
    for offset in (0, 6):
        write_at(image, ESP_FIRST_LBA + offset, boot)
        write_at(image, ESP_FIRST_LBA + offset + 1, info)

    fat = bytearray(FAT_SECTORS * SECTOR_SIZE)
    struct.pack_into("<5I", fat, 0, 0x0FFFFFF8, END_OF_CHAIN,
                     END_OF_CHAIN, END_OF_CHAIN, END_OF_CHAIN)
    kernel_start = FIRST_FILE_CLUSTER + loader_clusters
    for start, stop in ((FIRST_FILE_CLUSTER, kernel_start), (kernel_start, next_cluster)):
        for cluster in range(start, stop):
            following = cluster + 1 if cluster + 1 < stop else END_OF_CHAIN
            struct.pack_into("<I", fat, cluster * 4, following)
    for copy in range(FAT_COUNT):
        write_at(image, ESP_FIRST_LBA + RESERVED_SECTORS + copy * FAT_SECTORS, fat)

    root = directory_entry(VOLUME_LABEL, 0x08) + directory_entry(b"EFI        ", 0x10, EFI_CLUSTER)
    if kernel is not None:
        root += directory_entry(root_name, 0x20, kernel_start if kernel_clusters else 0,
                                len(kernel))
    write_cluster(image, ROOT_CLUSTER, root)
    write_cluster(image, EFI_CLUSTER,
                  directory_entry(b".          ", 0x10, EFI_CLUSTER)
                  + directory_entry(b"..         ", 0x10)
                  + directory_entry(b"BOOT       ", 0x10, BOOT_CLUSTER))
    write_cluster(image, BOOT_CLUSTER,
                  directory_entry(b".          ", 0x10, BOOT_CLUSTER)
                  + directory_entry(b"..         ", 0x10, EFI_CLUSTER)
                  + directory_entry(b"BOOTX64 EFI", 0x20, FIRST_FILE_CLUSTER, len(loader)))
    write_cluster(image, FIRST_FILE_CLUSTER, loader)
    if kernel:
        write_cluster(image, kernel_start, kernel)


@contextmanager
def open_regular_image(path: Path):
    """Open a regular image without following a final-component symlink."""
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("The image input must be a regular file")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as image:
        if not stat.S_ISREG(os.fstat(image.fileno()).st_mode):
            raise ValueError("The image input must be a regular file")
        yield image


def read_at(image: BinaryIO, lba: int, length: int) -> bytes:
    image.seek(lba * SECTOR_SIZE)
    return image.read(length)


def installed_gpt_geometry(image: BinaryIO) -> tuple[int, int]:
    """Return intact copy count and agreed volume size. Reject valid conflicts."""
    if os.fstat(image.fileno()).st_size != DISK_SECTORS * SECTOR_SIZE:
        raise ValueError("Invalid installed disk size")
    if read_at(image, 0, SECTOR_SIZE) != protective_mbr():
        raise ValueError("Invalid installed protective MBR")
    layouts = {gpt_table(installed=True, volume_size=size): size for size in INSTALLED_VOLUME_SIZES}
    expected = next(iter(layouts))
    intact = 0
    volume_size = 0
    for current, alternate, table_lba in GPT_LOCATIONS:
        header = read_at(image, current, SECTOR_SIZE)
        if len(header) != SECTOR_SIZE:
            continue
        size, saved_crc = struct.unpack_from("<II", header, 12)
        if not 92 <= size <= SECTOR_SIZE:
            continue
        check = bytearray(header[:size])
        struct.pack_into("<I", check, 16, 0)
        if zlib.crc32(check) != saved_crc:
            continue
        canonical = gpt_header(current, alternate, table_lba, expected)
        if header[:16] != canonical[:16] or header[20:88] != canonical[20:88]:
            raise ValueError("Conflicting installed GPT geometry")
        table = read_at(image, table_lba, len(expected))
        if len(table) != len(expected) or zlib.crc32(table) != struct.unpack_from("<I", header, 88)[0]:
            continue
        size = layouts.get(table)
        if size is None:
            raise ValueError("Conflicting installed GPT geometry")
        if not any(header[92:]):
            if intact and size != volume_size:
                raise ValueError("Conflicting installed GPT geometry")
            volume_size = size
            intact += 1
    if intact == 0:
        raise ValueError("No valid installed GPT copy")
    return intact, volume_size


def validate_installed_gpt(image: BinaryIO) -> int:
    """Return the number of intact copies, rejecting conflicting valid metadata."""
    intact, _ = installed_gpt_geometry(image)
    return intact


def restore_installed_gpt(image: BinaryIO) -> bool:
    """Restore damaged GPT metadata only on a caller-owned writable copy."""
    intact, volume_size = installed_gpt_geometry(image)
    if intact == len(GPT_LOCATIONS):
        return False
    write_gpt(image, installed=True, volume_size=volume_size)
    return True


def read_installed_volume(image_path: Path) -> bytes:
    """Verify the fixed installed GPT layout and extract its generation volume."""
    with open_regular_image(image_path) as image:
        _, volume_size = installed_gpt_geometry(image)
        volume = read_at(image, INSTALLED_VOLUME_FIRST_LBA, volume_size)
        if len(volume) != volume_size:
            raise ValueError("Truncated installed data partition")
        return volume


def validate_install_volume(volume: bytes) -> None:
    if len(volume) not in INSTALLED_VOLUME_SIZES:
        raise ValueError("Installed volume must be a complete 23-sector, 135-sector, or 247-sector generation image")
    if volume[:SECTOR_SIZE] in (TYPED_MARKER, EXPANDED_VOLUME_MARKER, LARGE_VOLUME_MARKER):
        recover_volume(volume)
    elif len(volume) != GENERATION_VOLUME_SIZE or not committed_slots(volume, validate_payloads=True):
        raise ValueError("Installed volume has no valid committed generation")


def write_disk(path: Path, loader: bytes, kernel: bytes | None, *, volume: bytes | None = None,
               root_name: bytes = KERNEL_NAME, exclusive: bool = False) -> None:
    """Write a deterministic boot disk, or publish a new installed disk with a volume."""
    if not loader:
        raise ValueError("The EFI loader is empty")
    installed = volume is not None
    esp_sectors = ESP_SECTORS
    if installed or exclusive:
        if os.path.lexists(path):
            raise FileExistsError(f"Disk image destination already exists: {path}")
    elif path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("The disk image destination must be a regular file")
    if installed:
        if not kernel:
            raise ValueError("Installed disk requires a kernel")
        validate_install_volume(volume)
        esp_sectors = INSTALLED_ESP_LAST_LBA - ESP_FIRST_LBA + 1

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as image:
            temporary = Path(image.name)
            image.truncate(DISK_SECTORS * SECTOR_SIZE)
            write_gpt(image, installed=installed, volume_size=len(volume) if installed else INSTALLED_VOLUME_SIZE)
            write_fat(image, loader, kernel, esp_sectors=esp_sectors, root_name=root_name)
            if installed:
                write_at(image, INSTALLED_VOLUME_FIRST_LBA, volume)
            if installed or exclusive:
                image.flush()
                os.fsync(image.fileno())
        if installed or exclusive:
            os.link(temporary, path)
        else:
            temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
