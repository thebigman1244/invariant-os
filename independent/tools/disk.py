"""Write the fixed GPT/FAT32 boot disk from build artifacts without mounting it."""

import struct
import tempfile
import uuid
import zlib
from pathlib import Path
from typing import BinaryIO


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


def write_gpt(image: BinaryIO) -> None:
    mbr = bytearray(SECTOR_SIZE)
    struct.pack_into(
        "<B3sB3sII", mbr, 446,
        0, b"\x00\x02\x00", 0xEE, b"\xff\xff\xff", 1, LAST_LBA,
    )
    mbr[510:512] = b"\x55\xaa"
    write_at(image, 0, mbr)

    table = struct.pack(
        "<16s16sQQQ72s", ESP_TYPE.bytes_le, ESP_ID.bytes_le,
        ESP_FIRST_LBA, LAST_USABLE_LBA, 0, "EFI System".encode("utf-16le"),
    ).ljust(GPT_ENTRY_COUNT * GPT_ENTRY_SIZE, b"\0")
    for current, alternate, table_lba in ((1, LAST_LBA, 2),
                                          (LAST_LBA, 1, LAST_LBA - GPT_TABLE_SECTORS)):
        write_at(image, table_lba, table)
        write_at(image, current, gpt_header(current, alternate, table_lba, table))


def fat_boot_sector() -> bytes:
    boot = bytearray(SECTOR_SIZE)
    boot[:11] = b"\xeb\x58\x90INVARNT "
    struct.pack_into(
        "<HBHBHHBHHHII", boot, 11,
        SECTOR_SIZE, 1, RESERVED_SECTORS, FAT_COUNT, 0, 0, 0xF8, 0,
        63, 255, ESP_FIRST_LBA, ESP_SECTORS,
    )
    struct.pack_into("<IHHIHH", boot, 36, FAT_SECTORS, 0, 0, ROOT_CLUSTER, 1, 6)
    struct.pack_into("<BBBI11s8s", boot, 64, 0x80, 0, 0x29, 0x494E5601,
                     VOLUME_LABEL, b"FAT32   ")
    boot[90:92] = b"\xeb\xfe"
    boot[510:512] = b"\x55\xaa"
    return bytes(boot)


def fat_info(next_cluster: int) -> bytes:
    info = bytearray(SECTOR_SIZE)
    free_count = CLUSTER_COUNT - (next_cluster - ROOT_CLUSTER)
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


def write_fat(image: BinaryIO, loader: bytes, kernel: bytes | None) -> None:
    loader_clusters = clusters_for(len(loader))
    kernel_clusters = clusters_for(len(kernel)) if kernel is not None else 0
    next_cluster = FIRST_FILE_CLUSTER + loader_clusters + kernel_clusters
    if next_cluster > CLUSTER_COUNT + ROOT_CLUSTER:
        raise ValueError("Boot files exceed the EFI System Partition capacity")

    boot = fat_boot_sector()
    info = fat_info(next_cluster)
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
        root += directory_entry(b"KERNEL  BIN", 0x20, kernel_start if kernel_clusters else 0,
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


def write_disk(path: Path, loader: bytes, kernel: bytes | None) -> None:
    """Replace a regular output file with a deterministic raw disk image."""
    if not loader:
        raise ValueError("The EFI loader is empty")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("The disk image destination must be a regular file")

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as image:
            temporary = Path(image.name)
            image.truncate(DISK_SECTORS * SECTOR_SIZE)
            write_gpt(image)
            write_fat(image, loader, kernel)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
