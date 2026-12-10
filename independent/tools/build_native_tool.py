"""Shared bootstrap for IVX1 tools assembled from native x86-64 source."""

import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import ROOT, assemble
from language.compiler import HEADER, IMAGE_LIMIT, write_image


def build_tool(source_name, description, *, includes=()):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("output", type=Path, help="destination IVX1 image")
    parser.add_argument("--clang", default="clang")
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None:
        parser.error(f"assembly tool not found: {args.clang}")
    source = ROOT / "language" / source_name
    dependencies = {source, *(source.with_name(name) for name in includes)}
    if args.output.resolve() in dependencies:
        parser.error("output must be different from the tool sources")

    try:
        with TemporaryDirectory(prefix="invariant-native-assembler-") as folder:
            image = assemble(source, clang, Path(folder))
        if not HEADER.size < len(image) <= IMAGE_LIMIT:
            raise ValueError("native tool image must fit one IVX1 code page")
        magic, version, size, entry = HEADER.unpack_from(image)
        if (magic, version, size) != (b"IVX1", 1, len(image)) or not HEADER.size <= entry < size:
            raise ValueError("invalid native tool IVX1 header")
        write_image(args.output, image)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
