"""Link bounded IVKO modules to an IVK1 kernel image."""

import argparse
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from struct import Struct, error as StructError, pack_into

if __package__:
    from .assembler import REGISTERS
    from .compiler import write_image
    from .objectfile import EXPORT_RECORD, NO_ENTRY, OBJECT_HEADER, RELOCATION_RECORD, SYMBOL, ObjectModule
else:
    from assembler import REGISTERS
    from compiler import write_image
    from objectfile import EXPORT_RECORD, NO_ENTRY, OBJECT_HEADER, RELOCATION_RECORD, SYMBOL, ObjectModule

OBJECT_LIMIT = 65536
SYMBOL_LIMIT = 16
RELOCATION_LIMIT = 256
IMAGE_LIMIT = 65536
IMAGE_HEADER = Struct("<4sIII")
HEADER_TEMPLATE = IMAGE_HEADER.pack(b"IVK1", 1, 0, 0)
BUNDLE_HEADER = Struct("<4sIII")
BUNDLE_RECORD = Struct("<II")
BUNDLE_LIMIT = 5


V2_RELOCATION = Struct("<HBBHH")
V2_SYMBOL_LIMIT = 28
LEFT_IMPORT = 1
RIGHT_IMPORT = 2
DIFF_IMPORT_FLAGS = LEFT_IMPORT | RIGHT_IMPORT


class Kind(IntEnum):
    CALL32 = 0
    DIFF32 = 1
    LEA32 = 2
    JMP32 = 3
    JCC32 = 4


BRANCH_KINDS = (Kind.CALL32, Kind.JMP32, Kind.JCC32)


@dataclass(frozen=True)
class Relocation:
    offset: int
    kind: Kind
    lhs: str | int
    rhs: str | int = 0

    @property
    def prefix_bytes(self):
        return (1, 0, 3, 1, 2)[self.kind]


@dataclass(frozen=True)
class KernelObject:
    code: bytes
    entry: int | None = None
    exports: tuple[tuple[str, int], ...] = ()
    imports: tuple[str, ...] = ()
    relocations: tuple[Relocation, ...] = ()
    version: int = 2


@dataclass(frozen=True)
class Definition:
    offset: int
    address_only: bool


class LinkError(ValueError):
    """An IVKO failed the bounded linker contract."""


def validate_name(name):
    if not SYMBOL.fullmatch(name) or name.lower() in REGISTERS:
        raise LinkError(f"invalid symbol {name!r}")
    return name


def decode_ivko(raw):
    if not OBJECT_HEADER.size < len(raw) <= OBJECT_LIMIT:
        raise LinkError("invalid IVKO object size")
    magic, version, code_size, entry, export_count, import_count, reloc_count = OBJECT_HEADER.unpack_from(raw)
    if magic != b"IVKO" or version not in (1, 2):
        raise LinkError("unsupported IVKO version")
    cursor = OBJECT_HEADER.size + code_size
    if code_size == 0 or cursor > len(raw):
        raise LinkError("invalid IVKO code length")
    symbol_limit = SYMBOL_LIMIT if version == 1 else V2_SYMBOL_LIMIT
    if export_count + import_count > symbol_limit:
        raise LinkError("too many declared symbols")
    if reloc_count > RELOCATION_LIMIT:
        raise LinkError("too many relocations")
    if entry != NO_ENTRY and entry >= code_size:
        raise LinkError("entry is outside the payload")
    code = raw[OBJECT_HEADER.size:cursor]

    def field(size):
        nonlocal cursor
        end = cursor + size
        if end > len(raw):
            raise LinkError("truncated IVKO records")
        result = raw[cursor:end]
        cursor = end
        return result

    names = set()

    def symbol(length):
        if not 1 <= length <= 63:
            raise LinkError("invalid symbol length")
        try:
            name = validate_name(field(length).decode("ascii"))
        except UnicodeDecodeError as error:
            raise LinkError("non-ASCII symbol") from error
        if name in names:
            raise LinkError(f"invalid or duplicate symbol {name!r}")
        names.add(name)
        return name

    exports = []
    for _ in range(export_count):
        offset, length = EXPORT_RECORD.unpack(field(EXPORT_RECORD.size))
        if offset > code_size or (version == 1 and offset == code_size):
            raise LinkError("export is outside the payload")
        exports.append((symbol(length), offset))
    imports = tuple(symbol(field(1)[0]) for _ in range(import_count))
    if cursor + reloc_count * RELOCATION_RECORD.size != len(raw):
        raise LinkError("invalid IVKO relocation table size")
    entry = None if entry == NO_ENTRY else entry
    if version == 2:
        relocations = decode_v2_relocations(code, imports, reloc_count, field)
        return KernelObject(code, entry, tuple(exports), imports, relocations)
    relocs = []
    earliest = 1
    for _ in range(reloc_count):
        offset, index = RELOCATION_RECORD.unpack(field(RELOCATION_RECORD.size))
        if offset < earliest or offset + 4 > code_size or index >= import_count:
            raise LinkError("relocation range, order, or index is invalid")
        if code[offset - 1:offset + 4] != b"\xe8\0\0\0\0":
            raise LinkError("relocation must be a zero-filled near call")
        relocs.append((offset, imports[index]))
        earliest = offset + 5
    return ObjectModule(code, entry, tuple(exports), imports, tuple(relocs))


