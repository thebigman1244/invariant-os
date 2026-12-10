"""Assemble an exact 8192-byte IVX2 in the guest and run its export."""

from dataclasses import replace
import struct
import subprocess
import sys

from directory_volume import Entry, EntryType
from language.assembler import assemble_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_memory_qemu import run_assembly_fixture
from run_qemu import ROOT


PAGE_BYTES = 4096
WIDE_BYTES = 2 * PAGE_BYTES


def full_assembly(*, overflow=False):
    # A 20-byte header, a six-byte helper, and 407 ten-byte moves put the
    # entry at 4096. The second half uses a 23-byte exit path, 407 more
    # moves, and three NOPs to reach 8192 bytes.
    padding = "mov r8,1\n" * 407
    source = ".ivx2 5\n.entry start\nfirst: mov edi,71\nret\n" + padding + """start: call first
mov r8d,2
add edi,r8d
mov eax,1
int 0x80
ud2
""" + padding + "nop\n" * (4 if overflow else 3)
    comment = "# Padding to the native assembler source boundary.\n"
    gap = WIDE_BYTES - len(source)
    return source + (comment * ((gap + len(comment) - 1) // len(comment)))[:gap]


def check_native_assembler_v2(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    assembler = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(assembler),
                    "--clang", clang], check=True, timeout=timeout)

    full = full_assembly()
    hosted = assemble_source(full)
    header = struct.unpack_from("<4sIIII", hosted)
    if len(full) != WIDE_BYTES or len(hosted) != WIDE_BYTES or header != (b"IVX2", 2, WIDE_BYTES, PAGE_BYTES, 5):
        raise RuntimeError("wide assembly fixture must reach the limits with entry in page two")
    template = ".entry start\nstart: nop\n"
    malformed_profiles = {
        "zero.asm": ".ivx2 0\n" + template,
        "eight.asm": ".ivx2 8\n" + template,
        "late.asm": ".entry start\n.ivx2 5\nstart: nop\n",
    }
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    tool = Entry(3, 1, EntryType.FILE, "assembler.ivx", assembler.read_bytes())
    output = Entry(9, 2, EntryType.FILE, "wide.ivx", OLD_EXECUTABLE)

    def assemble_in_guest(name, status):
        return f"run assembler.ivx {name} /notes/wide.ivx".encode("ascii"), exit_status(status)

    run = b"run /notes/wide.ivx"
    malformed = (
        notes, tool,
        *(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
          for number, (name, source) in enumerate(malformed_profiles.items(), 4)),
        output,
    )
    prior = (run, exit_status(17))
    invalid_log = run_assembly_fixture(
        configuration, scratch / "invalid-profiles", image, timeout, malformed, malformed, 1,
        [prior, *(assemble_in_guest(name, 1) for name in malformed_profiles), prior], [],
    )

    # With a full-size assembler, two sources and the output can occupy
    # the entire V4 volume. Keep the malformed profile files separate.
    wide = (
        notes, tool,
        Entry(4, 1, EntryType.FILE, "wide.asm", full.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "overflow.asm", full_assembly(overflow=True).encode("ascii")),
    )
    ready = (run, exit_status(73))
    wide_log = run_assembly_fixture(
        configuration, scratch / "full-size", image, timeout, wide + (output,),
        wide + (replace(output, data=hosted),), 2,
        [assemble_in_guest("wide.asm", 0), ready, assemble_in_guest("overflow.asm", 2), ready],
        [ready],
    )
    if evidence:
        (evidence / "native-assembler-ivx2.txt").write_bytes(invalid_log + wide_log)
    print("PASS guest assembly matches hosted IVX2 at 8192 bytes, rejects invalid profiles, "
          "and runs from page two after cold boot", flush=True)
