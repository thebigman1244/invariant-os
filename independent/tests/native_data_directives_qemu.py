"""Check the guest assembler's numeric data and console-style dispatch table."""

from dataclasses import replace
import subprocess
import sys

from build import assemble
from directory_volume import Entry, EntryType
from language.assembler import AssemblyError, assemble_object, assemble_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT


USAGE_TARGETS = (
    ("console_usage_text", 11),
    ("console_run_usage_text", 22),
    ("console_edit_usage_text", 33),
    ("console_remove_usage", 44),
    ("console_list_path_usage", 55),
    ("console_mkdir_usage", 66),
    ("console_touch_usage", 71),
    ("console_grant_usage", 73),
)
WIDTH_VALUES = (
    (0, "byte", 0x80),
    (1, "byte", 0xFF),
    (2, "byte", 7),
    (3, "word", 0x8000),
    (5, "word", 0xFFFF),
    (7, "word", 0x1003),
    (9, "word", 0x5678),
    (11, "word", 0xFFFF),
    (13, "dword", 0x80000000),
    (17, "dword", 0xFFFF_FFFF),
    (21, "dword", 0xFFFF),
)
QWORD_VALUES = ((25, -(1 << 63)), (33, (1 << 63) - 1), (41, (1 << 40) + 73))
ENTRY = ".entry start\n"
HEADER = ".ivx2 1\n" + ENTRY
INVALID_GROUPS = (
    {
        "range.asm": ENTRY + "start: ret\n.byte 256\n",
        "quad-delta.asm": ENTRY + "start: nop\nend: ret\n.quad start - end\n",
        "object.asm": ".object\n" + ENTRY + "start: ret\n.byte 1\n",
    },
    {
        "trailing.asm": ENTRY + "start: ret\n.byte 1,\n",
        "missing.asm": ENTRY + "start: ret\n.word\n",
        "missing-middle.asm": ENTRY + "start: ret\n.short 1,,2\n",
        "undefined.asm": ENTRY + "start: ret\n.long Missing - start\n",
        "lower-range.asm": ENTRY + "start: ret\n.long -2147483649\n",
    },
)


def console_table_source():
    console = (ROOT / "userland/console.inc").read_text(encoding="ascii")
    start = console.index("\n.Lconsole_usage:\n") + 1
    end = console.index("\n.Lconsole_line_too_long:\n", start)
    dispatch = console[start:end]
    body = ["start:"]
    for index, (_, value) in enumerate(USAGE_TARGETS):
        body += [f"    mov r12d,{index}", "    call .Lconsole_usage", f"    cmp eax,{value}",
                 "    jne .Lfail"]
    body += ["    lea rdx,[rip + .LMixed]"]
    for offset, value in ((0, 0x89AB_CDEF), (12, 0x8000_0000), (16, 0xFFFF_FFFF)):
        body += [f"    cmp dword ptr [rdx+{offset}],{value}", "    jne .Lfail"]
    for offset, target in ((4, USAGE_TARGETS[0]), (8, USAGE_TARGETS[-1])):
        body += [f"    movsxd rsi,dword ptr [rdx+{offset}]", "    add rsi,rdx",
                 "    movzx eax,byte ptr [rsi]", f"    cmp eax,{target[1]}", "    jne .Lfail"]
    body += ["    lea rdx,[rip + .LWidths]"]
    for offset, size, value in WIDTH_VALUES:
        body += [f"    cmp {size} ptr [rdx+{offset}],{value}", "    jne .Lfail"]
    for offset, value in QWORD_VALUES:
        body += [f"    mov r10,qword ptr [rdx+{offset}]", f"    mov r11,{value}",
                 "    cmp r10,r11", "    jne .Lfail"]
    body += ["    mov edi,73", "    mov eax,1", "    int 0x80", "    ud2",
             "    .zero 160",  # Keep Clang's conditional branches in rel32 form.
             ".Lfail:", "    mov edi,1", "    mov eax,1", "    int 0x80", "    ud2"]
    label, value = USAGE_TARGETS[0]
    body += [f"{label}: .byte {value}", dispatch, ".LMixed:",
             "    .long 0x89abcdef, console_usage_text - .LMixed, console_grant_usage - .LMixed, -2147483648, 0xffffffff",
             "    .zero 160",  # Keep the console dispatcher's jump in rel32 form.
             ".Lconsole_report:", "    movzx eax,byte ptr [rsi]", "    ret"]
    body += [f"{label}: .byte {value}" for label, value in USAGE_TARGETS[1:]]
    body += [".LWidths:", "    .byte -128, 0xff, 1 + 2 * 3",
             "    .word -32768, 0xffff, (1 << 12) | 3", "    .short 0x5678, -1",
             "    .long -2147483648, 0xffffffff, (1 << 16) - 1",
             "    .quad -0x8000000000000000, 0x7fffffffffffffff, (1 << 40) + 0x49"]
    return HEADER + "\n".join(body) + "\n"


