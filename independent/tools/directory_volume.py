"""Host codec for typed Invariant directory volumes."""

from dataclasses import dataclass
from enum import IntEnum
import struct
from zlib import crc32

from generations import (
    DISK_SIZE,
    MAX_GENERATION,
    SLOT_SECTORS,
    SLOT_SIZE,
    SLOT_STARTS,
    Slot,
    find_committed_slots,
    slot_footer,
)
from mkvolume import SECTOR, valid_volume_name

VOLUME_MARKER = b"INVSL003".ljust(SECTOR, b"\0")
PAYLOAD_MAGIC = b"INVFS003"
HEADER = struct.Struct("<8sIIII")
RECORD = struct.Struct("<32sQIIHHB11s")
ROOT_ID = 1
MAX_OBJECT_ID = 0xffff
MAX_NODES = SECTOR // RECORD.size
DATA_FIRST_LBA = 2
DATA_SECTORS = SLOT_SECTORS - DATA_FIRST_LBA
MAX_FILE_BYTES = DATA_SECTORS * SECTOR


class EntryType(IntEnum):
    DIRECTORY = 1
    FILE = 2


@dataclass(frozen=True)
class Entry:
    object_id: int
    parent_id: int
    kind: EntryType
    name: str
    data: bytes = b""


ROOT = Entry(ROOT_ID, 0, EntryType.DIRECTORY, "")


@dataclass(frozen=True)
class Snapshot:
    entries: tuple[Entry, ...] = ()
    next_object_id: int = ROOT_ID + 1

    def __post_init__(self):
        object.__setattr__(self, "entries", tuple(self.entries))
        _validate_tree(self)

    def lookup(self, path: str) -> Entry:
        """Resolve a validated root-relative absolute path."""
        current = ROOT
        for name in path_components(path):
            if current.kind != EntryType.DIRECTORY:
                raise NotADirectoryError(path)
            child = next((entry for entry in self.entries
                          if entry.parent_id == current.object_id and entry.name == name), None)
            if child is None:
                raise FileNotFoundError(path)
            current = child
        return current


def _encode_name(name: str) -> bytes:
    try:
        encoded = name.encode("ascii")
    except UnicodeEncodeError as error:
        raise ValueError(f"invalid directory component: {name!r}") from error
    if not valid_volume_name(encoded):
        raise ValueError(f"invalid directory component: {name!r}")
    return encoded


def path_components(path: str) -> tuple[str, ...]:
    if path == "/":
        return ()
    if not path.startswith("/") or len(path) > 32 * MAX_NODES:
        raise ValueError("path must be absolute and fit the volume")
    components = tuple(path[1:].split("/"))
    if len(components) > MAX_NODES:
        raise ValueError("path exceeds the directory depth limit")
    for name in components:
        _encode_name(name)
    return components


def _extent_sectors(length: int) -> int:
    return (length + SECTOR - 1) // SECTOR


def _validate_tree(snapshot):
    if len(snapshot.entries) > MAX_NODES:
        raise ValueError("volume contains too many directory records")
    if (type(snapshot.next_object_id) is not int
            or not ROOT_ID + 1 <= snapshot.next_object_id <= MAX_OBJECT_ID + 1):
        raise ValueError("invalid next object ID")
    objects = {ROOT_ID: ROOT}
    siblings = set()
    data_sectors = 0
    for entry in snapshot.entries:
        if (type(entry.object_id) is not int or type(entry.parent_id) is not int
                or not ROOT_ID < entry.object_id < snapshot.next_object_id or entry.object_id in objects):
            raise ValueError("invalid or duplicate object ID")
        _encode_name(entry.name)
        sibling = (entry.parent_id, entry.name)
        if sibling in siblings:
            raise ValueError("duplicate name under one parent")
        if not isinstance(entry.kind, EntryType):
            raise ValueError("unknown directory record type")
        if not isinstance(entry.data, bytes):
            raise ValueError("file contents must be immutable bytes")
        if len(entry.data) > MAX_FILE_BYTES:
            raise ValueError(f"file exceeds {MAX_FILE_BYTES} bytes")
        if entry.kind == EntryType.DIRECTORY and entry.data:
            raise ValueError("directory has a data extent")
        siblings.add(sibling)
        objects[entry.object_id] = entry
        data_sectors += _extent_sectors(len(entry.data))
    if data_sectors > DATA_SECTORS:
        raise ValueError(f"files exceed the {DATA_SECTORS}-sector data area")

    for entry in snapshot.entries:
        visited = {entry.object_id}
        parent_id = entry.parent_id
        while parent_id != ROOT_ID:
            parent = objects.get(parent_id)
            if parent is None or parent.kind != EntryType.DIRECTORY:
                raise ValueError("parent does not identify a directory")
            if parent_id in visited:
                raise ValueError("directory ancestry contains a cycle")
            visited.add(parent_id)
            parent_id = parent.parent_id


