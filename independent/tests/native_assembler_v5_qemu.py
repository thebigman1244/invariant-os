"""Assemble an exact 16 KiB IVX2 on V5 using four output descriptors."""

from dataclasses import replace
import struct
import subprocess
import sys

from directory_volume import Entry, EntryType, Snapshot, create_volume
from language.assembler import assemble_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT


PAGE_BYTES = 4096
SOURCE_BYTES = 2 * PAGE_BYTES
OUTPUT_BYTES = 4 * PAGE_BYTES
ENTRY = 3 * PAGE_BYTES


def four_page_assembly(*, overflow=False):
    # The first helper ends after 26 bytes of file data. The 23-byte entry
    # routine calls back into that helper before exiting from the fourth page.
    source = f""".ivx2 7
.equ BeforeEntry, 3 * 4096 - 26
.equ AfterEntry, 4096 - 23 + {int(overflow)}
.entry start
first: mov edi,71
ret
.zero BeforeEntry
start: call first
mov r8d,2
add edi,r8d
mov eax,1
int 0x80
ud2
.zero AfterEntry
"""
    comment = "# Pad to the native assembler's 8192-byte source boundary.\n"
    gap = SOURCE_BYTES - len(source)
    return source + (comment * ((gap + len(comment) - 1) // len(comment)))[:gap]


def check_native_assembler_v5(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    assembler = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(assembler),
                    "--clang", clang], check=True, timeout=timeout)
    source = four_page_assembly()
    hosted = assemble_source(source)
    if (len(source) != SOURCE_BYTES or len(hosted) != OUTPUT_BYTES
            or struct.unpack_from("<4sIIII", hosted) != (b"IVX2", 2, OUTPUT_BYTES, ENTRY, 7)
            or any(hosted[26:ENTRY]) or any(hosted[ENTRY + 23:])):
        raise RuntimeError("wide guest assembler fixture missed an exact source, padding, or IVX2 boundary")
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", assembler.read_bytes()),
        Entry(4, 1, EntryType.FILE, "four.asm", source.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "overflow.asm", four_page_assembly(overflow=True).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "negative.asm", b".ivx2 7\n.entry start\nstart: ret\n.zero -1\n"),
    )
    output = Entry(9, 2, EntryType.FILE, "four.ivx", OLD_EXECUTABLE)
    run = b"run /notes/four.ivx"
    ready = (run, exit_status(73))
    fixture = scratch / "four-page-assembly"
    log = run_assembly_fixture(configuration, fixture, image, timeout, inputs + (output,),
                               inputs + (replace(output, data=hosted),), 2, [
        assemble_in_guest("negative.asm", "four.ivx", 1),
        (run, exit_status(17)),
        assemble_in_guest("four.asm", "four.ivx"),
        ready,
        assemble_in_guest("overflow.asm", "four.ivx", 1),
        ready,
    ], [ready], version=5)
    if evidence:
        (evidence / "native-assembler-v5.txt").write_bytes(log)
        (evidence / "native-assembler-v5.raw").write_bytes((fixture / "export.raw").read_bytes())
        seed = Snapshot((*inputs[:3], replace(output, data=b"")), 10, version=5)
        (evidence / "native-assembler-v5-seed.raw").write_bytes(create_volume(seed))
    print("PASS guest assembly publishes an exact 16 KiB IVX2 on V5, preserves output on overflow, "
          "and runs from page four after cold boot", flush=True)
