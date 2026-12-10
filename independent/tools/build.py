"""Build an x86-64 UEFI disk image from the original assembly sources."""

import argparse
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

from disk import write_disk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from language.compiler import compile_source

AMD64 = 0x8664
FILE_ALIGNMENT = 512
PAGE_ALIGNMENT = 4096


def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary


def assemble(source, clang, temporary, *, test_mode=0, console=False, desktop=False, deny_volume_exec=False,
             installed_disk=False):
    obj = temporary / (source.stem + ".obj")
    subprocess.run(
        [clang, "--target=x86_64-pc-windows-msvc", f"-Wa,-defsym,INVARIANT_TEST={test_mode}",
         f"-Wa,-defsym,INVARIANT_CONSOLE={int(console)}",
         f"-Wa,-defsym,INVARIANT_DESKTOP={int(desktop)}",
         f"-Wa,-defsym,INVARIANT_DENY_VOLUME_EXEC={int(deny_volume_exec)}",
         f"-Wa,-defsym,INVARIANT_INSTALLED_DISK={int(installed_disk)}",
         "-I", str(temporary), "-c", str(source), "-o", str(obj)],
        cwd=ROOT,
        check=True,
    )
    data = obj.read_bytes()
    machine, section_count = struct.unpack_from("<HH", data)
    optional_header_size, = struct.unpack_from("<H", data, 16)
    if machine != AMD64 or optional_header_size or 20 + 40 * section_count > len(data):
        raise ValueError(f"{source} did not produce a supported AMD64 COFF object")
    payload = None
    for offset in range(20, 20 + section_count * 40, 40):
        name, _, _, size, start, _, _, relocations, _, _ = struct.unpack_from(
            "<8sIIIIIIHHI", data, offset
        )
        if relocations:
            raise ValueError(f"{source} has unresolved COFF relocations")
        if size == 0:
            continue
        if name != b".text\0\0\0" or payload is not None or not start or start + size > len(data):
            raise ValueError(f"{source} must emit exactly one nonempty .text section")
        payload = data[start:start + size]
    if payload is None:
        raise ValueError(f"{source} has no .text bytes")
    return payload


def pe32_plus(code):
    """Wrap position-independent assembly in an EFI application image."""
    pe_offset = 0x80
    optional_size = 240
    header_size = FILE_ALIGNMENT
    text_rva = PAGE_ALIGNMENT
    reloc_rva = text_rva + align(len(code), PAGE_ALIGNMENT)
    text_size = align(len(code), FILE_ALIGNMENT)
    # The relocation directory contains padding only. Code uses RIP-relative
    # addresses and is valid at every firmware-selected image base.
    reloc = struct.pack("<IIHH", text_rva, 12, 0, 0)
    reloc_size = FILE_ALIGNMENT
    image = bytearray(header_size + text_size + reloc_size)
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, pe_offset)
    image[pe_offset:pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", image, pe_offset + 4, AMD64, 2, 0, 0, 0, optional_size, 0x0022)

    optional = pe_offset + 24
    struct.pack_into("<HBBIIIII", image, optional, 0x20B, 0, 0, text_size, reloc_size, 0,
                     text_rva, text_rva)
    struct.pack_into("<QII", image, optional + 24, 0x400000, PAGE_ALIGNMENT, FILE_ALIGNMENT)
    struct.pack_into("<IIIHH", image, optional + 56,
                     reloc_rva + PAGE_ALIGNMENT, header_size, 0, 10, 0x0140)
    struct.pack_into("<QQQQII", image, optional + 72, 0, 0, 0, 0, 0, 16)
    struct.pack_into("<II", image, optional + 112 + 5 * 8, reloc_rva, len(reloc))

    sections = optional + optional_size
    section_format = "<8sIIIIIIHHI"
    struct.pack_into(section_format, image, sections, b".text", len(code), text_rva, text_size,
                     header_size, 0, 0, 0, 0, 0x60000020)
    struct.pack_into(section_format, image, sections + 40, b".reloc", len(reloc), reloc_rva,
                     reloc_size, header_size + text_size, 0, 0, 0, 0, 0x42000040)
    image[header_size:header_size + len(code)] = code
    image[header_size + text_size:header_size + text_size + len(reloc)] = reloc
    return bytes(image)


def assemble_kernel(clang, temporary, *, test_mode=0, console=False, desktop=False, deny_volume_exec=False,
                    installed_disk=False):
    for name in ("status", "overflow"):
        source = ROOT / "userland" / f"{name}.iv"
        (temporary / f"{name}.ivx").write_bytes(compile_source(source.read_text(encoding="utf-8")))
    return assemble(ROOT / "kernel" / "entry.s", clang, temporary, test_mode=test_mode,
                    console=console, desktop=desktop, deny_volume_exec=deny_volume_exec,
                    installed_disk=installed_disk)


def build(output, clang, *, console=False, desktop=False, deny_volume_exec=False):
    with tempfile.TemporaryDirectory(prefix="invariant-build-") as temp:
        temporary = Path(temp)
        loader = pe32_plus(assemble(ROOT / "boot" / "uefi.s", clang, temporary))
        kernel = assemble_kernel(clang, temporary, console=console, desktop=desktop,
                                 deny_volume_exec=deny_volume_exec)
    output.mkdir(parents=True, exist_ok=True)
    (output / "BOOTX64.EFI").write_bytes(loader)
    (output / "KERNEL.BIN").write_bytes(kernel)
    write_disk(output / "invariant-os.img", loader, kernel)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    session = parser.add_mutually_exclusive_group()
    session.add_argument("--console", action="store_true", help="include the interactive native serial console")
    session.add_argument("--desktop", action="store_true", help="include the native graphical desktop")
    parser.add_argument("--deny-volume-exec", action="store_true",
                        help="build a kernel that denies all launches from the data volume")
    parser.add_argument("--clang", default="clang")
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None:
        parser.error(f"assembly tool not found: {args.clang}")
    output = args.output or ROOT / "build"
    if args.output is None:
        if args.console:
            output /= "console"
        if args.desktop:
            output /= "desktop"
    if args.output is None and args.deny_volume_exec:
        output /= "deny-volume-exec"
    build(output, clang, console=args.console, desktop=args.desktop, deny_volume_exec=args.deny_volume_exec)
    print(output.resolve() / "invariant-os.img")


if __name__ == "__main__":
    main()
