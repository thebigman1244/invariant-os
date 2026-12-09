"""Install Invariant OS from its own EFI application into a disposable QEMU disk."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from disk import DISK_SECTORS, SECTOR_SIZE
from install import build_installed_disk
from install_media import build_native_media
from run_qemu import (
    add_options, check_export_destination, command, image_option, publish_export,
    qemu_configuration, read_disk_image,
)

TARGET_MARKER = b"INVTGT01".ljust(SECTOR_SIZE, b"\0")
INSTALL_EXIT_STATUS = 35
INSTALL_REJECTED_STATUS = 37


def create_install_target(path: Path) -> None:
    with path.open("xb") as target:
        target.truncate(DISK_SECTORS * SECTOR_SIZE)
        target.write(TARGET_MARKER)


def installer_command(configuration, media: Path, target: Path, scratch: Path):
    args = command(configuration, media, scratch, no_vga=True, export_volume=True)
    args.extend([
        "-drive", f"if=none,id=installtarget,format=raw,file={image_option(target)}",
        "-device", "virtio-blk-pci,disable-modern=on,addr=05.0,drive=installtarget",
    ])
    return args


def native_install(configuration, destination: Path, clang: str, volume: Path | None, timeout: float):
    check_export_destination(destination)
    with TemporaryDirectory(prefix="invariant-native-install-") as temp:
        scratch = Path(temp)
        reference, media, target = (scratch / name for name in ("reference.raw", "media.raw", "target.raw"))
        build_installed_disk(reference, clang, volume)
        build_native_media(media, reference, clang)
        create_install_target(target)
        status = subprocess.run(installer_command(configuration, media, target, scratch),
                                stdin=subprocess.DEVNULL, timeout=timeout).returncode
        if status != INSTALL_EXIT_STATUS:
            raise ValueError(f"native installer did not complete (QEMU status {status})")
        installed = read_disk_image(target)
        if installed != read_disk_image(reference):
            raise ValueError("native installer output differs from the verified source image")
        publish_export(destination, installed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    parser.add_argument("output", type=Path, help="new regular raw disk image to publish")
    parser.add_argument("--volume", type=Path, help="seed the guest from an existing generation image")
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--timeout", type=float, default=45)
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None or args.timeout <= 0:
        parser.error("provide an available Clang and a positive timeout")
    try:
        native_install(qemu_configuration(args), args.output, clang, args.volume, args.timeout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    except KeyboardInterrupt:
        return 130
    print(args.output.resolve(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