def clang_reference(source, clang, scratch, *, pages=1):
    path = scratch / "data-oracle.s"
    path.write_text(
        '.intel_syntax noprefix\n.text\nivx_image:\n    .ascii "IVX2"\n'
        f"    .long 2, ivx_end - ivx_image, start - ivx_image, {pages}\n"
        + source.removeprefix(f".ivx2 {pages}\n" + ENTRY) + "\nivx_end:\n",
        encoding="ascii",
    )
    return assemble(path, clang, scratch)


def invalid_commands(sources, previous_status, output="data.ivx"):
    commands = []
    for name, source in sources.items():
        try:
            if source.startswith(".object\n"):
                assemble_object(source.removeprefix(".object\n"))
            else:
                assemble_source(source)
        except AssemblyError:
            pass
        else:
            raise RuntimeError(f"hosted assembler accepted malformed data in {name}")
        commands += [assemble_in_guest(name, output, 1),
                     (f"run /notes/{output}".encode("ascii"), exit_status(previous_status))]
    return commands


def check_native_data_directives(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    source = console_table_source()
    reference = clang_reference(source, clang, scratch)
    hosted = assemble_source(source)
    if hosted != reference:
        mismatch = next((index for index, (a, b) in enumerate(zip(hosted, reference)) if a != b),
                        min(len(hosted), len(reference)))
        raise RuntimeError(f"hosted console table differs from Clang at byte {mismatch}")

    binary = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(binary),
                    "--clang", clang], check=True, timeout=timeout)
    tools = (Entry(2, 1, EntryType.DIRECTORY, "notes"),
             Entry(3, 1, EntryType.FILE, "assembler.ivx", binary.read_bytes()))
    output = Entry(9, 2, EntryType.FILE, "data.ivx", OLD_EXECUTABLE)
    run_old = (b"run /notes/data.ivx", exit_status(17))
    run_new = (b"run /notes/data.ivx", exit_status(73))

    rejected = INVALID_GROUPS[0]
    sources = {"data.asm": source, **rejected}
    standalone = tools + tuple(Entry(index, 1, EntryType.FILE, name, body.encode("ascii"))
                               for index, (name, body) in enumerate(sources.items(), 4))
    example_dir = scratch / "console-table"
    standalone_log = run_assembly_fixture(
        configuration, example_dir, image, timeout, standalone + (output,),
        standalone + (replace(output, data=reference),), 2,
        [run_old, *invalid_commands(rejected, 17), assemble_in_guest("data.asm", "data.ivx"),
         run_new, *invalid_commands(rejected, 73)], [run_new],
    )

    rejected = INVALID_GROUPS[1]
    malformed = tools + tuple(Entry(index, 1, EntryType.FILE, name, body.encode("ascii"))
                              for index, (name, body) in enumerate(rejected.items(), 4)) + (output,)
    invalid_log = run_assembly_fixture(configuration, scratch / "invalid-data", image, timeout,
                                       malformed, malformed, 1,
                                       invalid_commands(rejected, 17), [run_old])
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-assembler-data.txt").write_bytes(standalone_log + invalid_log)
        (evidence / "native-assembler-data.asm").write_text(source, encoding="ascii")
        (evidence / "native-assembler-data.ivx").write_bytes(reference)
        (evidence / "native-assembler-data-seed.raw").write_bytes((example_dir / "source.raw").read_bytes())
        (evidence / "native-assembler-data-export.raw").write_bytes((example_dir / "export.raw").read_bytes())
    print("PASS native data directives match Clang and the hosted assembler, dispatch the console table, "
          "and preserve the committed image on malformed input.", flush=True)