def decode_v2_relocations(code, imports, count, read_field):
    def reference(value, imported):
        if imported:
            if value >= len(imports):
                raise LinkError("relocation import index is out of range")
            return imports[value]
        if value > len(code):
            raise LinkError("relocation local offset exceeds payload end")
        return value

    relocations = []
    previous_end = 0
    for _ in range(count):
        offset, kind, flags, lhs, rhs = V2_RELOCATION.unpack(read_field(V2_RELOCATION.size))
        try:
            kind = Kind(kind)
        except ValueError as error:
            raise LinkError("unknown IVKO v2 relocation kind") from error
        if kind == Kind.DIFF32:
            if not flags or flags & ~DIFF_IMPORT_FLAGS:
                raise LinkError("DIFF32 requires one or two imported terms and zero reserved flags")
            lhs = reference(lhs, flags & LEFT_IMPORT)
            rhs = reference(rhs, flags & RIGHT_IMPORT)
        else:
            if flags or rhs:
                raise LinkError(f"{kind.name} requires canonical flags and a zero right term")
            lhs = reference(lhs, True)

        relocation = Relocation(offset, kind, lhs, rhs)
        start, end = offset - relocation.prefix_bytes, offset + 4
        if start < previous_end or end > len(code):
            raise LinkError("relocations must be in bounds with ordered, disjoint footprints")
        if code[offset:end] != bytes(4):
            raise LinkError("nonzero relocation placeholder")
        if kind == Kind.CALL32 and code[start] != 0xe8:
            raise LinkError("CALL32 requires a near call")
        if kind == Kind.JMP32 and code[start] != 0xe9:
            raise LinkError("JMP32 requires a near jump")
        if kind == Kind.JCC32 and (code[start] != 0x0f or code[start + 1] & 0xf0 != 0x80):
            raise LinkError("JCC32 requires a near conditional jump")
        if kind == Kind.LEA32:
            rex, opcode, modrm = code[start:offset]
            if rex not in (0x48, 0x4c) or opcode != 0x8d or modrm & 0xc7 != 5:
                raise LinkError("LEA32 requires a canonical RIP-relative 64-bit LEA")
        previous_end = end
        relocations.append(relocation)
    return tuple(relocations)


def encode_ivko(module):
    """Encode a checked IVKO v2 module."""
    if module.version != 2:
        raise LinkError("expected an IVKO v2 module")

    indexes = {name: index for index, name in enumerate(module.imports)}

    def name_field(name):
        return validate_name(name).encode("ascii")

    def location(value):
        if isinstance(value, str):
            try:
                return indexes[value], True
            except KeyError as error:
                raise LinkError(f"undeclared relocation import {value!r}") from error
        return value, False

    try:
        result = bytearray(OBJECT_HEADER.pack(b"IVKO", 2, len(module.code),
                                              NO_ENTRY if module.entry is None else module.entry,
                                              len(module.exports), len(module.imports), len(module.relocations)))
        result.extend(module.code)
        for name, offset in module.exports:
            symbol = name_field(name)
            result.extend(EXPORT_RECORD.pack(offset, len(symbol)))
            result.extend(symbol)
        for name in module.imports:
            symbol = name_field(name)
            result.append(len(symbol))
            result.extend(symbol)
        for item in module.relocations:
            lhs, import_lhs = location(item.lhs)
            rhs, import_rhs = location(item.rhs)
            if item.kind == Kind.DIFF32:
                flags = import_lhs * LEFT_IMPORT | import_rhs * RIGHT_IMPORT
            else:
                if not import_lhs or import_rhs:
                    raise LinkError("PC-relative relocations require exactly one named import")
                flags = 0
            result.extend(V2_RELOCATION.pack(item.offset, item.kind, flags, lhs, rhs))
    except StructError as error:
        raise LinkError(f"invalid IVKO v2 field: {error}") from error
    raw = bytes(result)
    decode_ivko(raw)
    return raw


