"""Link the two-module IVKO profile to an IVK1 kernel image."""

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


def link_ivko(head, module):
    head, module = decode_ivko(head), decode_ivko(module)
    if head.entry != IMAGE_HEADER.size or module.entry is not None or not head.code.startswith(HEADER_TEMPLATE):
        raise LinkError("expected the IVK1 header and sole entry in the first object")
    if any(offset < IMAGE_HEADER.size for _, offset in head.exports):
        raise LinkError("first-object exports cannot name the IVK1 header")
    first_exports = dict(head.exports)
    second_exports = {name: len(head.code) + offset for name, offset in module.exports}
    if first_exports.keys() & second_exports.keys():
        raise LinkError("duplicate exports across the objects")
    image = bytearray(head.code + module.code)
    if len(image) > IMAGE_LIMIT:
        raise LinkError("linked IVK1 exceeds the output limit")
    for base, source, peer in ((0, head, second_exports), (len(head.code), module, first_exports)):
        if any(name not in peer for name in source.imports):
            raise LinkError("unresolved peer import")
        for offset, name in source.relocations:
            place = base + offset
            pack_into("<i", image, place, peer[name] - place - 4)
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
