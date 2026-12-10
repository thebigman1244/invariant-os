"""Encode and recover detached V6 typed-volume images."""

from dataclasses import dataclass
from struct import Struct
from zlib import crc32

from directory_volume import Entry, EntryType, MAX_OBJECT_ID, RECORD, ROOT, ROOT_ID, path_components
from generations import MAX_GENERATION
from mkvolume import SECTOR, valid_volume_name


MARKER = b"INVSL006".ljust(SECTOR, b"\0")
PAYLOAD_MAGIC = b"INVFS006"
FOOTER_MAGIC = b"INVCOM06"
VERSION = 6
DIRECTORY_SECTORS = 8
PAYLOAD_SECTORS = 2048
MAX_FILE_BYTES = 65536
DATA_FIRST = 1 + DIRECTORY_SECTORS
CHECKSUM_FIRST = DATA_FIRST + PAYLOAD_SECTORS
SECTOR_CRC = Struct("<I")
CHECKSUM_SECTORS = (CHECKSUM_FIRST * SECTOR_CRC.size + SECTOR - 1) // SECTOR
FOOTER_SECTOR = CHECKSUM_FIRST + CHECKSUM_SECTORS
SLOT_BYTES = (FOOTER_SECTOR + 1) * SECTOR
SLOT_STARTS = (SECTOR, SECTOR + SLOT_BYTES)
DISK_BYTES = SECTOR + 2 * SLOT_BYTES
DIRECTORY_BYTES = DIRECTORY_SECTORS * SECTOR
MAX_NODES = DIRECTORY_BYTES // RECORD.size
HEADER = Struct("<8sIQ7I")
FOOTER = Struct("<8sIQI")


def _name_bytes(name):
    try:
        encoded = name.encode("ascii")
    except UnicodeError as error:
        raise ValueError(f"invalid directory component {name!r}") from error
    if not valid_volume_name(encoded):
        raise ValueError(f"invalid directory component {name!r}")
    return encoded


def _extent_sectors(length):
    return (length + SECTOR - 1) // SECTOR


@dataclass(frozen=True)
class Snapshot:
    entries: tuple[Entry, ...] = ()
    next_object_id: int = ROOT_ID + 1

    def __post_init__(self):
        """Validate the typed tree and the exact V6 storage bounds."""
        entries = tuple(self.entries)
        if len(entries) > MAX_NODES:
            raise ValueError("too many V6 directory records")
        if type(self.next_object_id) is not int or not ROOT_ID + 1 <= self.next_object_id <= MAX_OBJECT_ID + 1:
            raise ValueError("invalid next object ID")

        objects = {ROOT_ID: ROOT}
        siblings = set()
        sectors = 0
        for entry in entries:
            if (type(entry.object_id) is not int or type(entry.parent_id) is not int
                    or not ROOT_ID < entry.object_id < self.next_object_id or entry.object_id in objects):
                raise ValueError("invalid or duplicate V6 object ID")
            _name_bytes(entry.name)
            name = (entry.parent_id, entry.name)
            if name in siblings:
                raise ValueError("duplicate name under one parent")
            if not isinstance(entry.kind, EntryType) or not isinstance(entry.data, bytes):
                raise ValueError("invalid entry kind or contents")
            if entry.kind == EntryType.DIRECTORY and entry.data:
                raise ValueError("directory has a data extent")
            if len(entry.data) > MAX_FILE_BYTES:
                raise ValueError(f"file exceeds {MAX_FILE_BYTES} bytes")
            sectors += _extent_sectors(len(entry.data))
            siblings.add(name)
            objects[entry.object_id] = entry
        if sectors > PAYLOAD_SECTORS:
            raise ValueError("files exceed the V6 data area")
        for entry in entries:
            lineage = {entry.object_id}
            parent_id = entry.parent_id
            while parent_id != ROOT_ID:
                parent = objects.get(parent_id)
                if parent is None or parent.kind != EntryType.DIRECTORY:
                    raise ValueError("parent is not a directory")
                if parent_id in lineage:
                    raise ValueError("directory ancestry contains a cycle")
                lineage.add(parent_id)
                parent_id = parent.parent_id
            if len(lineage) > 8:
                raise ValueError("path exceeds the directory depth limit")
        object.__setattr__(self, "entries", tuple(sorted(entries, key=lambda entry: entry.object_id)))

    def lookup(self, path):
        parent = ROOT
        for name in path_components(path):
            if parent.kind != EntryType.DIRECTORY:
                raise NotADirectoryError(path)
            child = next((entry for entry in self.entries
                          if entry.parent_id == parent.object_id and entry.name == name), None)
            if child is None:
                raise FileNotFoundError(path)
            parent = child
        return parent


