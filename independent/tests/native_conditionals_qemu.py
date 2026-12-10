"""Assemble live filesystem guards and nested conditionals inside Invariant OS."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import HEADER, clang_reference, invalid_commands
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT

from language.assembler import AssemblyError, assemble_source
from language.include_pack import encode_include_pack


OUTPUT = "conditional.ivx"
RUN = f"run /notes/{OUTPUT}".encode("ascii")
OLD = RUN, exit_status(17)
READY = RUN, exit_status(73)


def nested_conditions(depth, body):
    return ".if 1\n" * depth + body + ".endif\n" * depth


INVALID_GROUPS = (
    {
        "unterminated.asm": HEADER + "start: ret\n.if 1\nnop\n",
        "depth.asm": HEADER + "start: ret\n" + nested_conditions(17, "nop\n"),
        "comparison.asm": HEADER + "start: ret\n.if 1 < 2 < 3\nnop\n.endif\n",
    },
    {
        "duplicate-else.asm": HEADER + "start: ret\n.if 0\n.else\nnop\n.else\n.endif\n",
        "late-elseif.asm": HEADER + "start: ret\n.if 0\n.else\nnop\n.elseif 1\n.endif\n",
        "stray-endif.asm": HEADER + "start: ret\n.endif\n",
        "ifdef-operand.asm": HEADER + "start: ret\n.ifdef First Second\nnop\n.endif\n",
        "missing-include.asm": HEADER + 'start: ret\n.if 1\n.include "missing.inc"\n.endif\n',
    },
)


def conditional_source(*, smaller_workspace=False):
    definitions = (
        ("boot/abi.inc", "PAGE_SIZE"),
        ("boot/abi.inc", "WORKSPACE_BYTES"),
        ("fs/generations.inc", "VOLUME_TYPED_V5_FILE_BYTES"),
        ("fs/volume.inc", "VOLUME_NAME_BYTES"),
        ("kernel/keyboard.inc", "KBD_WORKSPACE"),
    )
    prefix = []
    for path, name in definitions:
        lines = (ROOT / path).read_text(encoding="ascii").splitlines()
        definition = next(line for line in lines if line.startswith(f".equ {name},"))
        if smaller_workspace and name == "WORKSPACE_BYTES":
            definition += " - 1"
        prefix.append(definition)
    handles = (ROOT / "fs/handles.inc").read_text(encoding="ascii")
    guards = handles[:handles.index("\n# PID 1")]
    return HEADER + "\n".join(prefix) + "\n" + guards + """
.equ Lower, -7
.equ Upper, 2
.ifndef Unavailable
    .equ Initial, 70
.else
    .error "undefined name was treated as defined"
.endif
.ifdef Initial
    .equ InitialPresent, 1
.else
    .error "earlier constant was not found"
.endif
.ifdef initial
    .error "constant lookup ignored case"
.endif
.ifdef Unavailable
    .equ SkippedDefinition, 1 / 0
    .if UnknownConstant + 1
        .error "nested inactive error"
    .endif
.elseif (Lower + 1) >= Upper
    .error "unexpected signed comparison"
.elseif Lower < Upper
    .equ Step, InitialPresent
.elseif 1 / 0
    .error "evaluated an unused elseif"
.else
    .error "fell through a winning elseif"
.endif
.ifdef SkippedDefinition
    .error "inactive definition leaked"
.endif
.if 0
start:
    unknown_instruction 123
.endif
start:
.if (PAGE_SIZE >> 12)
    .if Lower + 7
        .error "zero conditional was selected"
    .else
        mov edi,Initial
    .endif
.else
    .error "nonzero conditional was not selected"
.endif
.if Upper == Lower
    .error "unexpected equality"
.elseif Lower <= Upper
    add edi,Step
.endif
.if Lower != Upper
    add edi,Step
.else
    .error "unexpected equality in else"
.endif
""" + nested_conditions(15, """.if Upper > Lower
    add edi,Step
.else
    .error "unexpected signed ordering"
.endif
""") + """    mov eax,1
    int 0x80
    ud2
"""


def check_packed_conditions(configuration, scratch, image, clang, timeout, tools, output):
    main = HEADER + """.equ MainChoice, 2
.include "conditional/arm.inc"
.ifndef Selected
    .error "the included condition did not define its result"
.endif
start:
    mov edi,Selected
    mov eax,1
    int 0x80
    ud2
