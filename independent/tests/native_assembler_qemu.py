"""Assemble IVX1 in the guest, run it, and verify the disk after export."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from language.assembler import assemble_source
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


FEATURE_SOURCE = b""".entry Start
failure: mov edi, 2
    jmp finish
Start:
\tMOV R10, 0x100000050 ; wide immediate
    mov r11, 0x100000000
    sub r10, r11
    mov r12, -2
    add r10, r12
    call adjust
    mov rdx, r10
    xor rdx, r10
    test rdx, rdx
    jne failure
    mov rax, -1
    xor rbx, rbx
    cmp rax, rbx
    jge failure
    cmp rbx, rax
    ja failure
    mov rcx, 2
    mov r14, 1
again:
    sub rcx, r14
    test rcx, rcx
    jne again
    mov edi, r10d
finish:
    mov eax, 1
    int 0x80
    ud2
adjust:
    push r13
    mov r13, 1
    sub r10, r13
    pop r13
    nop
    ret
""".replace(b"\n", b"\r\n")

DUPLICATE_SOURCE = b""".entry start
start: nop
start: ret
"""

UNDEFINED_SOURCE = b""".entry start
start: jmp missing
"""

OLD_EXECUTABLE = assemble_source(""".entry start
start: mov edi, 17
    mov eax, 1
    int 0x80
    ud2
""")


def padded_source(size):
    line = b"; Padding to exercise the native source size boundary.\n"
    padding = size - len(FEATURE_SOURCE)
    return FEATURE_SOURCE + (line * ((padding + len(line) - 1) // len(line)))[:padding]


def exit_status(status):
    return f"Exit status 0x{status:04x}".encode("ascii")


def check_native_assembler(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    tool = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(tool),
                    "--clang", clang], check=True, timeout=timeout)

    sample = (ROOT / "language/examples/status.asm").read_bytes()
    full = padded_source(2048)
    output = Entry(9, 2, EntryType.FILE, "program.ivx", OLD_EXECUTABLE)
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", tool.read_bytes()),
        Entry(4, 1, EntryType.FILE, "status.asm", sample),
        Entry(5, 1, EntryType.FILE, "full.asm", full),
        Entry(6, 1, EntryType.FILE, "duplicate.asm", DUPLICATE_SOURCE),
        Entry(7, 1, EntryType.FILE, "undefined.asm", UNDEFINED_SOURCE),
        Entry(8, 1, EntryType.FILE, "oversized.asm", padded_source(2049)),
    )
    initial = create_volume(Snapshot(inputs + (output,), 10, expanded=True), expanded=True)
    source = scratch / "assembly-source.raw"
    source.write_bytes(initial)
    exported = scratch / "assembly-export.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables),
                "--image", str(image), "--volume", str(source), "--export-volume", str(exported)]

    def assemble(name, status):
        return f"run assembler.ivx {name} /notes/program.ivx".encode("ascii"), exit_status(status)

    run = b"run /notes/program.ivx"
    warm_log = installed_session(launcher, [
        (b"grant /notes", b"Write scope: /notes"),
        (run, exit_status(17)),
        (b"run assembler.ivx", exit_status(2)),
        (b"run assembler.ivx status.asm", exit_status(2)),
        assemble("duplicate.asm", 1),
        (run, exit_status(17)),
        assemble("full.asm", 0),
        (run, exit_status(77)),
        assemble("undefined.asm", 1),
        (run, exit_status(77)),
        assemble("oversized.asm", 1),
        (run, exit_status(77)),
        assemble("status.asm", 0),
        (run, exit_status(73)),
    ], timeout)

    saved = exported.read_bytes()
    if source.read_bytes() != initial:
        raise RuntimeError("native assembler export changed its input volume")

    def require_generation(volume, generation, source_bytes):
        slot, snapshot = recover_volume(volume)
        hosted = assemble_source(source_bytes.decode("ascii"))
        expected = Snapshot(inputs + (replace(output, data=hosted),), 10, expanded=True)
        if slot.generation != generation or snapshot != expected:
            raise RuntimeError(f"native assembly generation {generation} disagreed with the hosted assembler")
        return slot

    active = require_generation(saved, 3, sample)
    older = bytearray(saved)
    footer = active.offset + EXPANDED_SLOT_SIZE
    older[footer:footer + 8] = bytes(8)
    require_generation(older, 2, full)

    cold = scratch / "cold"
    cold.mkdir()
    args = command(configuration, image, cold, data_fixture=saved,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold_log = installed_session(args, [(run, exit_status(73))], timeout, status=EXPORT_EXIT_STATUS)
    if (cold / "data.raw").read_bytes() != saved:
        raise RuntimeError("native assembler cold boot changed the exported volume")
    if evidence:
        (evidence / "native-assembler.txt").write_bytes(warm_log + cold_log)
    print("PASS native assembly matches hosted IVX1 bytes, preserves output on errors, and runs after cold boot",
          flush=True)