def encode_bundle(members):
    members = tuple(members)
    if not 1 <= len(members) <= BUNDLE_LIMIT:
        raise LinkError("bundle member count is outside its bounds")
    cursor = BUNDLE_HEADER.size + BUNDLE_RECORD.size * len(members)
    directory = bytearray()
    for raw in members:
        if decode_ivko(raw).entry is not None:
            raise LinkError("bundle modules cannot declare entries")
        directory.extend(BUNDLE_RECORD.pack(cursor, len(raw)))
        cursor += len(raw)
    if cursor > OBJECT_LIMIT:
        raise LinkError("bundle exceeds 65,536 bytes")
    return BUNDLE_HEADER.pack(b"IVKB", 1, len(members), cursor) + directory + b"".join(members)


def decode_bundle(raw):
    if not BUNDLE_HEADER.size <= len(raw) <= OBJECT_LIMIT:
        raise LinkError("invalid bundle length")
    magic, version, count, total = BUNDLE_HEADER.unpack_from(raw)
    if magic != b"IVKB" or version != 1 or total != len(raw) or not 1 <= count <= BUNDLE_LIMIT:
        raise LinkError("invalid bundle header")
    cursor = BUNDLE_HEADER.size + count * BUNDLE_RECORD.size
    if cursor > total:
        raise LinkError("truncated bundle directory")
    members = []
    for index in range(count):
        offset, length = BUNDLE_RECORD.unpack_from(raw, BUNDLE_HEADER.size + index * BUNDLE_RECORD.size)
        if offset != cursor or length <= OBJECT_HEADER.size or cursor + length > total:
            raise LinkError("invalid bundle member extent")
        member = decode_ivko(raw[cursor:cursor + length])
        if member.entry is not None:
            raise LinkError("bundle modules cannot declare entries")
        members.append(member)
        cursor += length
    if cursor != total:
        raise LinkError("trailing bytes after bundle members")
    return tuple(members)


def link_ivko(head, second):
    head = decode_ivko(head)
    members = decode_bundle(second) if second.startswith(b"IVKB") else (decode_ivko(second),)
    header_bytes = IMAGE_HEADER.size
    if head.entry != header_bytes or not head.code.startswith(HEADER_TEMPLATE) or any(m.entry is not None for m in members):
        raise LinkError("expected an IVK1 header and the sole entry in the head object")

    definitions = {}
    image = bytearray()
    placed = []
    for module in (head, *members):
        if isinstance(module, ObjectModule):
            calls = tuple(Relocation(offset, Kind.CALL32, name) for offset, name in module.relocations)
            module = KernelObject(module.code, module.entry, module.exports, module.imports, calls, version=1)
        base = len(image)
        if base + len(module.code) > IMAGE_LIMIT:
            raise LinkError("linked IVK1 exceeds the output limit")
        for name, offset in module.exports:
            in_header = base == 0 and offset < header_bytes
            if in_header and (module.version == 1 or offset != 0):
                raise LinkError("export is inside the IVK1 header")
            if name in definitions:
                raise LinkError(f"duplicate exports for {name!r}")
            definitions[name] = Definition(base + offset, in_header or offset == len(module.code))
        image.extend(module.code)
        placed.append((module, base))

    for module, base in placed:
        if any(name not in definitions for name in module.imports):
            raise LinkError("unresolved module import")

        def address(reference):
            return definitions[reference].offset if isinstance(reference, str) else base + reference

        for fixup in module.relocations:
            place = base + fixup.offset
            if place - fixup.prefix_bytes < header_bytes:
                raise LinkError("relocation overlaps the IVK1 header")
            if fixup.kind in BRANCH_KINDS and definitions[fixup.lhs].address_only:
                raise LinkError(f"{fixup.kind.name} target is an address-only boundary")
            origin = address(fixup.rhs) if fixup.kind == Kind.DIFF32 else place + 4
            value = address(fixup.lhs) - origin
            if not -(1 << 31) <= value < 1 << 31:
                raise LinkError("relocation does not fit signed 32 bits")
            pack_into("<i", image, place, value)
    IMAGE_HEADER.pack_into(image, 0, b"IVK1", 1, len(image), header_bytes)
    return bytes(image)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.resolve() in (args.first.resolve(), args.second.resolve()):
            raise LinkError("kernel output must differ from both inputs")
        blobs = []
        for path in (args.first, args.second):
            with path.open("rb") as stream:
                blobs.append(stream.read(OBJECT_LIMIT + 1))
        write_image(args.output, link_ivko(*blobs))
    except (LinkError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
