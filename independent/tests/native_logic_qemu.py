"""Verify guest assembler logic using the kernel's boot profile guards."""

from dataclasses import replace
import struct
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import HEADER, clang_reference, invalid_commands
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT

from language.assembler import AssemblyError, assemble_source


OUTPUT = "logic.ivx"
RUN = f"run /notes/{OUTPUT}".encode("ascii")
PROFILE_CASES = {
    "headless.asm": ((0, 0, 0), 70, (0, 0)),
    "console.asm": ((0, 1, 0), 74, (0, 0)),
    "surface-test.asm": ((0, 0, 25), 72, (0, 1)),
    "desktop.asm": ((1, 0, 0), 73, (1, 1)),
}
VALUES = (-1, 1, 0, 1, 0, 1, 1, 1, 1, 1)
KERNEL_GUARD = "the desktop is a separate boot mode"
SURFACE_GUARD = "the surface scene and the native console are separate boot profiles"


def logic_source(desktop, console, test):
    entry = (ROOT / "kernel/entry.s").read_text(encoding="ascii")
    start = entry.index(".if INVARIANT_DESKTOP && ")
    end = entry.index("\nimage_start:", start)
    guards = entry[start:end]
    return HEADER + f""".equ INVARIANT_DESKTOP, {desktop}
.equ INVARIANT_CONSOLE, {console}
.equ INVARIANT_TEST, {test}
{guards}
.equ Low, -5
.equ CompareTrue, Low < -2
.equ LogicTrue, (Low < -2) && 10
.equ LogicFalse, 0 || 0
.equ UnaryTrue, !0
.equ CompareFalse, 2 >= 3
.equ GroupEight, ((((((((1))))))))
.equ UnaryEight, !!!!!!!!1
.equ LogicPriority, 1 || 0 && 0
.equ ArithmeticPriority, 0 + 2 * 3 == 6 && 4 != 0
.equ BitwisePriority, 2 & 1 == 0 && 1
start:
.if Low < -2
    .if 1 << 32
        mov edi,70
    .else
        .error "high word of logical truth was lost"
    .endif
.elseif 1 || Missing
    .error "signed conditional did not select its first arm"
.endif
    lea rdx,[rip + .Lprofile]
    mov eax,dword ptr [rdx]
    add edi,eax
    mov eax,dword ptr [rdx+4]
    add edi,eax
    add edi,eax
.if 0
    .error "inactive arm must be skipped"
.elseif INVARIANT_CONSOLE && !(INVARIANT_TEST || INVARIANT_DESKTOP)
    add edi,4
.endif
    mov eax,1
    int 0x80
    ud2
.Lprofile:
.long INVARIANT_SURFACE_INPUT, INVARIANT_SURFACES
.long CompareTrue, LogicTrue, LogicFalse, UnaryTrue, CompareFalse
.long GroupEight, UnaryEight, LogicPriority, ArithmeticPriority, BitwisePriority
"""


def require_guard(source, message):
    try:
        assemble_source(source)
    except AssemblyError as error:
        if message not in str(error):
            raise
    else:
        raise RuntimeError(f"hosted assembler skipped the active kernel guard {message!r}")


def check_native_logic(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    inputs = {}
    outputs = {}
    for name, (profile, _, surface) in PROFILE_CASES.items():
        source = logic_source(*profile)
        oracle = scratch / name.removesuffix(".asm")
        oracle.mkdir()
        clang_image = clang_reference(source, clang, oracle)
        expected_data = struct.pack("<12i", *surface, *VALUES)
        if assemble_source(source) != clang_image or not clang_image.endswith(expected_data):
            raise RuntimeError(f"{name} logical expression data or instructions differ from Clang")
        inputs[name] = source
        outputs[name] = clang_image

    mixed = logic_source(1, 1, 0)
    conflict = logic_source(0, 1, 31)
    require_guard(mixed, KERNEL_GUARD)
    require_guard(conflict, SURFACE_GUARD)

    binary = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(binary),
                    "--clang", clang, "--with-include"], check=True, timeout=timeout)
    tools = (Entry(2, 1, EntryType.DIRECTORY, "notes"),
             Entry(3, 1, EntryType.FILE, "assembler.ivx", binary.read_bytes()))
    output = Entry(9, 2, EntryType.FILE, OUTPUT, OLD_EXECUTABLE)
    entries = tools + tuple(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
                            for number, (name, source) in enumerate(inputs.items(), 4)) + (
        Entry(8, 1, EntryType.FILE, "mixed.asm", mixed.encode("ascii")),
    )
    desktop = RUN, exit_status(73)
    cases = [action for name, (_, status, _) in PROFILE_CASES.items()
             for action in (assemble_in_guest(name, OUTPUT), (RUN, exit_status(status)))]
    example = scratch / "profiles"
    desktop_image = outputs["desktop.asm"]
    profiles = run_assembly_fixture(
        configuration, example, image, timeout, entries + (output,),
        entries + (replace(output, data=desktop_image),), 5,
        [(RUN, exit_status(17)), *invalid_commands({"mixed.asm": mixed}, 17, OUTPUT),
         *cases, *invalid_commands({"mixed.asm": mixed}, 73, OUTPUT)], [desktop], version=5,
    )

    malformed = {
        "surface-conflict.asm": conflict,
        "eager-or.asm": HEADER + "start: ret\n.if 1 || (1 / 0)\nnop\n.endif\n",
        "eager-and.asm": HEADER + "start: ret\n.equ Value, 0 && Missing\n",
        "groups.asm": HEADER + "start: ret\n.equ Value, (((((((((1)))))))))\n",
        "unary.asm": HEADER + "start: ret\n.equ Value, !!!!!!!!!1\n",
    }
    invalid = tools + tuple(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
                            for number, (name, source) in enumerate(malformed.items(), 4)) + (output,)
    rejected = run_assembly_fixture(
        configuration, scratch / "rejected", image, timeout, invalid, invalid, 1,
        [(RUN, exit_status(17)), *invalid_commands(malformed, 17, OUTPUT)], [(RUN, exit_status(17))], version=5,
    )
    if evidence:
        (evidence / "native-assembler-logic.txt").write_bytes(profiles + rejected)
        (evidence / "native-assembler-logic.asm").write_text(inputs["desktop.asm"], encoding="ascii")
        (evidence / "native-assembler-logic.ivx").write_bytes(desktop_image)
        (evidence / "native-assembler-logic-seed.raw").write_bytes((example / "source.raw").read_bytes())
        (evidence / "native-assembler-logic-export.raw").write_bytes((example / "export.raw").read_bytes())
    print("PASS native assembler logical expressions match Clang across kernel boot profiles, preserve "
          "output on guard failures, and run after cold boot", flush=True)
