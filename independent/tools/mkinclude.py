"""Build a guest assembler include pack from explicitly supplied local files."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from language.compiler import write_image
from language.include_pack import MEMBER_LIMIT, PACK_LIMIT, canonical_include_path, encode_include_pack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--file", required=True, action="append", nargs=2,
                        metavar=("VOLUME_PATH", "FILE"), help="add an explicitly named source file")
    args = parser.parse_args()
    try:
        if len(args.file) > MEMBER_LIMIT:
            raise ValueError(f"include pack supports up to {MEMBER_LIMIT} members")
        output = args.output.resolve()
        sources = {}
        remaining = PACK_LIMIT
        for name, filename in args.file:
            path = canonical_include_path(name)
            if path in sources:
                raise ValueError(f"duplicate include pack path {path!r}")
            source = Path(filename)
            if source.resolve() == output:
                raise ValueError("included source and output must be different files")
            with source.open("rb") as stream:
                payload = stream.read(remaining + 1)
            remaining -= len(payload)
            if remaining < 0:
                raise ValueError(f"include pack exceeds {PACK_LIMIT} bytes")
            sources[path] = payload
        write_image(args.output, encode_include_pack(sources))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{args.output}: {error}\n")


if __name__ == "__main__":
    main()
