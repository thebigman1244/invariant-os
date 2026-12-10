"""Check exact native assembly and execution of console string data."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import ENTRY, HEADER, clang_reference, invalid_commands
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT

from language.assembler import assemble_source


OUTPUT = "strings.ivx"
CONSOLE_MESSAGES = {
    "console_usage_text": b"Usage: cat <name>\r\n\0",
    "console_newline": b"\r\n\0",
    "console_erase": b"\b \b\0",
}
STRING_MESSAGES = {
    "punctuation": b'#;:,  Az~\\"\b\f\n\r\t!',
    "terminated": b"left\0\0right\0\0",
}
INVALID_GROUPS = (
    {
        "bad-escape.asm": ENTRY + 'start: ret\n.ascii "\\x41"\n',
        "bell-escape.asm": ENTRY + 'start: ret\n.ascii "\\a"\n',
        "truncated.asm": ENTRY + 'start: ret\n.asciz "missing quote',
        "object.asm": ".object\n" + ENTRY + 'start: ret\n.asciz "object"\n',
    },
    {
        "trailing.asm": ENTRY + 'start: ret\n.ascii "one",\n',
        "missing.asm": ENTRY + 'start: ret\n.asciz\n',
        "missing-comma.asm": ENTRY + 'start: ret\n.ascii "one" "two"\n',
        "raw-tab.asm": ENTRY + 'start: ret\n.ascii "a\tb"\n',
        "overflow.asm": HEADER + 'start: ret\n.zero 16360\n.asciz "overflow"\n',
    },
)


def console_string_source():
    console = (ROOT / "userland/console.inc").read_text(encoding="ascii")
    lines = console.splitlines()
    declarations = [next(line for line in lines if line.startswith(f"{name}: .asciz "))
                    for name in CONSOLE_MESSAGES]
    body = ["start:"]
    for label, message in (CONSOLE_MESSAGES | STRING_MESSAGES).items():
        body.append(f"    lea rdx,[rip + {label}]")
        words = len(message) // 4 * 4
        for offset in range(0, words, 4):
            value = int.from_bytes(message[offset:offset + 4], "little")
            body += [f"    cmp dword ptr [rdx+{offset}],{value}", "    jne .Lfail"]
        for offset, value in enumerate(message[words:], words):
            body += [f"    cmp byte ptr [rdx+{offset}],{value}", "    jne .Lfail"]
    body += ["    mov edi,73", "    mov eax,1", "    int 0x80", "    ud2",
             "    .zero 160",  # Keep Clang's conditional branches in rel32 form.
             ".Lfail:", "    mov edi,1", "    mov eax,1", "    int 0x80", "    ud2"]
    body += declarations
    body += [
        "punctuation:",
        r'    .ascii "#;:,  Az~", "", "\\\"", "\b\f\n\r\t" # outside comment',
        '    .ascii "!"',
        "terminated:",
        '    .asciz "left", "", "right", ""',
    ]
    return HEADER + "\n".join(body) + "\n"


def check_native_strings(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    source = console_string_source()
    reference = clang_reference(source, clang, scratch)
    hosted = assemble_source(source)
    if hosted != reference:
        mismatch = next((index for index, (a, b) in enumerate(zip(hosted, reference)) if a != b),
                        min(len(hosted), len(reference)))
        raise RuntimeError(f"hosted console strings differ from Clang at byte {mismatch}")

    binary = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(binary),
                    "--clang", clang], check=True, timeout=timeout)
    tools = (Entry(2, 1, EntryType.DIRECTORY, "notes"),
             Entry(3, 1, EntryType.FILE, "assembler.ivx", binary.read_bytes()))
    output = Entry(9, 2, EntryType.FILE, OUTPUT, OLD_EXECUTABLE)
    run_old = (f"run /notes/{OUTPUT}".encode("ascii"), exit_status(17))
    run_new = (run_old[0], exit_status(73))

    rejected = INVALID_GROUPS[0]
    sources = {"strings.asm": source, **rejected}
    standalone = tools + tuple(Entry(index, 1, EntryType.FILE, name, body.encode("ascii"))
                               for index, (name, body) in enumerate(sources.items(), 4))
    example_dir = scratch / "console-strings"
    standalone_log = run_assembly_fixture(
        configuration, example_dir, image, timeout, standalone + (output,),
        standalone + (replace(output, data=reference),), 2,
        [run_old, *invalid_commands(rejected, 17, OUTPUT), assemble_in_guest("strings.asm", OUTPUT),
         run_new, *invalid_commands(rejected, 73, OUTPUT)], [run_new],
    )

    rejected = INVALID_GROUPS[1]
    malformed = tools + tuple(Entry(index, 1, EntryType.FILE, name, body.encode("ascii"))
                              for index, (name, body) in enumerate(rejected.items(), 4)) + (output,)
    invalid_log = run_assembly_fixture(configuration, scratch / "invalid-strings", image, timeout,
                                       malformed, malformed, 1,
                                       invalid_commands(rejected, 17, OUTPUT), [run_old])
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-assembler-strings.txt").write_bytes(standalone_log + invalid_log)
        (evidence / "native-assembler-strings.asm").write_text(source, encoding="ascii")
        (evidence / "native-assembler-strings.ivx").write_bytes(reference)
        (evidence / "native-assembler-strings-seed.raw").write_bytes((example_dir / "source.raw").read_bytes())
        (evidence / "native-assembler-strings-export.raw").write_bytes((example_dir / "export.raw").read_bytes())
    print("PASS native string directives match Clang and the hosted assembler, execute console string reads, "
          "and preserve the committed image on malformed input.", flush=True)
