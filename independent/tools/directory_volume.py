"""Host codec for typed Invariant directory volumes."""

from dataclasses import dataclass, field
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

EXPANDED_VOLUME_MARKER = b"INVSL004".ljust(SECTOR, b"\0")
EXPANDED_PAYLOAD_MAGIC = b"INVFS004"
EXPANDED_FOOTER_MAGIC = b"INVCOM04"
EXPANDED_DATA_SECTORS = 64
EXPANDED_MAX_FILE_BYTES = 8192
EXPANDED_SLOT_SECTORS = DATA_FIRST_LBA + EXPANDED_DATA_SECTORS
EXPANDED_SLOT_SIZE = EXPANDED_SLOT_SECTORS * SECTOR
EXPANDED_SLOT_STARTS = (SECTOR, (EXPANDED_SLOT_SECTORS + 2) * SECTOR)
EXPANDED_DISK_SIZE = EXPANDED_SLOT_STARTS[1] + EXPANDED_SLOT_SIZE + SECTOR
_EXPANDED_FOOTER_FIELDS = struct.Struct(f"<8sQ{EXPANDED_SLOT_SECTORS}I")


@dataclass(frozen=True)
class VolumeFormat:
    marker: bytes
    payload_magic: bytes
    version: int
    slot_sectors: int
    slot_starts: tuple[int, int]
    disk_size: int
    max_file_bytes: int

    @property
    def slot_size(self) -> int:
        return self.slot_sectors * SECTOR

    @property
    def data_sectors(self) -> int:
        return self.slot_sectors - DATA_FIRST_LBA


V3_FORMAT = VolumeFormat(VOLUME_MARKER, PAYLOAD_MAGIC, 3, SLOT_SECTORS, SLOT_STARTS,
                         DISK_SIZE, MAX_FILE_BYTES)
V4_FORMAT = VolumeFormat(EXPANDED_VOLUME_MARKER, EXPANDED_PAYLOAD_MAGIC, 4,
                         EXPANDED_SLOT_SECTORS, EXPANDED_SLOT_STARTS,
                         EXPANDED_DISK_SIZE, EXPANDED_MAX_FILE_BYTES)


def _format_from_marker(marker_sector: bytes) -> VolumeFormat:
    if marker_sector == VOLUME_MARKER:
        return V3_FORMAT
    if marker_sector == EXPANDED_VOLUME_MARKER:
        return V4_FORMAT
    raise ValueError("expected an Invariant generation volume")


def volume_size_for_marker(marker_sector: bytes) -> int:
    """Return the disk byte length for an exact typed-volume marker sector."""
    return _format_from_marker(marker_sector).disk_size


def volume_format(image: bytes) -> VolumeFormat:
    """Read the typed-volume format after validating its marker and length."""
    layout = _format_from_marker(image[:SECTOR])
    if len(image) != layout.disk_size:
        raise ValueError("expected an Invariant generation volume")
    return layout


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
    expanded: bool = field(default=False, kw_only=True, compare=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "entries", tuple(self.entries))
        _validate_tree(self)
        _validate_capacity(self, V4_FORMAT if self.expanded else V3_FORMAT)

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
        if entry.kind == EntryType.DIRECTORY and entry.data:
            raise ValueError("directory has a data extent")
        siblings.add(sibling)
        objects[entry.object_id] = entry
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


def _validate_file_size(length: int, layout: VolumeFormat) -> None:
    if length > layout.max_file_bytes:
        raise ValueError(f"file exceeds {layout.max_file_bytes} bytes")


def _validate_capacity(snapshot: Snapshot, layout: VolumeFormat) -> None:
    needed = 0
    for entry in snapshot.entries:
        length = len(entry.data)
        _validate_file_size(length, layout)
        needed += _extent_sectors(length)
    if needed > layout.data_sectors:
        raise ValueError(f"files exceed the {layout.data_sectors}-sector data area")


def encode_payload(snapshot: Snapshot, *, expanded: bool = False) -> bytes:
    layout = V4_FORMAT if expanded else V3_FORMAT
    _validate_capacity(snapshot, layout)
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
    header = HEADER.pack(layout.payload_magic, layout.version, len(snapshot.entries),
                         crc32(directory), snapshot.next_object_id)
    payload = header.ljust(SECTOR, b"\0") + directory + data
    return payload.ljust(layout.slot_size, b"\0")


