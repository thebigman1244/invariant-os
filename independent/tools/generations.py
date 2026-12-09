"""Build and verify recoverable Invariant volume generations."""

from dataclasses import dataclass
import struct
from zlib import crc32

from mkvolume import MAX_FILES, SECTOR, valid_volume_name, volume_image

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


def committed_slots(image, *, validate_payloads=False):
    validator = validate_inner_volume if validate_payloads else None
    return find_committed_slots(image, VOLUME_MARKER, validator)


def find_committed_slots(image, volume_marker, validate_payload):
    """Verify the shared sector and footer layout before selecting a slot."""
    if len(image) != DISK_SIZE or image[:SECTOR] != volume_marker:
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
        payload = image[offset:offset + SLOT_SIZE]
        if tuple(sectors) != sector_checksums(payload):
            continue
        if validate_payload is not None:
            try:
                validate_payload(payload)
            except ValueError:
                continue
        slots.append(Slot(offset, generation))
    if len(slots) == 2 and slots[0].generation == slots[1].generation:
        raise ValueError("volume contains duplicate committed generation numbers")
    return sorted(slots, key=lambda slot: slot.generation, reverse=True)


def validate_inner_volume(payload):
    """Check the same directory and payload invariants as the guest."""
    magic, version, count, directory_crc = struct.unpack_from("<8sIII", payload)
    directory = payload[SECTOR:2 * SECTOR]
    if (magic != b"INVFS001" or version != 1 or count > MAX_FILES
            or any(payload[20:SECTOR]) or crc32(directory) != directory_crc
            or any(directory[count * 64:])):
        raise ValueError("invalid inner volume metadata")
    names = set()
    allocated = set()
    for index in range(count):
        entry = directory[index * 64:(index + 1) * 64]
        name_field, lba, length, data_crc = struct.unpack_from("<32sQII", entry)
        name, separator, padding = name_field.partition(b"\0")
        if (not separator or any(padding) or not valid_volume_name(name) or name in names
                or not 2 <= lba < SLOT_SECTORS or not 1 <= length <= SECTOR
                or lba in allocated or any(entry[48:])):
            raise ValueError("invalid inner directory entry")
        sector = payload[lba * SECTOR:(lba + 1) * SECTOR]
        if crc32(sector[:length]) != data_crc or any(sector[length:]):
            raise ValueError("invalid inner file data")
        names.add(name)
        allocated.add(lba)
    for lba in range(2, SLOT_SECTORS):
        if lba not in allocated and any(payload[lba * SECTOR:(lba + 1) * SECTOR]):
            raise ValueError("unused inner data sector contains bytes")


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