def encode_payload(snapshot: Snapshot) -> bytes:
    directory = bytearray(SECTOR)
    data = bytearray()
    for index, entry in enumerate(sorted(snapshot.entries, key=lambda entry: entry.object_id)):
        if entry.data:
            lba = DATA_FIRST_LBA + len(data) // SECTOR
            extent_bytes = _extent_sectors(len(entry.data)) * SECTOR
            data.extend(entry.data.ljust(extent_bytes, b"\0"))
        else:
            lba = 0
        RECORD.pack_into(directory, index * RECORD.size, _encode_name(entry.name), lba,
                         len(entry.data), crc32(entry.data), entry.object_id, entry.parent_id,
                         entry.kind, bytes(11))
    header = HEADER.pack(PAYLOAD_MAGIC, 3, len(snapshot.entries), crc32(directory),
                         snapshot.next_object_id)
    payload = header.ljust(SECTOR, b"\0") + directory + data
    return payload.ljust(SLOT_SIZE, b"\0")


def decode_payload(payload: bytes) -> Snapshot:
    if len(payload) != SLOT_SIZE:
        raise ValueError("incorrect directory payload length")
    magic, version, count, directory_crc, next_id = HEADER.unpack_from(payload)
    directory = payload[SECTOR:2 * SECTOR]
    if (magic != PAYLOAD_MAGIC or version != 3 or count > MAX_NODES
            or any(payload[HEADER.size:SECTOR]) or crc32(directory) != directory_crc
            or any(directory[count * RECORD.size:])):
        raise ValueError("invalid directory payload header or table")
    allocated = set()
    entries = []
    for index in range(count):
        name_field, lba, length, data_crc, object_id, parent_id, kind, reserved = RECORD.unpack_from(
            directory, index * RECORD.size)
        name, separator, padding = name_field.partition(b"\0")
        if not separator or any(padding) or not valid_volume_name(name) or any(reserved):
            raise ValueError("invalid name or padding in directory record")
        kind = EntryType(kind)
        if kind == EntryType.DIRECTORY or length == 0:
            if lba or length or data_crc:
                raise ValueError("directory or empty file has extent fields")
            contents = b""
        else:
            stop_lba = lba + _extent_sectors(length)
            extent_lbas = range(lba, stop_lba)
            if (not DATA_FIRST_LBA <= lba < stop_lba <= SLOT_SECTORS
                    or not allocated.isdisjoint(extent_lbas)):
                raise ValueError("duplicate or invalid file extent")
            extent = payload[lba * SECTOR:stop_lba * SECTOR]
            contents = bytes(extent[:length])
            if crc32(contents) != data_crc or any(extent[length:]):
                raise ValueError("incorrect file CRC or padding")
            allocated.update(extent_lbas)
        entries.append(Entry(object_id, parent_id, kind, name.decode("ascii"), contents))
    for lba in range(DATA_FIRST_LBA, SLOT_SECTORS):
        if lba not in allocated and any(payload[lba * SECTOR:(lba + 1) * SECTOR]):
            raise ValueError("unallocated sector contains data")
    return Snapshot(tuple(sorted(entries, key=lambda entry: entry.object_id)), next_id)


def create_volume(snapshot: Snapshot) -> bytes:
    payload = encode_payload(snapshot)
    image = VOLUME_MARKER + payload + slot_footer(1, payload)
    return image.ljust(DISK_SIZE, b"\0")


def recover_volume(image: bytes) -> tuple[Slot, Snapshot]:
    slots = find_committed_slots(image, VOLUME_MARKER, decode_payload)
    if not slots:
        raise ValueError("volume has no valid committed directory snapshot")
    active = slots[0]
    payload = image[active.offset:active.offset + SLOT_SIZE]
    return active, decode_payload(payload)


def replacement_writes(image: bytes, snapshot: Snapshot) -> tuple[tuple[int, bytes], tuple[int, bytes]]:
    """Return inactive payload then footer writes, with a flush after each."""
    active, previous = recover_volume(image)
    if active.generation == MAX_GENERATION:
        raise ValueError("generation number exhausted")
    if snapshot.next_object_id < previous.next_object_id:
        raise ValueError("next object ID moved backwards")
    previous_types = {entry.object_id: entry.kind for entry in previous.entries}
    for entry in snapshot.entries:
        if entry.object_id < previous.next_object_id and previous_types.get(entry.object_id) != entry.kind:
            raise ValueError("object ID was reused or changed type")
    inactive = next(offset for offset in SLOT_STARTS if offset != active.offset)
    payload = encode_payload(snapshot)
    footer = slot_footer(active.generation + 1, payload)
    return (inactive, payload), (inactive + SLOT_SIZE, footer)