@dataclass(frozen=True)
class Commit:
    slot: int
    generation: int
    snapshot: Snapshot


def encode_slot(snapshot, slot, generation):
    """Build one complete slot. Keep its footer separate when publishing."""
    if type(slot) is not int or slot not in (0, 1):
        raise ValueError("invalid V6 slot index")
    if type(generation) is not int or not 1 <= generation <= MAX_GENERATION:
        raise ValueError("invalid V6 generation")
    image = bytearray(SLOT_BYTES)
    sectors = memoryview(image)[:CHECKSUM_FIRST * SECTOR]
    table = memoryview(image)[CHECKSUM_FIRST * SECTOR:FOOTER_SECTOR * SECTOR]
    directory = sectors[SECTOR:DATA_FIRST * SECTOR]
    cursor = DATA_FIRST
    for index, entry in enumerate(snapshot.entries):
        lba = cursor if entry.data else 0
        if lba:
            offset = lba * SECTOR
            sectors[offset:offset + len(entry.data)] = entry.data
            cursor += _extent_sectors(len(entry.data))
        RECORD.pack_into(directory, index * RECORD.size, _name_bytes(entry.name), lba,
                         len(entry.data), crc32(entry.data), entry.object_id, entry.parent_id, entry.kind, bytes(11))
    HEADER.pack_into(sectors, 0, PAYLOAD_MAGIC, VERSION, generation,
                     DIRECTORY_SECTORS, PAYLOAD_SECTORS, CHECKSUM_SECTORS, MAX_FILE_BYTES,
                     len(snapshot.entries), snapshot.next_object_id, crc32(directory))
    for lba in range(CHECKSUM_FIRST):
        SECTOR_CRC.pack_into(table, lba * SECTOR_CRC.size, crc32(sectors[lba * SECTOR:(lba + 1) * SECTOR]))
    footer_offset = FOOTER_SECTOR * SECTOR
    FOOTER.pack_into(image, footer_offset, FOOTER_MAGIC, slot, generation, crc32(table))
    SECTOR_CRC.pack_into(image, footer_offset + FOOTER.size, crc32(image[footer_offset:footer_offset + FOOTER.size]))
    return bytes(image)


def _decode_directory(sectors, count, next_id):
    directory = sectors[SECTOR:DATA_FIRST * SECTOR]
    allocated = set()
    entries = []
    for index in range(count):
        name_field, lba, length, checksum, object_id, parent_id, type_code, reserved = RECORD.unpack_from(
            directory, index * RECORD.size)
        name, separator, padding = name_field.partition(b"\0")
        if not separator or any(padding) or not valid_volume_name(name) or any(reserved):
            raise ValueError("invalid V6 record name or padding")
        kind = EntryType(type_code)
        if kind == EntryType.DIRECTORY or length == 0:
            if lba or length or checksum:
                raise ValueError("directory or empty file has extent fields")
            data = b""
        else:
            limit = lba + _extent_sectors(length)
            occupied = range(lba, limit)
            if (length > MAX_FILE_BYTES or not DATA_FIRST <= lba < limit <= CHECKSUM_FIRST
                    or not allocated.isdisjoint(occupied)):
                raise ValueError("invalid or duplicate V6 extent")
            offset = lba * SECTOR
            data = bytes(sectors[offset:offset + length])
            if crc32(data) != checksum or any(sectors[offset + length:limit * SECTOR]):
                raise ValueError("invalid V6 file CRC or padding")
            allocated.update(occupied)
        entries.append(Entry(object_id, parent_id, kind, name.decode("ascii"), data))
    if any(directory[count * RECORD.size:]):
        raise ValueError("unused V6 directory records contain data")
    for lba in range(DATA_FIRST, CHECKSUM_FIRST):
        if lba not in allocated and any(sectors[lba * SECTOR:(lba + 1) * SECTOR]):
            raise ValueError("unallocated V6 sector contains data")
    return Snapshot(tuple(entries), next_id)


