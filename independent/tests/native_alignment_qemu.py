"""Check guest alignment using original UEFI data and catalog declarations."""

from dataclasses import replace
from pathlib import Path
import re
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import HEADER, clang_reference, invalid_commands
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT

from language.assembler import assemble_source


OUTPUT = "aligned.ivx"
RUN = f"run /notes/{OUTPUT}".encode("ascii")
OLD = RUN, exit_status(17)
READY = RUN, exit_status(73)
GUID = bytes.fromhex("a1 31 1b 5b 62 95 d2 11 8e 3f 00 a0 c9 69 72 3b")
NOP_15 = bytes.fromhex("66 2e 0f 1f 84 00 00 00 00 00 0f 1f 44 00 00")


def original_tables():
    uefi = (ROOT / "boot/uefi.s").read_text(encoding="ascii")
    first = uefi.index(".p2align 2\nloaded_image_guid:")
    last = uefi.index("\nloader_message:", first)
    # Express the UEFI path's UTF-16 character literals as the same integers.
    uefi_tables = re.sub(r"'(.)'", lambda match: str(ord(match[1])), uefi[first:last])
    launch = (ROOT / "kernel/launch.inc").read_text(encoding="ascii")
    first = launch.index(".p2align 4, 0\nlaunch_catalog:")
    last = launch.index("\n.Llaunch_slot_IMAGE_PROCESS_PROBE:", first)
    return uefi_tables, launch[first:last]


def alignment_source():
    uefi, launch = original_tables()
    checks = ["""start:
    lea r8,[rip + start]
    lea rax,[rip + loaded_image_guid]
    mov rdx,rax
    sub rdx,r8
    add edx,20
    test edx,3
    jnz .Lfail
    cmp dword ptr [rax],0x5b1b31a1
    jne .Lfail
    cmp dword ptr [rax+16],0x964e5b22
    jne .Lfail
    cmp dword ptr [rax+32],0x9042a9de
    jne .Lfail
    lea rax,[rip + kernel_path]
    cmp word ptr [rax],92
    jne .Lfail
    cmp word ptr [rax+2],75
    jne .Lfail
    cmp word ptr [rax+22],0
    jne .Lfail
    lea rax,[rip + launch_catalog]
    mov rdx,rax
    sub rdx,r8
    add edx,20
    test edx,15
    jnz .Lfail
    cmp qword ptr [rax],0
    jne .Lfail
    cmp qword ptr [rax+8],0
    jne .Lfail
"""]
    for name, distance, last_byte in (("Skipped", 1, 0xE4), ("Filled", 8, 0xA5),
                                      ("Explicit", 16, 0x00), ("Default", 16, 0x00)):
        checks.append(f"""    lea rax,[rip + .L{name}Start]
    lea rdx,[rip + .L{name}End]
    sub rdx,rax
    cmp edx,{distance}
    jne .Lfail
    cmp byte ptr [rax+{distance if distance == 1 else distance - 1}],{last_byte}
    jne .Lfail
""")
    checks.append("""    lea rax,[rip + .LPageMark]
    mov rdx,rax
    sub rdx,r8
    cmp edx,PageFromEntry
    jne .Lfail
    cmp byte ptr [rax],0x7e
    jne .Lfail
    mov edi,73
    mov eax,1
    int 0x80
    ud2

    .zero 160
.Lfail:
    mov edi,1
    mov eax,1
    int 0x80
    ud2

    .balign 16,0
    .byte 0xe1
""")
    return HEADER + ".equ Page, 1 << 12\n.equ PageFromEntry, Page - 20\n" + "".join(checks) + uefi + """
    .byte 0xe2
""" + launch + """
.LSkippedStart:
    .byte 0xe3
    .p2align 4,,2
.LSkippedEnd:
    .byte 0xe4

    .balign 16,0
.LFilledStart:
    .byte 0xea
    .balign (2 * 4), (0xa0 + 5), (6 + 1)
.LFilledEnd:
    .byte 0xeb

    .balign 16,0
.LExplicitStart:
    .byte 0xec
    .p2align 4, 0x90
.LExplicitEnd:
    .byte 0xed

    .balign 16,0
.LDefaultStart:
    .byte 0xee
    .p2align 4,,15
.LDefaultEnd:
    .byte 0xef

    .p2align 0
    .balign 0
    .balign 1,0x7f
    .p2align 12,0
    .balign Page,0
.LPageMark:
    .byte 0x7e
"""


