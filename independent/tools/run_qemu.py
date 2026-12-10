"""Boot the independent image in a disposable x86-64 QEMU guest."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from directory_volume import (
    EXPANDED_VOLUME_MARKER,
    LARGE_VOLUME_MARKER,
    VOLUME_MARKER as DIRECTORY_VOLUME_MARKER,
    recover_volume,
)
from disk import (
    DISK_SECTORS, INSTALLED_VOLUME_FIRST_LBA, SECTOR_SIZE, open_regular_image,
    read_installed_volume, restore_installed_gpt,
)
from generations import committed_slots
from mkvolume import SECTOR
from volume_v6 import (
    DISK_BYTES as V6_DISK_BYTES, MARKER as V6_MARKER,
    SLOT_BYTES as V6_SLOT_BYTES, SLOT_STARTS as V6_SLOT_STARTS,
    decode_slot as decode_v6_slot, recover_volume as recover_v6_volume,
)

EXPORT_EXIT_STATUS = 33
ROOT = Path(__file__).resolve().parents[1]


def qemu_configuration(args):
    executable = shutil.which(args.qemu)
    if executable is None:
        raise ValueError(f"QEMU executable not found: {args.qemu}")
    executable = Path(executable).resolve()
    # QEMU distributions name the non-secure x64 CODE and variable template differently.
    bundled = executable.parent.parent / "share" / "qemu"
    installed = executable.parent / "share"
    pairs = [
        (bundled / "edk2-x86_64-code.fd", bundled / "edk2-i386-vars.fd"),
        (installed / "edk2-x86_64-code.fd", installed / "edk2-i386-vars.fd"),
        (Path("/usr/share/OVMF/OVMF_CODE_4M.fd"), Path("/usr/share/OVMF/OVMF_VARS_4M.fd")),
    ]
    if args.firmware_code or args.firmware_vars:
        if not args.firmware_code or not args.firmware_vars:
            raise ValueError("supply both OVMF code and variable template paths")
        pairs = [(Path(args.firmware_code), Path(args.firmware_vars))]
    for code, variables in pairs:
        if code.is_file() and variables.is_file():
            return executable, code.resolve(), variables.resolve()
    raise ValueError("OVMF firmware pair missing; pass --firmware-code and --firmware-vars")


def image_option(path):
    return str(path.resolve()).replace(",", ",,")


def command(configuration, image, scratch, memory=256, serial="stdio", *,
            data_fixture=None, data_readonly=False, graphical=False, no_vga=False,
            export_volume=False, installed_disk=False):
    executable, code, template = configuration
    if not image.is_file():
        raise ValueError(f"image is not a regular file: {image}")
    variables = scratch / "vars.fd"
    shutil.copyfile(template, variables)
    args = [
        str(executable),
        "-machine", "q35,accel=tcg",
        "-cpu", "qemu64",
        "-m", str(memory),
        "-smp", "1",
        "-nic", "none",
        "-no-reboot",
        "-monitor", "none",
        "-serial", serial,
        "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={image_option(code)}",
        "-drive", f"if=pflash,format=raw,unit=1,file={image_option(variables)}",
    ]
    if installed_disk:
        if data_fixture is not None:
            raise ValueError("an installed disk already contains its data volume")
        args.extend([
            "-drive", f"if=none,id=invariantdata,format=raw,readonly={'on' if data_readonly else 'off'},file={image_option(image)}",
            "-device", "virtio-blk-pci,disable-modern=on,addr=05.0,drive=invariantdata,bootindex=1",
        ])
    else:
        args.extend(["-drive", f"if=ide,index=0,format=raw,snapshot=on,file={image_option(image)}"])
    if export_volume or installed_disk:
        args.extend(["-device", "isa-debug-exit,iobase=0xf4,iosize=4"])
    if no_vga:
        args.extend(["-vga", "none"])
    if not graphical:
        args.extend(["-display", "none"])
    if data_fixture is not None:
        data_disk = scratch / "data.raw"
        with data_disk.open("xb") as stream:
            stream.write(data_fixture)
        args.extend([
            "-drive", f"if=none,id=invariantdata,format=raw,readonly={'on' if data_readonly else 'off'},file={image_option(data_disk)}",
            "-device", "virtio-blk-pci,disable-modern=on,addr=05.0,drive=invariantdata",
        ])
    return args


def add_options(parser):
    parser.add_argument("--qemu", default="qemu-system-x86_64")
    parser.add_argument("--firmware-code", default=os.environ.get("INVARIANT_OVMF_CODE"))
    parser.add_argument("--firmware-vars", default=os.environ.get("INVARIANT_OVMF_VARS"))


def export_generation(image):
    if image[:SECTOR] == V6_MARKER:
        return recover_v6_volume(image).generation
    if image[:SECTOR] in (DIRECTORY_VOLUME_MARKER, EXPANDED_VOLUME_MARKER, LARGE_VOLUME_MARKER):
        active, _ = recover_volume(image)
        return active.generation
    slots = committed_slots(image, validate_payloads=True)
    if slots:
        return slots[0].generation
    raise ValueError("volume contains no valid committed generation")


def verify_export(initial, updated, initial_generation):
    if len(initial) != len(updated) or initial[:SECTOR] != updated[:SECTOR]:
        raise ValueError("guest output changed the volume format")
    if initial[:SECTOR] == V6_MARKER:
        current = recover_v6_volume(updated)
        generation = current.generation
        if generation > initial_generation:
            previous_slot = 1 - current.slot
            start = V6_SLOT_STARTS[previous_slot]
            previous_bytes = updated[start:start + V6_SLOT_BYTES]
            previous = decode_v6_slot(previous_bytes, previous_slot)
            if previous.generation != generation - 1:
                raise ValueError("V6 guest output is missing the previous committed generation")
            if generation == initial_generation + 1 and previous_bytes != initial[start:start + V6_SLOT_BYTES]:
                raise ValueError("V6 guest output changed the previous committed slot")
    else:
        generation = export_generation(updated)
    if generation < initial_generation or (generation == initial_generation and updated != initial):
        raise ValueError("guest output does not contain the expected committed volume")
    return generation


def publish_export(destination, image):
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".invariant-volume-",
                                     delete=False) as stream:
        staging = Path(stream.name)
        try:
            stream.write(image)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(staging, destination)
        finally:
            staging.unlink()


def check_export_destination(destination):
    if os.path.lexists(destination):
        raise FileExistsError(f"export destination already exists: {destination}")
    if not destination.parent.is_dir():
        raise ValueError(f"export destination directory is missing: {destination.parent}")


def read_disk_image(path):
    size = DISK_SECTORS * SECTOR_SIZE
    with open_regular_image(path) as stream:
        image = stream.read(size + 1)
    if len(image) != size:
        raise ValueError(f"installed disk must contain exactly {DISK_SECTORS} sectors")
    return image


def run_installed(configuration, args):
    destination = args.export_installed_disk
    if destination is not None:
        check_export_destination(destination)
    initial_image = read_disk_image(args.installed_disk)
    with tempfile.TemporaryDirectory(prefix="invariant-installed-") as temp:
        scratch = Path(temp)
        attached = scratch / "installed.raw"
        # QEMU sees only a disposable copy, including in read-only mode.
        attached.write_bytes(initial_image)
        with attached.open("r+b") as private_disk:
            restored = restore_installed_gpt(private_disk)
        if restored:
            print("Restored installed GPT on the disposable disk copy", flush=True)
            if destination is not None:
                initial_image = read_disk_image(attached)
        initial_volume = read_installed_volume(attached)
        initial_generation = export_generation(initial_volume)
        status = subprocess.call(command(configuration, attached, scratch, args.memory,
                                         data_readonly=destination is None, graphical=args.display,
                                         installed_disk=True))
        if status != EXPORT_EXIT_STATUS:
            raise ValueError(f"guest did not complete a clean exit (QEMU status {status})")
        if destination is None:
            return 0
        updated_image = read_disk_image(attached)
        start = INSTALLED_VOLUME_FIRST_LBA * SECTOR_SIZE
        end = start + len(initial_volume)
        before, after = memoryview(initial_image), memoryview(updated_image)
        if before[:start] != after[:start] or before[end:] != after[end:]:
            raise ValueError("guest output changed sectors outside the installed data partition")
        generation = verify_export(initial_volume, read_installed_volume(attached), initial_generation)
        publish_export(destination, updated_image)
        print(f"Exported installed disk generation {generation} to {destination}")
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    images = parser.add_mutually_exclusive_group()
    images.add_argument("--image", type=Path)
    images.add_argument("--installed-disk", type=Path,
                        help="boot a disposable copy of a disk created by tools/install.py")
    parser.add_argument("--export-installed-disk", type=Path, metavar="DESTINATION",
                        help="export the installed disk after a clean console exit")
    parser.add_argument("--display", action="store_true", help="open the QEMU display window")
    parser.add_argument("--volume", type=Path, help="copy a regular Invariant volume into a read-only guest disk")
    parser.add_argument("--export-volume", type=Path, metavar="DESTINATION",
                        help="run with a writable copy of --volume and export it on clean console exit")
    parser.add_argument("--memory", type=int, default=256, metavar="MIB")
    args = parser.parse_args()
    if args.memory < 128:
        parser.error("guest needs at least 128 MiB for this firmware profile")
    if args.installed_disk is not None and (args.volume is not None or args.export_volume is not None):
        parser.error("--installed-disk already contains a data volume")
    if args.export_installed_disk is not None and args.installed_disk is None:
        parser.error("--export-installed-disk requires --installed-disk")
    destination = args.export_volume
    if destination is not None and args.volume is None:
        parser.error("--export-volume requires --volume")
    image = args.image
    if image is None:
        build_directory = ROOT / "build"
        if destination is not None:
            build_directory /= "console"
        image = build_directory / "invariant-os.img"
    try:
        configuration = qemu_configuration(args)
        if args.installed_disk is not None:
            return run_installed(configuration, args)
        volume = None
        if args.volume:
            if not args.volume.is_file():
                raise ValueError("volume must be a regular image file")
            with args.volume.open("rb") as stream:
                volume = stream.read(V6_DISK_BYTES + 1)
            if volume[:512] == V6_MARKER:
                if len(volume) != V6_DISK_BYTES:
                    raise ValueError("V6 volume must contain exactly 4151 sectors")
            elif not 1024 <= len(volume) <= 1024 * 1024 or len(volume) % 512:
                raise ValueError("volume must contain 2 to 2048 complete 512-byte sectors")
        if destination is not None:
            check_export_destination(destination)
            initial_generation = export_generation(volume)
        with tempfile.TemporaryDirectory(prefix="invariant-qemu-") as temp:
            scratch = Path(temp)
            status = subprocess.call(command(configuration, image, scratch, args.memory,
                                             data_fixture=volume, data_readonly=destination is None,
                                             graphical=args.display, export_volume=destination is not None))
            if destination is None:
                return status
            if status != EXPORT_EXIT_STATUS:
                raise ValueError(f"guest did not complete a clean exit (QEMU status {status})")
            with (scratch / "data.raw").open("rb") as stream:
                updated = stream.read(len(volume) + 1)
            generation = verify_export(volume, updated, initial_generation)
            publish_export(destination, updated)
            print(f"Exported generation {generation} to {destination}")
            return 0
    except (OSError, ValueError) as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
