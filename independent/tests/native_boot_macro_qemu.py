"""Exercise the boot loader's real checked calls inside a native guest task."""

from dataclasses import replace
from pathlib import Path
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import HEADER, clang_reference, invalid_commands
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT

from language.assembler import AssemblyError, assemble_source


OUTPUT = "boot-macro.ivx"
RUN = f"run /notes/{OUTPUT}".encode("ascii")
OLD = RUN, exit_status(17)
READY = RUN, exit_status(73)
BOOT_METHOD_BYTES = {
    bytes.fromhex("41 ff 54 24 28"): 1,            # call [r12 + 40]
    bytes.fromhex("ff 51 08"): 2,                  # call [rcx + 8]
    bytes.fromhex("41 ff 94 24 e8 00 00 00"): 1,   # call [r12 + 232]
}


def boot_sources():
    uefi = (ROOT / "boot/uefi.s").read_text(encoding="ascii")
    lines = uefi.splitlines()
    definitions = [
        next(line for line in lines if line.startswith(f".equ {name},"))
        for name in ("BS_ALLOCATE_PAGES", "FS_OPEN_VOLUME", "BS_EXIT_BOOT_SERVICES")
    ]
    messages = [
        next(line for line in lines if line.startswith(f"{name}:"))
        for name in ("context_error", "volume_error")
    ]
    start = uefi.index(".macro checked_call ")
    end = uefi.index("\n.endm", start) + len("\n.endm")
    macro = uefi[start:end]
    allocate, open_volume, exit_services = (
        next(line for line in lines if line.strip() == call)
        for call in ("checked_call r12, BS_ALLOCATE_PAGES, context_error",
                     "checked_call rcx, FS_OPEN_VOLUME, volume_error",
                     "call qword ptr [r12 + BS_EXIT_BOOT_SERVICES]")
    )
    return definitions, messages, macro, allocate, open_volume, exit_services


def boot_macro_source():
    definitions, messages, macro, allocate, open_volume, exit_services = boot_sources()
    return "\n".join((
        HEADER.rstrip("\n"), *definitions, macro, """start:
    mov edi,67
    mov r12d,0x40004000
    lea r10,[rip + .Lallocate]
    mov qword ptr [r12 + BS_ALLOCATE_PAGES],r10
    lea r10,[rip + .Lexit_services]
    mov qword ptr [r12 + BS_EXIT_BOOT_SERVICES],r10
    lea rcx,[r12 + 512]
    lea r10,[rip + .Lopen_volume]
    mov qword ptr [rcx + FS_OPEN_VOLUME],r10
""", allocate, open_volume, exit_services, """
    test rax,rax
    jnz .Lunexpected
    lea r10,[rip + .Lfailed_method]
    mov qword ptr [rcx + FS_OPEN_VOLUME],r10
""", open_volume, """
    jmp .Lunexpected

    .zero 160
fail_before_exit:
    cmp edi,73
    jne .Lunexpected
    mov r10,0x100000000
    cmp rax,r10
    jne .Lunexpected
    lea r10,[rip + volume_error]
    cmp rbx,r10
    jne .Lunexpected
    jmp .Lexit

.Lallocate:
    add edi,1
    xor eax,eax
    ret
.Lopen_volume:
    add edi,2
    xor eax,eax
    ret
.Lexit_services:
    add edi,3
    xor eax,eax
    ret
.Lfailed_method:
    mov rax,0x100000000
    ret

    .zero 160
.Lunexpected:
    mov edi,1
.Lexit:
    mov eax,1
    int 0x80
    ud2
""", *messages, "",
    ))


def rejected_sources():
    definitions, _, macro, _, _, _ = boot_sources()
    prefix = HEADER + "\n".join((*definitions, macro, "")) + "\n"
    return (
        {
            "arity.asm": prefix + "start:\nchecked_call r12, BS_ALLOCATE_PAGES\nret\n",
            "unclosed.asm": HEADER + "start: ret\n.macro unclosed arg\nmov eax,\\arg\n",
            "unsized.asm": HEADER + "start: call [r12 + 40]\nret\n",
            "too-large.asm": HEADER + ".macro Fill\n" + "nop\n" * 129 + ".endm\nstart:\nFill\nret\n",
        },
        {
            "indexed.asm": HEADER + "start: call qword ptr [r12 + r10 * 2]\nret\n",
            "rip-address.asm": HEADER + "start: call qword ptr [rip + start]\nret\n",
            "register.asm": HEADER + "start: call r12\nret\n",
            "nested.asm": HEADER + ".macro Inner\nnop\n.endm\n.macro Outer\nInner\n.endm\nstart:\nOuter\nret\n",
            "object.asm": ".object\n.entry start\nstart: call qword ptr [r12 + 40]\nret\n",
        },
    )