def decode_payload(payload: bytes) -> Snapshot:
    if len(payload) == SLOT_SIZE:
        layout = V3_FORMAT
    elif len(payload) == EXPANDED_SLOT_SIZE:
        layout = V4_FORMAT
    else:
        raise ValueError("incorrect directory payload length")
    magic, version, count, directory_crc, next_id = HEADER.unpack_from(payload)
    directory = payload[SECTOR:2 * SECTOR]
    if (magic != layout.payload_magic or version != layout.version or count > MAX_NODES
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
            _validate_file_size(length, layout)
            stop_lba = lba + _extent_sectors(length)
            extent_lbas = range(lba, stop_lba)
            if (not DATA_FIRST_LBA <= lba < stop_lba <= layout.slot_sectors
                    or not allocated.isdisjoint(extent_lbas)):
                raise ValueError("duplicate or invalid file extent")
            extent = payload[lba * SECTOR:stop_lba * SECTOR]
            contents = bytes(extent[:length])
            if crc32(contents) != data_crc or any(extent[length:]):
                raise ValueError("incorrect file CRC or padding")
            allocated.update(extent_lbas)
        entries.append(Entry(object_id, parent_id, kind, name.decode("ascii"), contents))
    for lba in range(DATA_FIRST_LBA, layout.slot_sectors):
        if lba not in allocated and any(payload[lba * SECTOR:(lba + 1) * SECTOR]):
            raise ValueError("unallocated sector contains data")
    return Snapshot(tuple(sorted(entries, key=lambda entry: entry.object_id)), next_id,
                    expanded=layout is V4_FORMAT)


def _expanded_sector_checksums(payload: bytes) -> tuple[int, ...]:
    return tuple(crc32(payload[offset:offset + SECTOR])
                 for offset in range(0, EXPANDED_SLOT_SIZE, SECTOR))


def expanded_slot_footer(generation: int, payload: bytes) -> bytes:
    """Build the commit sector for an expanded typed payload."""
    if len(payload) != EXPANDED_SLOT_SIZE or not 1 <= generation <= MAX_GENERATION:
        raise ValueError("invalid expanded payload or generation")
    fields = _EXPANDED_FOOTER_FIELDS.pack(EXPANDED_FOOTER_MAGIC, generation,
                                          *_expanded_sector_checksums(payload))
    return (fields + struct.pack("<I", crc32(fields))).ljust(SECTOR, b"\0")


def create_volume(snapshot: Snapshot, *, expanded: bool = False) -> bytes:
    layout = V4_FORMAT if expanded else V3_FORMAT
    payload = encode_payload(snapshot, expanded=expanded)
    make_footer = expanded_slot_footer if expanded else slot_footer
    image = layout.marker + payload + make_footer(1, payload)
    return image.ljust(layout.disk_size, b"\0")


def _recover_expanded(image: bytes) -> tuple[Slot, Snapshot]:
    valid = []
    field_size = _EXPANDED_FOOTER_FIELDS.size
    for offset in EXPANDED_SLOT_STARTS:
        footer_start = offset + EXPANDED_SLOT_SIZE
        footer = image[footer_start:footer_start + SECTOR]
        magic, generation, *checksums = _EXPANDED_FOOTER_FIELDS.unpack_from(footer)
        saved_crc, = struct.unpack_from("<I", footer, field_size)
        if (magic != EXPANDED_FOOTER_MAGIC or not 1 <= generation <= MAX_GENERATION
                or saved_crc != crc32(footer[:field_size]) or any(footer[field_size + 4:])):
            continue
        payload = image[offset:footer_start]
        if tuple(checksums) != _expanded_sector_checksums(payload):
            continue
        try:
            snapshot = decode_payload(payload)
        except ValueError:
            continue
        valid.append((Slot(offset, generation), snapshot))
    if not valid:
        raise ValueError("volume has no valid committed directory snapshot")
    if len(valid) == 2 and valid[0][0].generation == valid[1][0].generation:
        raise ValueError("volume contains duplicate committed generation numbers")
    return max(valid, key=lambda candidate: candidate[0].generation)


def recover_volume(image: bytes) -> tuple[Slot, Snapshot]:
    layout = volume_format(image)
    if layout is V4_FORMAT:
        return _recover_expanded(image)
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
    layout = volume_format(image)
    expanded = layout is V4_FORMAT
    inactive = next(offset for offset in layout.slot_starts if offset != active.offset)
    payload = encode_payload(snapshot, expanded=expanded)
    make_footer = expanded_slot_footer if expanded else slot_footer
    footer = make_footer(active.generation + 1, payload)
    return (inactive, payload), (inactive + layout.slot_size, footer)
