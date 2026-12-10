"""Pack the real kernel unit and IVX programs needed by the native link probe."""

import argparse
from pathlib import Path

from build import ROOT
from language.compiler import compile_source, write_image
from language.include_pack import encode_include_pack


DECLARATIONS = (
    ("kernel/paging.inc", ("VM_USER_CODE_MAX_PAGES", "VM_VOLUME_DATA_MAX_PAGES")),
    ("kernel/entry.s", ("IMAGE_VOLUME_IVX", "IMAGE_NATIVE_BAD_ENTRY",
                       "IMAGE_NATIVE_STATUS", "IMAGE_NATIVE_OVERFLOW")),
)
INPUT_PATHS = (
    "boot/abi.inc", "boot/serial.inc", "kernel/native.inc", "userland/status.iv", "userland/overflow.iv",
    "language/examples/kernel-unit.asm", "language/examples/kernel-link-probe.asm",
    "language/examples/kernel-serial-unit.asm", "language/examples/kernel-serial-link-probe.asm",
    "language/examples/kernel-link-probe-support.asm",
    *(path for path, _ in DECLARATIONS),
)
PROBE_SUCCESS = b"INV IVKO link probe: real native_validate accepted and rejected expected images"
PROBE_FAILURE = b"INV IVKO link probe: validation failed"


def module_profile() -> bytes:
    lines = []
    for path, symbols in DECLARATIONS:
        declarations = (ROOT / path).read_bytes().splitlines(keepends=True)
        for symbol in symbols:
            prefix = f".equ {symbol},".encode("ascii")
            matches = [line for line in declarations if line.startswith(prefix)]
            if len(matches) != 1:
                raise ValueError(f"expected one definition of {symbol} in {path}")
            lines.append(matches[0].rstrip(b"\r\n") + b"\n")
    return b"".join(lines)


def kernel_source_pack(*, full_serial: bool = False, empty_ivx: bool = False) -> bytes:
    files = {
        "boot/abi.inc": (ROOT / "boot/abi.inc").read_bytes(),
        "kernel/module-profile.inc": module_profile(),
        "kernel/native.inc": (ROOT / "kernel/native.inc").read_bytes(),
        "messages/passing.bin": PROBE_SUCCESS + b"\r\n\0",
        "messages/failing.bin": PROBE_FAILURE + b"\r\n\0",
    }
    serial = (ROOT / "boot/serial.inc").read_bytes()
    if full_serial:
        files["boot/serial.inc"] = serial
    else:
        prefix, separator, _ = serial.partition(b"\nserial_hex64:")
        if not separator:
            raise ValueError("expected the serial_hex64 boundary in boot/serial.inc")
        files["boot/serial-prefix.inc"] = prefix + b"\n"
    for name in ("status", "overflow"):
        payload = b""
        if not empty_ivx:
            source = (ROOT / "userland" / f"{name}.iv").read_text(encoding="utf-8")
            payload = compile_source(source)
        files[f"{name}.ivx"] = payload
    return encode_include_pack(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--full-serial", action="store_true",
                        help="pack the original serial unit for multi-object linking")
    parser.add_argument("--empty-ivx", action="store_true", help="reserve slots for guest-compiled IVX1 payloads")
    args = parser.parse_args()
    try:
        if args.output.resolve() in {(ROOT / name).resolve() for name in INPUT_PATHS}:
            raise ValueError("pack output must differ from the kernel sources")
        write_image(args.output, kernel_source_pack(full_serial=args.full_serial, empty_ivx=args.empty_ivx))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
