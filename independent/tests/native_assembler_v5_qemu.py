"""Assemble an exact 16 KiB IVX2 on V5 using four output descriptors."""

from dataclasses import replace
import struct
import subprocess
import sys

from directory_volume import Entry, EntryType, Snapshot, create_volume
from language.assembler import AssemblyError, assemble_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import clang_reference
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT


PAGE_BYTES = 4096
SOURCE_BYTES = 4 * PAGE_BYTES
OUTPUT_BYTES = 4 * PAGE_BYTES
ENTRY = 3 * PAGE_BYTES
DATA_PAGES = 9
ENTRY_BYTES = 19
TAIL_BYTES = bytes.fromhex("83 c7 02 c3")  # add edi, 2; ret


def pad_source(source, offset):
    comment = "# Pad the assembly source between the page boundary checks.\n"
    lines, spaces = divmod(offset - len(source), len(comment))
    return source + comment * lines + " " * spaces


def four_page_assembly(*, malformed=False):
    source = f""".ivx2 {DATA_PAGES}
.entry start
first: mov edi,71
ret
"""
    source = pad_source(source, PAGE_BYTES - 8)
    source += ".equ BeforeEntry, 3 * 4096 - 26\n.zero BeforeEntry\n"
    source = pad_source(source, 2 * PAGE_BYTES - 7)
    source += "start: call first\n"
    source = pad_source(source, 3 * PAGE_BYTES - 5)
    source += f"""call .Llast_code
mov eax,1
int 0x80
ud2
.zero 4096 - {ENTRY_BYTES} - {len(TAIL_BYTES)}
.Llast_code: add edi,2
"""
    source = pad_source(source, SOURCE_BYTES - 3)
    return source + ("bad" if malformed else "ret")


def check_native_assembler_v5(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    assembler = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(assembler),
                    "--clang", clang], check=True, timeout=timeout)
    source = four_page_assembly()
    hosted = assemble_source(source)
    seams = ((".equ BeforeEntry", PAGE_BYTES), ("start: call first", 2 * PAGE_BYTES),
             ("call .Llast_code", 3 * PAGE_BYTES))
    if (len(source) != SOURCE_BYTES or not source.endswith("ret") or len(hosted) != OUTPUT_BYTES
            or struct.unpack_from("<4sIIII", hosted) != (b"IVX2", 2, OUTPUT_BYTES, ENTRY, DATA_PAGES)
            or any(hosted[26:ENTRY]) or any(hosted[ENTRY + ENTRY_BYTES:-len(TAIL_BYTES)])
            or not hosted.endswith(TAIL_BYTES)
            or any(not source.index(line) < seam < source.index(line) + len(line) for line, seam in seams)):
        raise RuntimeError("wide guest assembler fixture missed an exact source, code, or IVX2 boundary")
    if hosted != clang_reference(source, clang, scratch, pages=DATA_PAGES):
        raise RuntimeError("hosted 16 KiB assembly differs from Clang")
    malformed = four_page_assembly(malformed=True)
    try:
        assemble_source(malformed)
    except AssemblyError:
        pass
    else:
        raise RuntimeError("hosted assembler accepted the malformed final source line")
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", assembler.read_bytes()),
        Entry(4, 1, EntryType.FILE, "four.asm", source.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "bad-final.asm", malformed.encode("ascii")),
        Entry(6, 1, EntryType.FILE, "overflow.asm", b".ivx2 9\n.entry start\nstart: ret\n.zero 16364\n"),
        Entry(7, 1, EntryType.FILE, "negative.asm", b".ivx2 9\n.entry start\nstart: ret\n.zero -1\n"),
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
        assemble_in_guest("bad-final.asm", "four.ivx", 1),
        ready,
    ], [ready], version=5)
    if evidence:
        (evidence / "native-assembler-v5.txt").write_bytes(log)
        (evidence / "native-assembler-v5.asm").write_text(source, encoding="ascii")
        (evidence / "native-assembler-v5.ivx").write_bytes(hosted)
        (evidence / "native-assembler-v5.raw").write_bytes((fixture / "export.raw").read_bytes())
        seed = Snapshot((*inputs[:3], replace(output, data=b"")), 10, version=5)
        (evidence / "native-assembler-v5-seed.raw").write_bytes(create_volume(seed))
    print("PASS guest assembly consumes an exact 16 KiB source and matches Clang and hosted output, "
          "preserves the 16 KiB IVX2 on rejection, and runs after cold boot", flush=True)
