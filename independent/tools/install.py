"""Build an installed Invariant OS raw image on the development host."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import ROOT, assemble, assemble_kernel, pe32_plus
from directory_volume import Entry, EntryType, Snapshot, create_volume
from disk import INSTALLED_VOLUME_SIZES, open_regular_image, validate_install_volume, write_disk
from language.compiler import compile_source


def default_install_volume() -> bytes:
    application = compile_source("task status { 70 3 add to_status exit }")
    return create_volume(Snapshot((
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 2, EntryType.FILE, "welcome.txt", b"Welcome to Invariant OS.\n"),
        Entry(4, 1, EntryType.FILE, "app.ivx", application),
    ), 5))


def build_installed_disk(output: Path, clang: str, volume_path: Path | None = None,
                         *, desktop: bool = False, deny_volume_exec: bool = False) -> None:
    """Build from original sources and publish a new fixed-layout image."""
    if os.path.lexists(output):
        raise FileExistsError(f"Installed disk destination already exists: {output}")
    volume = None
    if volume_path is not None:
        with open_regular_image(volume_path) as image:
            volume = image.read(max(INSTALLED_VOLUME_SIZES) + 1)
        validate_install_volume(volume)

    with TemporaryDirectory(prefix="invariant-install-") as scratch:
        temporary = Path(scratch)
        loader = pe32_plus(assemble(ROOT / "boot" / "uefi.s", clang, temporary))
        session_flags = {"desktop": True} if desktop else {"console": True}
        if deny_volume_exec:
            session_flags["deny_volume_exec"] = True
        kernel = assemble_kernel(clang, temporary, installed_disk=True, **session_flags)
        if volume is None:
            if desktop:
                counter = assemble(ROOT / "userland" / "counter.s", clang, temporary, desktop=True)
                status = assemble(ROOT / "userland" / "status_window.s", clang, temporary, desktop=True)
                volume = create_volume(Snapshot((
                    Entry(2, 1, EntryType.FILE, "counter.ivx", counter),
                    Entry(3, 1, EntryType.FILE, "status.ivx", status),
                ), 4))
            else:
                volume = default_install_volume()
        write_disk(output, loader, kernel, volume=volume)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new regular raw disk image to create")
    parser.add_argument("--volume", type=Path, help="use an existing valid generation image")
    parser.add_argument("--desktop", action="store_true", help="boot the native graphical desktop")
    parser.add_argument("--deny-volume-exec", action="store_true", help="deny programs loaded from the volume")
    parser.add_argument("--clang", default="clang")
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None:
        parser.error(f"assembly tool not found: {args.clang}")
    try:
        build_installed_disk(args.output, clang, args.volume, desktop=args.desktop,
                             deny_volume_exec=args.deny_volume_exec)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
