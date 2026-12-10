"""Verify indexed native assembly, linked SIB decoding, and cold execution."""

from dataclasses import replace
import struct

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import assemble_object, assemble_source
from language.linker import link_objects
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture


ARRAY_INPUT = struct.pack("<4I", 7, 11, 13, 17)
ARRAY_OUTPUT = struct.pack("<4I", 9, 13, 15, 19)

ARRAY_SOURCE = """.ivx2 2
.entry start
start:
    mov r14,rsi
    mov rbx,0x40004000
    mov eax,13
    mov esi,0
    mov rdx,rbx
    mov r10d,16
    int 0x80
    mov ecx,16
    cmp rax,rcx
    jne fail

    lea r15,[rbx+4096]
    mov rcx,0
    mov r13,4
    mov r8d,2
    mov r10,1
array_loop:
    mov eax,dword ptr [rbx+rcx*4]
    add eax,r8d
    mov [r15+rcx*4],eax
    add rcx,r10
    cmp rcx,r13
    jb array_loop

    mov rbp,rbx
    mov rcx,0
    mov eax,[rbp+rcx]
    mov r10d,7
    cmp eax,r10d
    jne fail

    mov r13,r15
    mov r12,1
    mov rax,qword ptr [r13+r12*8]
    mov r10,0x000000130000000f
    cmp rax,r10
    jne fail
    cmp qword ptr [r13+r12*8],r10
    jne fail
    lea r11d,[r13+r12*2+127]
    lea r10,[r15+129]
    cmp r11,r10
    jne fail

    mov r12,r15
    mov r9,1
    mov r11d,[r12+r9*4]
    mov r10d,13
    cmp r11d,r10d
    jne fail
    mov r10d,0x78563412
    mov dword ptr [r12+r9*2+127],r10d
    cmp r10d,[r12+r9*2+127]
    jne fail
    mov dword ptr [r12+r9*2+128],r10d
    cmp [r12+r9*2+128],r10d
    jne fail
    mov dword ptr [r12+r9*2-128],r10d
    cmp r10d,[r12+r9*2-128]
    jne fail
    mov dword ptr [r12+r9*2-129],r10d
    cmp [r12+r9*2-129],r10d
    jne fail

    push rbx
    push rbp
    mov rcx,1
    mov r10,0x1020304050607080
    mov qword ptr [rsp+rcx*8],r10
    cmp r10,[rsp+rcx*8]
    jne fail
    pop rax
    pop rax

    test r14,r14
    jz success
    mov rdi,r14
    mov rsi,r15
    mov edx,16
    mov eax,17
    int 0x80
    mov ecx,16
    cmp rax,rcx
    jne fail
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
    mov r12,1
    mov rbp,0x40004000
    mov r9,70
    mov qword ptr [rbp+r12*8],r9
    call adjust
    mov edi,eax
    mov eax,1
    int 0x80
    ud2
"""

HELPER_SOURCE = """.global adjust
adjust:
    lea r13,[rbp+r12*8]
    mov eax,[r13]
    mov rcx,1
    mov r10d,3
    add eax,r10d
    mov dword ptr [rbp+rcx*8],eax
    cmp eax,[rbp+r12*8]
    jnz fail
    ret
fail:
    mov eax,1
    ret
"""


def check_native_indexed(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])

    array_files = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "array.asm", ARRAY_SOURCE.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "rsp-index.asm", b".entry start\nstart: mov eax,[r9+rsp*2]\n"),
        Entry(6, 1, EntryType.FILE, "bad-scale.asm", b".entry start\nstart: mov eax,[r9+r12*3]\n"),
        Entry(7, 1, EntryType.FILE, "array.bin", ARRAY_INPUT),
    )
    application = Entry(8, 2, EntryType.FILE, "array.ivx", OLD_EXECUTABLE)
    result = Entry(9, 2, EntryType.FILE, "result.bin", b"Original array output.\n")
    hosted = assemble_source(ARRAY_SOURCE)
    if hosted[:4] != b"IVX2":
        raise RuntimeError("indexed array fixture must exercise an IVX2 application")
    run_array = b"run /notes/array.ivx array.bin"
    array_log = run_assembly_fixture(configuration, scratch / "indexed-array", image, timeout,
                                     array_files + (application, result),
                                     array_files + (replace(application, data=hosted),
                                                    replace(result, data=ARRAY_OUTPUT)), 3, [
        assemble_in_guest("rsp-index.asm", "array.ivx", 1),
        (b"run /notes/array.ivx", exit_status(17)),
        assemble_in_guest("array.asm", "array.ivx"),
        assemble_in_guest("bad-scale.asm", "array.ivx", 1),
        (run_array + b" /notes/result.bin", exit_status(73)),
    ], [(run_array, exit_status(73))])

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    hosted_linked = link_objects((main_object, helper_object))
    no_base = bytearray(main_object)
    modrm = no_base.index(bytes.fromhex("4e 89 4c e5 00")) + 2
    no_base[modrm] &= 0x3f  # Mod 00 with SIB base 101 removes the required base.
    modules = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"]),
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", bytes(no_base))
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    run_linked = b"run /notes/linked.ivx"
    linked_log = run_assembly_fixture(configuration, scratch / "indexed-linking", image, timeout,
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
        (evidence / "native-assembler-indexed.txt").write_bytes(array_log + linked_log)
    print("PASS indexed IVX2 arrays and IVXO linking match hosted bytes, preserve output on rejection, "
          "and run after cold boot", flush=True)