def decode_slot(image, slot):
    """Validate a slot before exposing any object records."""
    if len(image) != SLOT_BYTES or type(slot) is not int or slot not in (0, 1):
        raise ValueError("incorrect V6 slot length or index")
    image = memoryview(image)
    sectors = image[:CHECKSUM_FIRST * SECTOR]
    footer_offset = FOOTER_SECTOR * SECTOR
    table = image[CHECKSUM_FIRST * SECTOR:footer_offset]
    footer = image[footer_offset:]
    magic, footer_slot, generation, table_crc = FOOTER.unpack_from(footer)
    footer_crc, = SECTOR_CRC.unpack_from(footer, FOOTER.size)
    if (magic != FOOTER_MAGIC or footer_slot != slot or not 1 <= generation <= MAX_GENERATION
            or footer_crc != crc32(footer[:FOOTER.size]) or any(footer[FOOTER.size + SECTOR_CRC.size:])):
        raise ValueError("invalid V6 commit footer")
    if crc32(table) != table_crc or any(table[CHECKSUM_FIRST * SECTOR_CRC.size:]):
        raise ValueError("invalid V6 sector checksum table")
    for lba in range(CHECKSUM_FIRST):
        expected, = SECTOR_CRC.unpack_from(table, lba * SECTOR_CRC.size)
        if expected != crc32(sectors[lba * SECTOR:(lba + 1) * SECTOR]):
            raise ValueError(f"invalid V6 sector checksum for sector {lba}")
    (magic, version, payload_generation, directory_sectors, data_sectors, checksum_sectors,
     max_file_bytes, count, next_id, directory_crc) = HEADER.unpack_from(sectors)
    geometry = directory_sectors, data_sectors, checksum_sectors, max_file_bytes
    if (magic != PAYLOAD_MAGIC or version != VERSION or payload_generation != generation
            or geometry != (DIRECTORY_SECTORS, PAYLOAD_SECTORS, CHECKSUM_SECTORS, MAX_FILE_BYTES)
            or count > MAX_NODES or any(sectors[HEADER.size:SECTOR])
            or crc32(sectors[SECTOR:DATA_FIRST * SECTOR]) != directory_crc):
        raise ValueError("invalid V6 header, geometry, or directory CRC")
    return Commit(slot, generation, _decode_directory(sectors, count, next_id))


def create_volume(snapshot=Snapshot()):
    """Make a detached image with generation one in slot A."""
    return MARKER + encode_slot(snapshot, 0, 1) + bytes(SLOT_BYTES)


def recover_volume(image):
    """Select the newest fully validated committed snapshot."""
    if len(image) != DISK_BYTES or image[:SECTOR] != MARKER:
        raise ValueError("invalid V6 marker or disk length")
    candidates = []
    for slot, start in enumerate(SLOT_STARTS):
        try:
            commit = decode_slot(memoryview(image)[start:start + SLOT_BYTES], slot)
        except ValueError:
            continue
        candidates.append(commit)
    if not candidates:
        raise ValueError("no valid committed V6 slot")
    if len(candidates) == 2 and candidates[0].generation == candidates[1].generation:
        raise ValueError("duplicate committed V6 generation numbers")
    return max(candidates, key=lambda commit: commit.generation)


def replacement_writes(image, snapshot):
    """Model ordered writes: invalidate footer, write body, publish footer.

    A caller modeling durability must flush after each returned write.
    """
    current = recover_volume(image)
    slot = 1 - current.slot
    start = SLOT_STARTS[slot]
    data = encode_slot(snapshot, slot, current.generation + 1)
    return ((start + FOOTER_SECTOR * SECTOR, bytes(SECTOR)),
            (start, data[:-SECTOR]),
            (start + FOOTER_SECTOR * SECTOR, data[-SECTOR:]))