def check_boot_oracle(scratch, clang):
    source = boot_macro_source()
    reference = clang_reference(source, clang, scratch)
    if any(reference.count(code) != count for code, count in BOOT_METHOD_BYTES.items()):
        raise RuntimeError("Clang fixture did not exercise the three UEFI method displacements")
    if reference.count(b"\x0f\x85") != 7:
        raise RuntimeError("Clang fixture did not use rel32 for every conditional branch")
    if assemble_source(source) != reference:
        raise RuntimeError("hosted boot macro assembly differs from Clang")
    return reference


def check_native_boot_macro(configuration, scratch, image, clang, timeout, evidence, *, assembler=None):
    scratch.mkdir()
    reference = check_boot_oracle(scratch, clang)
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
    reject_before, reject_separate = rejected_sources()
    inputs = {"boot-macro.asm": boot_macro_source(), **reject_before}
    entries = tools + tuple(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
                            for number, (name, source) in enumerate(inputs.items(), 4))
    example = scratch / "boot-macro"
    selected_log = run_assembly_fixture(
        configuration, example, image, timeout, entries + (target,), entries + (published,), 2,
        [OLD, *invalid_commands(reject_before, 17, OUTPUT), assemble_in_guest("boot-macro.asm", OUTPUT),
         READY, *invalid_commands(reject_before, 73, OUTPUT)], [READY], version=5,
    )

    malformed = tools + tuple(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
                              for number, (name, source) in enumerate(reject_separate.items(), 4)) + (target,)
    invalid_log = run_assembly_fixture(
        configuration, scratch / "invalid-macro-and-calls", image, timeout, malformed, malformed, 1,
        [OLD, *invalid_commands(reject_separate, 17, OUTPUT)], [OLD], version=5,
    )
    invalid_definitions = {
        "stray-endm.asm": HEADER + "start: ret\n.if 0\n.endm\n.endif\n",
        "comma.asm": HEADER + "start: ret\n.macro Bad\nret,\n.endm\n",
        "nul.asm": HEADER + "start: ret\n.macro Bad\nret\0\n.endm\n",
    }
    for source in invalid_definitions.values():
        try:
            assemble_source(source)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted a malformed macro definition")
    named_call = HEADER + """.equ Slot, 40
start:
    lea r12, [rsp - 64]
    lea rax, [rip + method]
    mov qword ptr [r12 + Slot], rax
    call qword ptr [r12 + Slot]
    mov edi, eax
    mov eax, 1
    int 0x80
    ud2
method:
    mov eax, 73
    ret
"""
    named_oracle = scratch / "named-slot-oracle"
    named_oracle.mkdir()
    named_image = clang_reference(named_call, clang, named_oracle)
    if assemble_source(named_call) != named_image:
        raise RuntimeError("bare constant in an indirect call differs from Clang")
    definition_sources = invalid_definitions | {"named-slot.asm": named_call}
    definitions = tools + tuple(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
                                for number, (name, source) in enumerate(definition_sources.items(), 4))
    definition_log = run_assembly_fixture(
        configuration, scratch / "macro-definitions-and-named-slot", image, timeout, definitions + (target,),
        definitions + (replace(target, data=named_image),), 2,
        [OLD, *invalid_commands(invalid_definitions, 17, OUTPUT), assemble_in_guest("named-slot.asm", OUTPUT),
         READY], [READY], version=5,
    )
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-assembler-boot-macro.txt").write_bytes(selected_log + invalid_log + definition_log)
        (evidence / "native-assembler-boot-macro.asm").write_text(boot_macro_source(), encoding="ascii")
        (evidence / "native-assembler-boot-macro.ivx").write_bytes(reference)
        (evidence / "native-assembler-boot-macro-seed.raw").write_bytes((example / "source.raw").read_bytes())
        (evidence / "native-assembler-boot-macro-export.raw").write_bytes((example / "export.raw").read_bytes())
    print("PASS native boot checked calls match Clang, dispatch scoped method pointers, preserve "
          "output on rejection, and run after cold boot", flush=True)
