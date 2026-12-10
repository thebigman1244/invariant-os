"""Create an Invariant root volume as a regular virtual disk image."""

import argparse
from itertools import islice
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


def directory_image(root, *, expanded=False, version=None):
    from directory_volume import Entry, EntryType, ROOT_ID, Snapshot, create_volume, format_for_options

    if root.is_symlink() or not root.is_dir():
        raise ValueError("tree input must be a directory")
    if version == 6:
        from volume_v6 import MAX_FILE_BYTES, MAX_NODES, Snapshot as V6Snapshot, create_volume as create_v6

        if expanded:
            raise ValueError("V6 is a separate typed layout")
        max_file_bytes, max_records = MAX_FILE_BYTES, MAX_NODES
    else:
        layout = format_for_options(expanded=expanded, version=version)
        max_file_bytes, max_records = layout.max_file_bytes, MAX_FILES
    entries = []

    def add_children(directory, parent_id):
        children = sorted(islice(directory.iterdir(), max_records + 1))
        if len(entries) + len(children) > max_records:
            raise ValueError(f"a directory volume supports at most {max_records} records")
        for child in children:
            if len(entries) == max_records:
                raise ValueError(f"a directory volume supports at most {max_records} records")
            object_id = ROOT_ID + 1 + len(entries)
            if child.is_symlink():
                raise ValueError(f"symbolic links are unsupported: {child}")
            if child.is_dir():
                entries.append(Entry(object_id, parent_id, EntryType.DIRECTORY, child.name))
                add_children(child, object_id)
            elif child.is_file():
                with child.open("rb") as stream:
                    data = stream.read(max_file_bytes + 1)
                entries.append(Entry(object_id, parent_id, EntryType.FILE, child.name, data))
            else:
                raise ValueError(f"input is not a file or directory: {child}")

    add_children(root, ROOT_ID)
    next_id = ROOT_ID + 1 + len(entries)
    if version == 6:
        return create_v6(V6Snapshot(tuple(entries), next_id))
    snapshot = Snapshot(tuple(entries), next_id, expanded=expanded, version=version)
    return create_volume(snapshot, expanded=expanded, version=version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("disk", type=Path)
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--generations", action="store_true",
                        help="create a two-generation volume")
    parser.add_argument("--tree", type=Path, metavar="DIRECTORY",
                        help="format a directory tree as an experimental typed volume")
    typed_layout = parser.add_mutually_exclusive_group()
    typed_layout.add_argument("--expanded", action="store_true",
                              help="use the 64-data-sector typed layout with 8192 bytes per file")
    typed_layout.add_argument("--large", action="store_true",
                              help="use the 120-data-sector typed layout with 16384 bytes per file")
    typed_layout.add_argument("--v6", action="store_true",
                              help="use the detached read-only layout with 65536 bytes per file")
    parser.add_argument("--previous", type=Path,
                        help="copy a prior generation volume and commit a new snapshot")
    args = parser.parse_args()
    if args.disk.is_symlink() or (args.disk.exists() and not args.disk.is_file()):
        parser.error("disk output must be a regular image file")
    if args.tree is not None:
        if args.files or args.generations or args.previous:
            parser.error("--tree cannot be combined with flat files or generation options")
        if args.disk.resolve().is_relative_to(args.tree.resolve()):
            parser.error("disk output must be outside the input tree")
    if args.expanded and args.tree is None:
        parser.error("--expanded requires --tree")
    if args.large and args.tree is None:
        parser.error("--large requires --tree")
    if args.v6 and args.tree is None:
        parser.error("--v6 requires --tree")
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
        if args.tree is not None:
            version = 6 if args.v6 else 5 if args.large else None
            disk = directory_image(args.tree, expanded=args.expanded, version=version)
        elif args.generations:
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
