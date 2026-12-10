"""Assemble an exact 8192-byte IVX2 in the guest and run its export."""

from dataclasses import replace
import struct
import subprocess
import sys

from directory_volume import Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from language.assembler import assemble_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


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
    sources = {
        "wide.asm": full,
        "overflow.asm": full_assembly(overflow=True),
        "zero.asm": ".ivx2 0\n" + template,
        "six.asm": ".ivx2 6\n" + template,
        "late.asm": ".entry start\n.ivx2 5\nstart: nop\n",
    }
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", assembler.read_bytes()),
        *(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
          for number, (name, source) in enumerate(sources.items(), 4)),
    )
    output = Entry(9, 2, EntryType.FILE, "wide.ivx", OLD_EXECUTABLE)
    initial = create_volume(Snapshot(inputs + (output,), 10, expanded=True), expanded=True)
    source_path = scratch / "ivx2-source.raw"
    source_path.write_bytes(initial)
    exported = scratch / "ivx2-export.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables),
                "--image", str(image), "--volume", str(source_path), "--export-volume", str(exported)]

    def assemble_in_guest(name, status):
        return f"run assembler.ivx {name} /notes/wide.ivx".encode("ascii"), exit_status(status)

    run = b"run /notes/wide.ivx"
    warm = installed_session(launcher, [
        (b"grant /notes", b"Write scope: /notes"),
        (run, exit_status(17)),
        *(assemble_in_guest(name, 1) for name in ("zero.asm", "six.asm", "late.asm")),
        (run, exit_status(17)),
        assemble_in_guest("wide.asm", 0),
        (run, exit_status(73)),
        assemble_in_guest("overflow.asm", 1),
        (run, exit_status(73)),
    ], timeout)
    saved = exported.read_bytes()
    active, actual = recover_volume(saved)
    expected = Snapshot(inputs + (replace(output, data=hosted),), 10, expanded=True)
    if active.generation != 2 or actual != expected or source_path.read_bytes() != initial:
        raise RuntimeError("guest wide assembly did not preserve its source and publish exact hosted bytes")

    cold_scratch = scratch / "cold"
    cold_scratch.mkdir()
    args = command(configuration, image, cold_scratch, data_fixture=saved,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold = installed_session(args, [(run, exit_status(73))], timeout, status=EXPORT_EXIT_STATUS)
    if (cold_scratch / "data.raw").read_bytes() != saved:
        raise RuntimeError("IVX2 assembly cold boot changed the exported volume")
    if evidence:
        (evidence / "native-assembler-ivx2.txt").write_bytes(warm + cold)
    print("PASS guest assembly matches hosted IVX2 at 8192 bytes, rejects invalid profiles, "
          "and runs from page two after cold boot", flush=True)
