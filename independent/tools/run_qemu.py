"""Boot the independent image in a disposable x86-64 QEMU guest."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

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


def command(configuration, image, scratch, memory=256, serial="stdio", *, data_fixture=None, data_readonly=False, graphical=False, no_vga=False):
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
        "-drive", f"if=ide,index=0,format=raw,snapshot=on,file={image_option(image)}",
    ]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    parser.add_argument("--image", type=Path, default=ROOT / "build" / "invariant-os.img")
    parser.add_argument("--display", action="store_true", help="open the QEMU display window")
    parser.add_argument("--volume", type=Path, help="copy a regular Invariant volume into a read-only guest disk")
    parser.add_argument("--memory", type=int, default=256, metavar="MIB")
    args = parser.parse_args()
    if args.memory < 128:
        parser.error("guest needs at least 128 MiB for this firmware profile")
    try:
        configuration = qemu_configuration(args)
        volume = None
        if args.volume:
            if not args.volume.is_file():
                raise ValueError("volume must be a regular image file")
            with args.volume.open("rb") as stream:
                volume = stream.read(1024 * 1024 + 1)
            if not 1024 <= len(volume) <= 1024 * 1024 or len(volume) % 512:
                raise ValueError("volume must contain 2 to 2048 complete 512-byte sectors")
        with tempfile.TemporaryDirectory(prefix="invariant-qemu-") as temp:
            return subprocess.call(command(configuration, args.image, Path(temp), args.memory,
                                           data_fixture=volume, data_readonly=True, graphical=args.display))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
