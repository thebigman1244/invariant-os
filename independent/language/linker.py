"""Link IVXO modules into a single bounded IVX1 executable on the host."""

import argparse
from collections.abc import Iterable
from pathlib import Path
import struct

if __package__:
    from .assembler import AssemblyError, REGISTERS, instruction_layout
    from .compiler import HEADER, IMAGE_LIMIT, patch_jump, write_image
    from .objectfile import CODE_LIMIT, OBJECT_LIMIT, ObjectError, decode_object
else:
    from assembler import AssemblyError, REGISTERS, instruction_layout
    from compiler import HEADER, IMAGE_LIMIT, patch_jump, write_image
    from objectfile import CODE_LIMIT, OBJECT_LIMIT, ObjectError, decode_object


MODULE_LIMIT = 64


class LinkError(ValueError):
    """The input objects cannot produce a valid linked image."""


def validate_module(module):
    starts, relative_offsets = instruction_layout(module.code)
    if module.entry is not None and module.entry not in starts:
        raise LinkError("entry does not identify an instruction start")
    for name, offset in module.exports:
        if name.lower() in REGISTERS or offset not in starts:
            raise LinkError(f"invalid export {name!r}")
    for name in module.imports:
        if name.lower() in REGISTERS:
            raise LinkError(f"invalid import {name!r}")

    relocated = set()
    for offset, _ in module.relocations:
        if offset in relocated:
            raise LinkError(f"duplicate relocation at code offset {offset}")
        if offset not in relative_offsets:
            raise LinkError(f"relocation at code offset {offset} is outside a branch operand or RIP-relative address")
        if module.code[offset:offset + 4] != bytes(4):
            raise LinkError(f"relocation at code offset {offset} has a nonzero placeholder")
        relocated.add(offset)
    for offset in relative_offsets - relocated:
        displacement, = struct.unpack_from("<i", module.code, offset)
        if offset + 4 + displacement not in starts:
            raise LinkError(f"local branch or RIP-relative reference at code offset {offset} leaves its instruction layout")


def link_objects(objects: Iterable[bytes]) -> bytes:
    """Link modules in caller-specified order or raise LinkError."""
    code = bytearray()
    exports = {}
    modules = []
    entry = None
    for index, obj in enumerate(objects, 1):
        if index > MODULE_LIMIT:
            raise LinkError(f"link accepts at most {MODULE_LIMIT} objects")
        try:
            module = decode_object(obj)
            validate_module(module)
        except (AssemblyError, ObjectError, LinkError) as error:
            raise LinkError(f"object {index}: {error}") from error

        base = len(code)
        if base + len(module.code) > CODE_LIMIT:
            raise LinkError(f"linked executable exceeds one {IMAGE_LIMIT}-byte page")
        if module.entry is not None:
            if entry is not None:
                raise LinkError("multiple entry declarations across objects")
            entry = base + module.entry
        for name, offset in module.exports:
            if name in exports:
                raise LinkError(f"duplicate global symbol {name!r}")
            exports[name] = base + offset
        modules.append((base, module))
        code.extend(module.code)
    if not modules:
        raise LinkError("link requires at least one object")
    if entry is None:
        raise LinkError("no entry declaration across objects")

    for index, (base, module) in enumerate(modules, 1):
        for name in module.imports:
            if name not in exports:
                raise LinkError(f"object {index}: unresolved external symbol {name!r}")
        for offset, name in module.relocations:
            patch_jump(code, base + offset, exports[name])
    return HEADER.pack(b"IVX1", 1, HEADER.size + len(code), HEADER.size + entry) + code


def read_objects(paths):
    for path in paths:
        with path.open("rb") as stream:
            yield stream.read(OBJECT_LIMIT + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("objects", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        if len(args.objects) > MODULE_LIMIT:
            raise LinkError(f"link accepts at most {MODULE_LIMIT} objects")
        output = args.output.resolve()
        if any(path.resolve() == output for path in args.objects):
            raise LinkError("an input object and the output must be different")
        write_image(args.output, link_objects(read_objects(args.objects)))
    except (LinkError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
