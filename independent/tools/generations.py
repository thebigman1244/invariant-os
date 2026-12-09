"""Build and verify recoverable Invariant volume generations."""

from dataclasses import dataclass
import struct
from zlib import crc32

from mkvolume import SECTOR, volume_image

VOLUME_MARKER = b"INVSL002".ljust(SECTOR, b"\0")
FOOTER_MAGIC = b"INVCOM02"
SLOT_SECTORS = 10
SLOT_SIZE = SECTOR * SLOT_SECTORS
SLOT_STARTS = (SECTOR, SECTOR * 12)
DISK_SIZE = SECTOR * 23
MAX_GENERATION = (1 << 63) - 1
FOOTER_FIELDS = struct.Struct("<8sQ10I")


@dataclass(frozen=True)
class Slot:
    offset: int
    generation: int


def slot_payload(files):
    return volume_image(files).ljust(SLOT_SIZE, b"\0")


def sector_checksums(payload):
    return tuple(crc32(payload[offset:offset + SECTOR])
                 for offset in range(0, SLOT_SIZE, SECTOR))


def slot_footer(generation, payload):
    fields = FOOTER_FIELDS.pack(FOOTER_MAGIC, generation, *sector_checksums(payload))
    return (fields + struct.pack("<I", crc32(fields))).ljust(SECTOR, b"\0")


def create_volume(files):
    payload = slot_payload(files)
    return (VOLUME_MARKER + payload + slot_footer(1, payload)).ljust(DISK_SIZE, b"\0")


def committed_slots(image):
    if len(image) != DISK_SIZE or image[:SECTOR] != VOLUME_MARKER:
        raise ValueError("expected an Invariant generation volume")
    slots = []
    for offset in SLOT_STARTS:
        footer = image[offset + SLOT_SIZE:offset + SLOT_SIZE + SECTOR]
        magic, generation, *sectors = FOOTER_FIELDS.unpack_from(footer)
        saved_crc, = struct.unpack_from("<I", footer, FOOTER_FIELDS.size)
        if (magic != FOOTER_MAGIC or not 1 <= generation <= MAX_GENERATION
                or saved_crc != crc32(footer[:FOOTER_FIELDS.size])
                or any(footer[FOOTER_FIELDS.size + 4:])):
            continue
        if tuple(sectors) == sector_checksums(image[offset:offset + SLOT_SIZE]):
            slots.append(Slot(offset, generation))
    if len(slots) == 2 and slots[0].generation == slots[1].generation:
        raise ValueError("volume contains duplicate committed generation numbers")
    return sorted(slots, key=lambda slot: slot.generation, reverse=True)


def validate_inner_volume(payload):
    """Require the host formatter's canonical inner image before replacement."""
    magic, version, count, _ = struct.unpack_from("<8sIII", payload)
    if magic != b"INVFS001" or version != 1 or count > 8:
        raise ValueError("invalid inner volume metadata")
    files = {}
    for index in range(count):
        name, lba, length, _ = struct.unpack_from("<32sQII", payload, SECTOR + 64 * index)
        if not 2 <= lba < SLOT_SECTORS or not 1 <= length <= SECTOR:
            raise ValueError("invalid inner file extent")
        name = name.split(b"\0", 1)[0].decode("ascii")
        start = lba * SECTOR
        files[name] = payload[start:start + length]
    if slot_payload(files) != payload:
        raise ValueError("inner volume is not in the host formatter's canonical layout")


def replacement_writes(image, files):
    """Return payload and commit-sector writes in durability order.

    A block writer must flush the completed payload before writing the
    commit sector, then flush the commit sector before acknowledging it.
    """
    slots = committed_slots(image)
    if not slots or slots[0].generation == MAX_GENERATION:
        raise ValueError("volume has no usable generation counter")
    for slot in slots:
        validate_inner_volume(image[slot.offset:slot.offset + SLOT_SIZE])
    inactive = SLOT_STARTS[1] if slots[0].offset == SLOT_STARTS[0] else SLOT_STARTS[0]
    payload = slot_payload(files)
    footer = slot_footer(slots[0].generation + 1, payload)
    return (inactive, payload), (inactive + SLOT_SIZE, footer)


def replace_volume(image, files):
    updated = bytearray(image)
    for offset, payload in replacement_writes(image, files):
        updated[offset:offset + len(payload)] = payload
    return bytes(updated)