INVALID_GROUPS = (
    {
        "exponent.asm": HEADER + "start: ret\n.p2align 13\n",
        "nonpower.asm": HEADER + "start: ret\n.balign 3\n",
        "max-zero.asm": HEADER + "start: ret\n.p2align 0,0,0\n",
        "overflow.asm": HEADER + "start: ret\n.zero 16362\n.p2align 12,0\n.byte 1\n",
    },
    {
        "fill-range.asm": HEADER + "start: ret\n.p2align 4,256\n",
        "negative-max.asm": HEADER + "start: ret\n.p2align 4,, -1\n",
        "extra-operands.asm": HEADER + "start: ret\n.p2align 3,0,1,2\n",
        "too-wide.asm": HEADER + "start: ret\n.balign 8192\n",
        "object-align.asm": ".object\n.entry start\nstart: ret\n.p2align 4,0\n",
    },
)


def check_alignment_oracle(scratch, clang):
    source = alignment_source()
    reference = clang_reference(source, clang, scratch)
    guid_offset = reference.index(GUID)
    catalog_pad = guid_offset + 48 + 24
    if (len(reference) != 4097 or not reference.endswith(b"\x7e") or guid_offset % 16 != 4
            or reference[guid_offset - 4:guid_offset] != bytes.fromhex("e1 0f 1f 00")
            or reference[catalog_pad:catalog_pad + 22] != b"\xe2" + bytes(19) + b"\xe3\xe4"
            or b"\xea" + b"\xa5" * 7 + b"\xeb" not in reference
            or b"\xec" + NOP_15 + b"\xed" not in reference
            or b"\xee" + NOP_15 + b"\xef" not in reference):
        raise RuntimeError("Clang fixture did not exercise the expected alignment and fill bytes")
    if assemble_source(source) != reference:
        raise RuntimeError("hosted alignment differs from Clang")
    return reference


def check_native_alignment(configuration, scratch, image, clang, timeout, evidence, *, assembler=None):
    scratch.mkdir()
    reference = check_alignment_oracle(scratch, clang)
    if assembler is None:
        assembler = scratch / "assembler.ivx"
        subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(assembler),
                        "--clang", clang, "--with-include"], check=True, timeout=timeout)
    tools = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", Path(assembler).read_bytes()),
    )
    target = Entry(9, 2, EntryType.FILE, OUTPUT, OLD_EXECUTABLE)
    published = replace(target, data=reference)
    reject_before, reject_separate = INVALID_GROUPS
    sources = {"alignment.asm": alignment_source(), **reject_before}
    valid = tools + tuple(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
                           for number, (name, source) in enumerate(sources.items(), 4))
    example = scratch / "alignment"
    selected_log = run_assembly_fixture(
        configuration, example, image, timeout, valid + (target,), valid + (published,), 2,
        [OLD, *invalid_commands(reject_before, 17, OUTPUT), assemble_in_guest("alignment.asm", OUTPUT),
         READY, *invalid_commands(reject_before, 73, OUTPUT)], [READY], version=5,
    )

    malformed = tools + tuple(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
                              for number, (name, source) in enumerate(reject_separate.items(), 4)) + (target,)
    invalid_log = run_assembly_fixture(
        configuration, scratch / "invalid-alignment", image, timeout, malformed, malformed, 1,
        [OLD, *invalid_commands(reject_separate, 17, OUTPUT)], [OLD], version=5,
    )
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-assembler-alignment.txt").write_bytes(selected_log + invalid_log)
        (evidence / "native-assembler-alignment.asm").write_text(alignment_source(), encoding="ascii")
        (evidence / "native-assembler-alignment.ivx").write_bytes(reference)
        (evidence / "native-assembler-alignment-seed.raw").write_bytes((example / "source.raw").read_bytes())
        (evidence / "native-assembler-alignment-export.raw").write_bytes((example / "export.raw").read_bytes())
    print("PASS native alignment matches Clang and original boot tables, preserves committed output "
          "on rejection, and runs after cold boot", flush=True)
