"""Shared bootstrap for IVX tools assembled from native x86-64 source."""

import argparse
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory

from build import ROOT, assemble
from language.assembler import IVX2_HEADER, IVX2_IMAGE_LIMIT
from language.compiler import HEADER, IMAGE_LIMIT, write_image


def build_tool(source_name, description, *, includes=(), data_pages=None, supports_include=False,
               supports_kernel=False):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("output", type=Path, help="destination IVX image")
    parser.add_argument("--clang", default="clang")
    if supports_include or supports_kernel:
        profile = parser.add_mutually_exclusive_group()
        if supports_include:
            profile.add_argument("--with-include", action="store_true",
                                 help="enable scoped includes, conditionals, macros, and kernel object output")
        if supports_kernel:
            profile.add_argument("--kernel", action="store_true",
                                 help="enable larger IVKO v2 objects and kernel instructions without source macros")
    args = parser.parse_args()
    kernel = supports_kernel and args.kernel
    with_include = kernel or (supports_include and args.with_include)
    clang = shutil.which(args.clang)
    if clang is None:
        parser.error(f"assembly tool not found: {args.clang}")
    source = ROOT / "language" / source_name
    dependencies = {source, *(source.with_name(name) for name in includes)}
    if args.output.resolve() in dependencies:
        parser.error("output must be different from the tool sources")

    try:
        with TemporaryDirectory(prefix="invariant-native-assembler-") as folder:
            temporary = Path(folder)
            if with_include:
                wrapper = temporary / source.name
                defines = [".equ INVARIANT_NATIVE_INCLUDE, 1"]
                if kernel:
                    defines.append(".equ INVARIANT_NATIVE_KERNEL, 1")
                wrapper.write_text("\n".join((*defines, f'.include "language/{source.name}"', "")),
                                   encoding="ascii")
                source = wrapper
            image = assemble(source, clang, temporary)
        header_size = HEADER.size if data_pages is None else IVX2_HEADER.size
        image_limit = IMAGE_LIMIT if data_pages is None else IVX2_IMAGE_LIMIT
        if supports_include and not with_include:
            image_limit = 2 * IMAGE_LIMIT
        if not header_size < len(image) <= image_limit:
            raise ValueError(f"native tool image must contain code and fit within {image_limit} bytes")
        magic, version, size, entry = HEADER.unpack_from(image)
        expected_format = (b"IVX1", 1) if data_pages is None else (b"IVX2", 2)
        if (magic, version) != expected_format or size != len(image) or not header_size <= entry < size:
            raise ValueError("invalid native tool header")
        if data_pages is not None and struct.unpack_from("<I", image, HEADER.size)[0] != data_pages:
            raise ValueError("unexpected native tool data page count")
        write_image(args.output, image)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
