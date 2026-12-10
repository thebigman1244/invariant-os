"""Compile Invariant source inside the guest and verify the persisted IVX1."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from language.compiler import compile_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


SIGNED_SOURCE = b"""task status {
    -9223372036854775808 let low
    9223372036854775807 let high
    get low get high lt let ordered
    get ordered if {
        get high get low gt if { 36 2 mul 1 add } else { 1 }
    } else { 2 }
    to_status let outcome
    get outcome exit
}
"""

LOOP_SOURCE = b"""task status{
    0 var outer
    0 var inner
    50 var total
    1 let one
    50 to_status var result
    while { get outer 3 lt }do{
        0 set inner
        while { get inner 2 lt } do {
            get outer 1 eq if {
                get total 10 add set total
            } else {
                get total get inner get outer add add set total
            }
            get inner get one add set inner
        }
        get outer get one add set outer
    }
    get total 76 eq if {
        get total -7 sub to_status set result
    } else {
        1 to_status set result
    }
    get result exit
}
"""

OVERFLOW_SOURCE = b"task status { 9223372036854775807 1 add to_status exit }\n"
BAD_JOIN_SOURCE = b"task status { 0 0 eq if { 73 } else { 73 to_status } to_status exit }\n"


def page_sized_loop(*, overflow=False):
    # The loop with the extra local is 588 bytes. A literal and store add 17
    # bytes, and a load and store add 12, bringing the image to 4096 bytes.
    padding = b"0 set z " * (201 if overflow else 200) + b"get z set z " * 9
    source = LOOP_SOURCE.replace(b"task status{\n", b"task status{\n    0 var z\n    " + padding + b"\n", 1)
    line = b"# Padding to exercise the native compiler source size boundary.\n"
    remaining = 4096 - len(source)
    return source + (line * ((remaining + len(line) - 1) // len(line)))[:remaining]


def check_native_compiler(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    tool = scratch / "compiler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_compiler.py"), str(tool),
                    "--clang", clang], check=True, timeout=timeout)

    loop = page_sized_loop()
    if len(loop) != 4096 or len(compile_source(loop.decode("ascii"))) != 4096:
        raise RuntimeError("native compilation fixture must fill both source and IVX1 limits")
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "compiler.ivx", tool.read_bytes()),
        Entry(4, 1, EntryType.FILE, "overflow.iv", OVERFLOW_SOURCE),
        Entry(5, 1, EntryType.FILE, "signed.iv", SIGNED_SOURCE),
        Entry(6, 1, EntryType.FILE, "loop.iv", loop),
        Entry(7, 1, EntryType.FILE, "bad-join.iv", BAD_JOIN_SOURCE),
        Entry(8, 1, EntryType.FILE, "oversized.iv", page_sized_loop(overflow=True)),
    )
    output = Entry(9, 2, EntryType.FILE, "output.ivx", OLD_EXECUTABLE)
    initial = create_volume(Snapshot(inputs + (output,), 10, expanded=True), expanded=True)
    source = scratch / "compiler-source.raw"
    source.write_bytes(initial)
    exported = scratch / "compiler-export.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables),
                "--image", str(image), "--volume", str(source), "--export-volume", str(exported)]

    def compile_in_guest(name, status):
        return f"run compiler.ivx {name} /notes/output.ivx".encode("ascii"), exit_status(status)

    run = b"run /notes/output.ivx"
    warm_log = installed_session(launcher, [
        (b"grant /notes", b"Write scope: /notes"),
        (run, exit_status(17)),
        (b"run compiler.ivx", exit_status(2)),
        (b"run compiler.ivx signed.iv", exit_status(2)),
        compile_in_guest("bad-join.iv", 1),
        (run, exit_status(17)),
        compile_in_guest("overflow.iv", 0),
        (run, exit_status(255)),
        compile_in_guest("signed.iv", 0),
        (run, exit_status(73)),
        compile_in_guest("loop.iv", 0),
        (run, exit_status(83)),
        compile_in_guest("oversized.iv", 1),
        (run, exit_status(83)),
    ], timeout)

    saved = exported.read_bytes()
    if source.read_bytes() != initial:
        raise RuntimeError("native compiler export changed its input volume")

    def require_generation(volume, generation, source_bytes):
        slot, snapshot = recover_volume(volume)
        hosted = compile_source(source_bytes.decode("ascii"))
        expected = Snapshot(inputs + (replace(output, data=hosted),), 10, expanded=True)
        if slot.generation != generation or snapshot != expected:
            raise RuntimeError(f"native compilation generation {generation} disagreed with hosted IVX1 bytes")
        return slot

    active = require_generation(saved, 4, loop)
    older = bytearray(saved)
    footer = active.offset + EXPANDED_SLOT_SIZE
    older[footer:footer + 8] = bytes(8)
    require_generation(older, 3, SIGNED_SOURCE)

    cold = scratch / "cold"
    cold.mkdir()
    args = command(configuration, image, cold, data_fixture=saved,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold_log = installed_session(args, [(run, exit_status(83))], timeout, status=EXPORT_EXIT_STATUS)
    if (cold / "data.raw").read_bytes() != saved:
        raise RuntimeError("native compiler cold boot changed the exported volume")
    if evidence:
        (evidence / "native-compiler.txt").write_bytes(warm_log + cold_log)
    print("PASS guest compilation matches hosted IVX1 through the 4096-byte limit, preserves output on "
          "rejection, and runs after cold boot", flush=True)
