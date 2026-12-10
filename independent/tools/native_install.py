"""Install Invariant OS from its own EFI application into a disposable QEMU disk."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from directory_volume import LARGE_DISK_SIZE, EntryType, recover_volume
from disk import DISK_SECTORS, SECTOR_SIZE, open_regular_image
from install import build_installed_disk
from install_media import (
    MAX_PAYLOAD_BYTES, build_native_media, build_native_media_from_payload,
    encode_install_payload,
)
from run_qemu import (
    add_options, check_export_destination, command, image_option, publish_export,
    qemu_configuration, read_disk_image,
)
from volume_v6 import DISK_BYTES as V6_DISK_BYTES, MARKER as V6_MARKER, recover_volume as recover_v6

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


def read_install_input(path: Path, member: str | None = None) -> bytes:
    if member is None:
        with open_regular_image(path) as stream:
            return stream.read(MAX_PAYLOAD_BYTES + 1)
    with open_regular_image(path) as stream:
        marker = stream.read(SECTOR_SIZE)
        if marker == V6_MARKER:
            image = marker + stream.read(V6_DISK_BYTES + 1 - len(marker))
            snapshot = recover_v6(image).snapshot
        else:
            image = marker + stream.read(LARGE_DISK_SIZE + 1 - len(marker))
            _, snapshot = recover_volume(image)
    entry = snapshot.lookup(member)
    if entry.kind != EntryType.FILE:
        raise ValueError("Installer payload member must be a regular file")
    return entry.data


def native_install(configuration, destination: Path, clang: str, volume: Path | None, timeout: float,
                   *, payload: bytes | None = None):
    check_export_destination(destination)
    if volume is not None and payload is not None:
        raise ValueError("Choose either a root seed or a complete installer payload")
    with TemporaryDirectory(prefix="invariant-native-install-") as temp:
        scratch = Path(temp)
        reference, media, target = (scratch / name for name in ("reference.raw", "media.raw", "target.raw"))
        if payload is None:
            build_installed_disk(reference, clang, volume)
            build_native_media(media, reference, clang)
        else:
            build_native_media_from_payload(media, payload, clang)
        create_install_target(target)
        status = subprocess.run(installer_command(configuration, media, target, scratch),
                                stdin=subprocess.DEVNULL, timeout=timeout).returncode
        if status != INSTALL_EXIT_STATUS:
            raise ValueError(f"native installer did not complete (QEMU status {status})")
        installed = read_disk_image(target)
        if payload is None and installed != read_disk_image(reference):
            raise ValueError("native installer output differs from the verified source image")
        if payload is not None and encode_install_payload(target) != payload:
            raise ValueError("native installer output differs from the supplied payload")
        publish_export(destination, installed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    parser.add_argument("output", type=Path, help="new regular raw disk image to publish")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--volume", type=Path, help="seed the guest from an existing generation image")
    source.add_argument("--payload", type=Path, help="install an existing sparse INSTALL.BIN")
    source.add_argument("--payload-volume", nargs=2, metavar=("VOLUME", "MEMBER"),
                        help="read INSTALL.BIN at an absolute path in a typed volume export")
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--timeout", type=float, default=45)
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None or args.timeout <= 0:
        parser.error("provide an available Clang and a positive timeout")
    try:
        payload = None
        if args.payload is not None:
            payload = read_install_input(args.payload)
        elif args.payload_volume is not None:
            image, member = args.payload_volume
            payload = read_install_input(Path(image), member)
        native_install(qemu_configuration(args), args.output, clang, args.volume, args.timeout, payload=payload)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    except KeyboardInterrupt:
        return 130
    print(args.output.resolve(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
