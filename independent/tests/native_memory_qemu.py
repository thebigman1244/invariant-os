"""Exercise native assembly, execution, and linking of memory operands."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import Entry, EntryType, Snapshot, create_volume, recover_volume, volume_format
from installed_qemu import installed_session
from language.assembler import assemble_object, assemble_source
from language.linker import link_objects
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


INPUT = bytes(range(1, 9))
RESULT = b"MEMORY!\n"
INITIAL_RESULT = b"Original output.\n"

MEMORY_SOURCE = """.entry start
start:
    mov r14,rsi
    mov r9,0x40004000
    mov eax,13
    mov esi,0
    mov rdx,r9
    mov r10d,8
    int 0x80
    mov ecx,8
    cmp rax,rcx
    jnz fail
    mov r10,qword ptr [r9]
    mov r11,0x0807060504030201
    cmp r10,r11
    jne fail

    lea r12,[r9+128]
    lea r10d,[r12 - 128]
    cmp r10,r9
    jne fail
    mov r11,0x0a2159524f4d454d
    mov qword ptr [r12-128],r11
    cmp r11,qword ptr [r9]
    jne fail
    mov r10d,0x12345678
    mov dword ptr [r12+127],r10d
    cmp [r12+127],r10d
    jne fail
    mov [r12+128],r11
    mov r10,[r12+128]
    cmp r10,r11
    jne fail

    lea r13,[r9+129]
    cmp r10,[r13-129]
    jne fail
    lea r13,[r9+384]
    mov rbp,r13
    mov [rbp],r11
    mov r10,[r13]
    cmp qword ptr [rbp],r10
    jne fail
    cmp r10,r11
    jne fail

    push r10
    push r11
    mov r11,0x1020304050607080
    mov qword ptr [rsp],r11
    cmp r11,qword ptr [rsp]
    jne fail
    cmp qword ptr [rsp+8],r10
    jz stack_ok
    jmp fail
stack_ok:
    pop r11
    pop rbx
    mov eax,0
    mov ebx,1
    cmp eax,ebx
    jc carry_ok
    jmp fail
carry_ok:
    jnc fail
    test r14,r14
    jz success
    mov rdi,r14
    mov rsi,r9
    mov edx,8
    mov eax,17
    int 0x80
    mov ecx,8
    cmp rax,rcx
    jnz fail
success:
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2
"""

MAIN_SOURCE = """.entry start
.extern adjust
start:
    mov r12,0x40004000
    mov r9d,70
    mov dword ptr [r12+128],r9d
    call adjust
    mov edi,eax
    mov eax,1
    int 0x80
    ud2
"""

HELPER_SOURCE = """.global adjust
adjust:
    lea r13,[r12+128]
    mov eax,dword ptr [r13]
    mov r9d,3
    add eax,r9d
    mov dword ptr [r13],eax
    cmp eax,dword ptr [r12+128]
    jnz fail
    ret
fail:
    mov eax,1
    ret
"""


def build_guest_assembly_tools(scratch, clang, timeout):
    scratch.mkdir()
    tools = {}
    for name in ("assembler", "linker"):
        binary = scratch / f"{name}.ivx"
        subprocess.run([sys.executable, str(ROOT / f"tools/build_native_{name}.py"), str(binary),
                        "--clang", clang], check=True, timeout=timeout)
        tools[name] = binary.read_bytes()
    return tools


def run_assembly_fixture(configuration, directory, image, timeout, entries, expected, generation, commands,
                         cold_commands, *, version=4):
    directory.mkdir()
    source = directory / "source.raw"
    exported = directory / "export.raw"
    initial = create_volume(Snapshot(entries, 10, version=version), version=version)
    source.write_bytes(initial)
    qemu, firmware, variables = configuration
    args = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
            "--firmware-code", str(firmware), "--firmware-vars", str(variables), "--image", str(image),
            "--volume", str(source), "--export-volume", str(exported)]
    warm = installed_session(args, [(b"grant /notes", b"Write scope: /notes"), *commands], timeout)
    saved = exported.read_bytes()
    active, actual = recover_volume(saved)
    if (active.generation != generation or volume_format(saved).version != version
            or actual != Snapshot(expected, 10, version=version)):
        raise RuntimeError(f"{directory.name} export did not retain the exact published files")
    if source.read_bytes() != initial:
        raise RuntimeError(f"{directory.name} export changed the initial image")

    cold_scratch = directory / "cold"
    cold_scratch.mkdir()
    args = command(configuration, image, cold_scratch, data_fixture=saved,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold = installed_session(args, cold_commands, timeout, status=EXPORT_EXIT_STATUS)
    if (cold_scratch / "data.raw").read_bytes() != saved:
        raise RuntimeError(f"{directory.name} changed the read-only export")
    return warm + cold


def assemble_in_guest(name, output, status=0):
    return f"run assembler.ivx {name} /notes/{output}".encode("ascii"), exit_status(status)


def check_native_memory(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])

    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "memory.asm", MEMORY_SOURCE.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "subtract-index.asm", b".entry start\nstart: mov eax,[r9-r10]\n"),
        Entry(6, 1, EntryType.FILE, "width.asm", b".entry start\nstart: mov eax,qword ptr [r9]\n"),
        Entry(7, 1, EntryType.FILE, "source.bin", INPUT),
    )
    application = Entry(8, 2, EntryType.FILE, "app.ivx", OLD_EXECUTABLE)
    result = Entry(9, 2, EntryType.FILE, "result.bin", INITIAL_RESULT)
    hosted_application = assemble_source(MEMORY_SOURCE)
    execute = b"run /notes/app.ivx source.bin"
    inspect = (b"cat /notes/result.bin", RESULT)
    standalone_log = run_assembly_fixture(configuration, scratch / "memory-assembly", image, timeout,
                                          standalone + (application, result),
                                          standalone + (replace(application, data=hosted_application),
                                                        replace(result, data=RESULT)), 3, [
        (b"run /notes/app.ivx", exit_status(17)),
        assemble_in_guest("subtract-index.asm", "app.ivx", 1),
        (b"run /notes/app.ivx", exit_status(17)),
        assemble_in_guest("memory.asm", "app.ivx"),
        assemble_in_guest("width.asm", "app.ivx", 1),
        (execute + b" /notes/result.bin", exit_status(73)),
        inspect,
    ], [(execute, exit_status(73)), inspect])

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    hosted_linked = link_objects((main_object, helper_object))
    malformed_object = bytearray(main_object)
    sib = malformed_object.index(bytes.fromhex("45 89 8c 24 80 00 00 00")) + 3
    malformed_object[sib] ^= 0x40  # A SIB without an index cannot carry a scale.
    modules = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"]),
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", bytes(malformed_object))
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    run_linked = b"run /notes/linked.ivx"
    linked_log = run_assembly_fixture(configuration, scratch / "memory-linking", image, timeout,
                                      modules + (main_slot, helper_slot, linked_slot),
                                      modules + (replace(main_slot, data=main_object), helper_slot,
                                                 replace(linked_slot, data=hosted_linked)), 4, [
        (link, exit_status(1)),
        (run_linked, exit_status(17)),
        assemble_in_guest("main.asm", "main.ivo"),
        assemble_in_guest("helper.asm", "helper.ivo"),
        (link, exit_status(0)),
        (run_linked, exit_status(73)),
    ], [(run_linked, exit_status(73))])

    if evidence:
        (evidence / "native-assembler-memory.txt").write_bytes(standalone_log + linked_log)
    print("PASS guest memory assembly and IVXO linking match hosted bytes, preserve output on rejection, "
          "and run after cold boot", flush=True)
