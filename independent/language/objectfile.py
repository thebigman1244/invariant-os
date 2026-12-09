"""Read and write the bounded IVXO relocatable object format."""

from dataclasses import dataclass
import re
import struct

if __package__:
    from .compiler import HEADER, IMAGE_LIMIT
else:
    from compiler import HEADER, IMAGE_LIMIT


OBJECT_MAGIC = b"IVXO"
OBJECT_VERSION = 1
OBJECT_HEADER = struct.Struct("<4s6I")
EXPORT_RECORD = struct.Struct("<IB")
RELOCATION_RECORD = struct.Struct("<II")
NO_ENTRY = 0xffffffff

CODE_LIMIT = IMAGE_LIMIT - HEADER.size
OBJECT_LIMIT = 65536
SYMBOL_LIMIT = 256
SYMBOL_BYTES = 63
RELOCATION_LIMIT = CODE_LIMIT // 5

SYMBOL = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")


class ObjectError(ValueError):
    """Invalid object structure or symbol table."""


@dataclass(frozen=True)
class ObjectModule:
    code: bytes
    entry: int | None
    exports: tuple[tuple[str, int], ...]
    imports: tuple[str, ...]
    relocations: tuple[tuple[int, str], ...]


def encode_object(module):
    """Encode a module produced by the assembler."""
    export_data = bytearray()
    for name, offset in module.exports:
        encoded = name.encode("ascii")
        export_data.extend(EXPORT_RECORD.pack(offset, len(encoded)))
        export_data.extend(encoded)
    import_data = bytearray()
    import_indexes = {}
    for index, name in enumerate(module.imports):
        encoded = name.encode("ascii")
        import_indexes[name] = index
        import_data.append(len(encoded))
        import_data.extend(encoded)
    relocation_data = bytearray()
    for offset, name in module.relocations:
        relocation_data.extend(RELOCATION_RECORD.pack(offset, import_indexes[name]))
    entry = NO_ENTRY if module.entry is None else module.entry
    initial = OBJECT_HEADER.pack(OBJECT_MAGIC, OBJECT_VERSION, len(module.code), entry,
                                 len(module.exports), len(module.imports), len(module.relocations))
    return b"".join((initial, module.code, export_data, import_data, relocation_data))


def decode_object(image):
    """Parse a bounded object before any offsets or names are used by the linker."""
    if not OBJECT_HEADER.size <= len(image) <= OBJECT_LIMIT:
        raise ObjectError("object size is outside the supported bounds")
    magic, version, code_size, entry, export_count, import_count, relocation_count = (
        OBJECT_HEADER.unpack_from(image)
    )
    if magic != OBJECT_MAGIC or version != OBJECT_VERSION:
        raise ObjectError("unsupported object format")
    if not 1 <= code_size <= CODE_LIMIT or OBJECT_HEADER.size + code_size > len(image):
        raise ObjectError("invalid object code size")
    if entry != NO_ENTRY and entry >= code_size:
        raise ObjectError("entry offset lies outside object code")
    if export_count > SYMBOL_LIMIT or import_count > SYMBOL_LIMIT:
        raise ObjectError("object symbol table exceeds its bound")
    if relocation_count > RELOCATION_LIMIT:
        raise ObjectError("object relocation table exceeds its bound")

    cursor = OBJECT_HEADER.size

    def read(size):
        nonlocal cursor
        if cursor + size > len(image):
            raise ObjectError("truncated object record")
        start = cursor
        cursor += size
        return image[start:cursor]

    def name(size):
        if not 1 <= size <= SYMBOL_BYTES:
            raise ObjectError("invalid object symbol length")
        raw = read(size)
        try:
            decoded = raw.decode("ascii")
        except UnicodeDecodeError as error:
            raise ObjectError("non-ASCII object symbol") from error
        if not SYMBOL.fullmatch(decoded):
            raise ObjectError(f"invalid object symbol {decoded!r}")
        return decoded

    code = read(code_size)
    seen = set()

    def unique(symbol):
        if symbol in seen:
            raise ObjectError(f"duplicate object symbol {symbol!r}")
        seen.add(symbol)
        return symbol

    exports = []
    for _ in range(export_count):
        offset, name_size = EXPORT_RECORD.unpack(read(EXPORT_RECORD.size))
        if offset >= code_size:
            raise ObjectError("export offset lies outside object code")
        exports.append((unique(name(name_size)), offset))
    imports = [unique(name(read(1)[0])) for _ in range(import_count)]
    relocations = []
    for _ in range(relocation_count):
        offset, index = RELOCATION_RECORD.unpack(read(RELOCATION_RECORD.size))
        if offset + 4 > code_size or index >= import_count:
            raise ObjectError("invalid relocation offset or import index")
        relocations.append((offset, imports[index]))
    if cursor != len(image):
        raise ObjectError("trailing bytes after object records")
    return ObjectModule(code, None if entry == NO_ENTRY else entry,
                        tuple(exports), tuple(imports), tuple(relocations))
