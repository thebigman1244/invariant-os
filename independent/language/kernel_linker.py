"""Link bounded IVKO modules to an IVK1 kernel image."""

import argparse
from pathlib import Path
from struct import Struct, pack_into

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


class LinkError(ValueError):
    """An IVKO failed the bounded linker contract."""


def decode_ivko(raw):
    if not OBJECT_HEADER.size < len(raw) <= OBJECT_LIMIT:
        raise LinkError("invalid IVKO object size")
    magic, version, code_size, entry, export_count, import_count, reloc_count = OBJECT_HEADER.unpack_from(raw)
    if magic != b"IVKO" or version != 1:
        raise LinkError("expected IVKO version one")
    cursor = OBJECT_HEADER.size + code_size
    if code_size == 0 or cursor > len(raw):
        raise LinkError("invalid IVKO code length")
    if export_count + import_count > SYMBOL_LIMIT:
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
            name = field(length).decode("ascii")
        except UnicodeDecodeError as error:
            raise LinkError("non-ASCII symbol") from error
        if not SYMBOL.fullmatch(name) or name.lower() in REGISTERS or name in names:
            raise LinkError(f"invalid or duplicate symbol {name!r}")
        names.add(name)
        return name

    exports = []
    for _ in range(export_count):
        offset, length = EXPORT_RECORD.unpack(field(EXPORT_RECORD.size))
        if offset >= code_size:
            raise LinkError("export is outside the payload")
        exports.append((symbol(length), offset))
    imports = tuple(symbol(field(1)[0]) for _ in range(import_count))
    if cursor + reloc_count * RELOCATION_RECORD.size != len(raw):
        raise LinkError("invalid IVKO relocation table size")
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
    return ObjectModule(code, None if entry == NO_ENTRY else entry, tuple(exports), imports, tuple(relocs))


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


def link_ivko(head, module):
    head = decode_ivko(head)
    others = decode_bundle(module) if module.startswith(b"IVKB") else (decode_ivko(module),)
    if head.entry != IMAGE_HEADER.size or any(member.entry is not None for member in others) or not head.code.startswith(HEADER_TEMPLATE):
        raise LinkError("expected the IVK1 header and sole entry in the first object")
    if any(offset < IMAGE_HEADER.size for _, offset in head.exports):
        raise LinkError("first-object exports cannot name the IVK1 header")
    definitions = {}
    image = bytearray()
    placed = []
    for current in (head, *others):
        base = len(image)
        if base + len(current.code) > IMAGE_LIMIT:
            raise LinkError("linked IVK1 exceeds the output limit")
        for name, offset in current.exports:
            if name in definitions:
                raise LinkError("duplicate exports across the objects")
            definitions[name] = base + offset
        image.extend(current.code)
        placed.append((base, current))
    for base, source in placed:
        if any(name not in definitions for name in source.imports):
            raise LinkError("unresolved module import")
        for offset, name in source.relocations:
            place = base + offset
            pack_into("<i", image, place, definitions[name] - place - 4)
    IMAGE_HEADER.pack_into(image, 0, b"IVK1", 1, len(image), IMAGE_HEADER.size)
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
