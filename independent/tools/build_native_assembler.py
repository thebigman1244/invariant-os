"""Bootstrap the IVX1 tool that assembles source inside Invariant OS."""

import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import ROOT, assemble
from language.compiler import HEADER, IMAGE_LIMIT, write_image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="destination IVX1 image")
    parser.add_argument("--clang", default="clang")
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None:
        parser.error(f"assembly tool not found: {args.clang}")
    source = ROOT / "language/native-assembler.s"
    if args.output.resolve() in (source, source.with_name("native-encode.inc")):
        parser.error("output must be different from the assembler sources")

    try:
        with TemporaryDirectory(prefix="invariant-native-assembler-") as folder:
            image = assemble(source, clang, Path(folder))
        if not HEADER.size < len(image) <= IMAGE_LIMIT:
            raise ValueError("native assembler image must fit one IVX1 code page")
        magic, version, size, entry = HEADER.unpack_from(image)
        if (magic, version, size) != (b"IVX1", 1, len(image)) or not HEADER.size <= entry < size:
            raise ValueError("invalid native assembler IVX1 header")
        write_image(args.output, image)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"build_native_assembler: {error}\n")


if __name__ == "__main__":
    main()
