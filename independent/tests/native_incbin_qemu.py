"""Verify scoped raw binary inclusion with the kernel's real IVX blobs."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import exit_status
from native_memory_qemu import run_assembly_fixture
from run_qemu import ROOT

from language.assembler import AssemblyError, assemble_raw, assemble_source
from language.compiler import compile_source
from language.include_pack import encode_include_pack


HEADER = ".raw\n.entry uefi_entry\n"
OUTPUT = "out.bin"
PREVIOUS = b"Previous binary output.\n"
SOURCE = HEADER + """uefi_entry: .byte 0x90
.zero 4093
status_start: .INCBIN "obj/status.ivx" # crosses a page
.include "parts/tables.inc"
.if 0
    .incbin "not/granted"
.endif
.incbin "/obj/status.ivx"
.byte 0x55
"""
DORMANT = HEADER + "uefi_entry: ret\n.if 0\n.incbin \"not/granted\"\n.endif\n"
MISSING = HEADER + 'uefi_entry: .incbin "direct.asm"\n'
OVERFLOW = HEADER + 'uefi_entry: ret\n.zero 16383\n.incbin "obj/status.ivx"\n'
IVX = '.entry start\nstart: .incbin "obj/status.ivx"\n'
DIRECT = HEADER + 'uefi_entry: .incbin "missing.asm"\n'


def incbin_artifacts():
    status, overflow = (compile_source((ROOT / "userland" / f"{name}.iv").read_text(encoding="utf-8"))
                        for name in ("status", "overflow"))
    pack = encode_include_pack({
        "/obj/status.ivx": status,
        "/obj/overflow.ivx": overflow,
        "/obj/empty.bin": b"",
        "/parts/tables.inc": b'table: .incbin "obj/overflow.ivx"\n.incbin "obj/empty.bin"\n',
    })
    return pack, b"\x90" + bytes(4093) + status + overflow + status + b"\x55"


def launch(source, output=OUTPUT, *, pack="data.pack", status=0):
    args = f"run assembler.ivx {source} /notes/{output}"
    if pack is not None:
        args += f" {pack}"
    return args.encode("ascii"), exit_status(status)


def require_reject(assemble, source, **binding):
    try:
        assemble(source, **binding)
    except AssemblyError:
        return
    raise RuntimeError("hosted assembler accepted the invalid binary inclusion")


def check_native_incbin(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    pack, expected = incbin_artifacts()
    if assemble_raw(SOURCE, include_pack=pack) != expected or assemble_raw(DORMANT) != b"\xc3":
        raise RuntimeError("hosted binary inclusion changed the scoped payload bytes")
    require_reject(assemble_raw, SOURCE)
    require_reject(assemble_raw, MISSING, include_pack=pack)
    require_reject(assemble_raw, OVERFLOW, include_pack=pack)
    require_reject(assemble_source, IVX, include_pack=pack)
    require_reject(assemble_raw, DIRECT, include_file=("missing.asm", MISSING))

    binary = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(binary),
                    "--clang", clang, "--with-include"], check=True, timeout=timeout)
    tools = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", binary.read_bytes()),
    )
    target = Entry(9, 2, EntryType.FILE, OUTPUT, PREVIOUS)
    skipped = Entry(7, 2, EntryType.FILE, "skip.bin", PREVIOUS)
    positive = tools + (
        Entry(4, 1, EntryType.FILE, "good.asm", SOURCE.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "skip.asm", DORMANT.encode("ascii")),
        Entry(6, 1, EntryType.FILE, "data.pack", pack),
    )
    prior = b"cat /notes/out.bin", PREVIOUS
    cold = [(b"ls /notes", b"out.bin")]
    example = scratch / "packed-blobs"
    positive_log = run_assembly_fixture(
        configuration, example, image, timeout, positive + (skipped, target),
        positive + (replace(skipped, data=b"\xc3"), replace(target, data=expected)), 3,
        [prior, launch("good.asm", pack=None, status=1), prior, launch("good.asm"),
         launch("skip.asm", "skip.bin", pack=None), launch("good.asm", pack=None, status=1)],
        cold, version=5,
    )

    negatives = tools + (
        Entry(4, 1, EntryType.FILE, "missing.asm", MISSING.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "wide.asm", OVERFLOW.encode("ascii")),
        Entry(6, 1, EntryType.FILE, "ivx.asm", IVX.encode("ascii")),
        Entry(7, 1, EntryType.FILE, "direct.asm", DIRECT.encode("ascii")),
        Entry(8, 1, EntryType.FILE, "data.pack", pack),
        target,
    )
    negative_log = run_assembly_fixture(
        configuration, scratch / "rejected-blobs", image, timeout, negatives, negatives, 1,
        [prior, launch("missing.asm", status=1), prior, launch("wide.asm", status=1), prior,
         launch("ivx.asm", status=1), prior,
         launch("direct.asm", pack="missing.asm", status=1), prior],
        [prior], version=5,
    )
    if evidence:
        stem = "native-assembler-incbin"
        (evidence / f"{stem}.txt").write_bytes(positive_log + negative_log)
        (evidence / f"{stem}.asm").write_text(SOURCE, encoding="ascii")
        (evidence / f"{stem}.pack").write_bytes(pack)
        (evidence / f"{stem}.bin").write_bytes(expected)
        (evidence / f"{stem}-seed.raw").write_bytes((example / "source.raw").read_bytes())
        (evidence / f"{stem}-export.raw").write_bytes((example / "export.raw").read_bytes())
    print("PASS native .incbin preserves real IVX bytes across a page, enforces pack scope, "
          "and preserves committed output on rejection", flush=True)
