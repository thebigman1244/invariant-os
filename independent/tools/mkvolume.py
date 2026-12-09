"""Create an Invariant root volume as a regular virtual disk image."""

import argparse
from pathlib import Path
import struct
import tempfile
from zlib import crc32

SECTOR = 512
MAX_FILES = 8
NAME_BYTES = 32


def valid_volume_name(encoded):
    return (1 <= len(encoded) < NAME_BYTES and encoded not in (b".", b"..")
            and all(0x21 <= value <= 0x7e and value not in (ord("/"), ord("\\"))
                    for value in encoded))


def volume_image(files):
    """Pack named, nonempty files into a deterministic Invariant volume."""
    if len(files) > MAX_FILES:
        raise ValueError(f"a volume supports at most {MAX_FILES} files")
    directory = bytearray(SECTOR)
    data = bytearray()
    for index, (name, payload) in enumerate(sorted(files.items())):
        encoded = name.encode("ascii")
        if not valid_volume_name(encoded):
            raise ValueError(f"invalid root file name: {name!r}")
        if not 1 <= len(payload) <= SECTOR:
            raise ValueError(f"{name!r} must contain 1 to {SECTOR} bytes")
        struct.pack_into("<32sQII", directory, 64 * index, encoded, 2 + index, len(payload),
                         crc32(payload))
        data.extend(payload.ljust(SECTOR, b"\0"))
    header = struct.pack("<8sIII", b"INVFS001", 1, len(files), crc32(directory))
    return header.ljust(SECTOR, b"\0") + directory + data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("disk", type=Path)
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--generations", action="store_true",
                        help="create a two-generation volume")
    parser.add_argument("--previous", type=Path,
                        help="copy a prior generation volume and commit a new snapshot")
    args = parser.parse_args()
    if args.disk.is_symlink() or (args.disk.exists() and not args.disk.is_file()):
        parser.error("disk output must be a regular image file")
    if args.previous and not args.generations:
        parser.error("--previous requires --generations")
    names = {path.name for path in args.files}
    if len(names) != len(args.files):
        parser.error("input files must have distinct names")
    files = {}
    temporary = None
    try:
        for source in args.files:
            if not source.is_file():
                raise ValueError(f"input is not a regular file: {source}")
            if source.resolve() == args.disk.resolve():
                raise ValueError("disk output and source file must be different")
            with source.open("rb") as stream:
                files[source.name] = stream.read(SECTOR + 1)
        if args.generations:
            from generations import DISK_SIZE, create_volume, replace_volume

            if args.previous:
                if not args.previous.is_file() or args.previous.resolve() == args.disk.resolve():
                    raise ValueError("previous volume must be a distinct regular image file")
                with args.previous.open("rb") as stream:
                    disk = replace_volume(stream.read(DISK_SIZE + 1), files)
            else:
                disk = create_volume(files)
        else:
            disk = volume_image(files)
        with tempfile.NamedTemporaryFile(dir=args.disk.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(disk)
        temporary.replace(args.disk)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