"""
    arm = """.if MainChoice == 1
    .equ Selected, 1
.elseif MainChoice == 2
    .equ Selected, 73
.else
    .error "the main source constant is not visible"
.endif"""
    oracle = scratch / "pack-oracle"
    included = oracle / "conditional/arm.inc"
    included.parent.mkdir(parents=True)
    included.write_text(arm, encoding="ascii")
    pack = encode_include_pack({"/conditional/arm.inc": arm.encode("ascii")})
    reference = clang_reference(main, clang, oracle)
    if assemble_source(main, include_pack=pack) != reference:
        raise RuntimeError("condition inside an include pack differs from Clang")

    nul_directive = {"nul-directive.asm": HEADER + "start: ret\n.if\0 1\nnop\n.endif\n"}
    inputs = tools + (Entry(4, 1, EntryType.FILE, "packed.asm", main.encode("ascii")),
                      Entry(5, 1, EntryType.FILE, "parts.pack", pack),
                      Entry(6, 1, EntryType.FILE, "nul-directive.asm",
                            nul_directive["nul-directive.asm"].encode("ascii")))
    assemble_pack, success = assemble_in_guest("packed.asm", OUTPUT)
    return run_assembly_fixture(
        configuration, scratch / "packed-condition", image, timeout, inputs + (output,),
        inputs + (replace(output, data=reference),), 2,
        [OLD, (assemble_pack + b" parts.pack", success), READY,
         *invalid_commands(nul_directive, 73, OUTPUT)], [READY], version=5,
    )


def check_native_conditionals(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    source = conditional_source()
    reference = clang_reference(source, clang, scratch)
    if reference != assemble_source(source):
        raise RuntimeError("hosted conditional assembly differs from Clang")

    rejected_guard = conditional_source(smaller_workspace=True)
    try:
        assemble_source(rejected_guard)
    except AssemblyError as error:
        if "VFS I/O buffer exceeds kernel workspace" not in str(error):
            raise
    else:
        raise RuntimeError("hosted assembler skipped the active VFS guard")
    rejected = {"active-guard.asm": rejected_guard, **INVALID_GROUPS[0]}

    binary = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(binary),
                    "--clang", clang, "--with-include"], check=True, timeout=timeout)
    tools = (Entry(2, 1, EntryType.DIRECTORY, "notes"),
             Entry(3, 1, EntryType.FILE, "assembler.ivx", binary.read_bytes()))
    output = Entry(9, 2, EntryType.FILE, OUTPUT, OLD_EXECUTABLE)
    valid_sources = {"conditionals.asm": source, **rejected}
    entries = tools + tuple(Entry(number, 1, EntryType.FILE, name, contents.encode("ascii"))
                            for number, (name, contents) in enumerate(valid_sources.items(), 4))
    example = scratch / "conditionals"
    selected_log = run_assembly_fixture(
        configuration, example, image, timeout, entries + (output,),
        entries + (replace(output, data=reference),), 2,
        [OLD, *invalid_commands(rejected, 17, OUTPUT),
         assemble_in_guest("conditionals.asm", OUTPUT), READY,
         *invalid_commands(rejected, 73, OUTPUT)], [READY], version=5,
    )

    malformed = INVALID_GROUPS[1]
    bad_entries = tools + tuple(Entry(number, 1, EntryType.FILE, name, body.encode("ascii"))
                                for number, (name, body) in enumerate(malformed.items(), 4)) + (output,)
    invalid_log = run_assembly_fixture(
        configuration, scratch / "invalid-conditionals", image, timeout, bad_entries, bad_entries, 1,
        [OLD, *invalid_commands(malformed, 17, OUTPUT)], [OLD], version=5,
    )
    packed_log = check_packed_conditions(configuration, scratch, image, clang, timeout, tools, output)
    if evidence:
        (evidence / "native-assembler-conditionals.txt").write_bytes(selected_log + invalid_log + packed_log)
        (evidence / "native-assembler-conditionals.asm").write_text(source, encoding="ascii")
        (evidence / "native-assembler-conditionals.ivx").write_bytes(reference)
        (evidence / "native-assembler-conditionals-seed.raw").write_bytes((example / "source.raw").read_bytes())
        (evidence / "native-assembler-conditionals-export.raw").write_bytes((example / "export.raw").read_bytes())
    print("PASS native assembler conditionals match Clang, select live filesystem guards, preserve "
          "output on rejection, and run after cold boot", flush=True)
