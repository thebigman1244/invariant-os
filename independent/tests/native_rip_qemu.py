"""Run RIP-relative native assembly and relocated IVXO modules in QEMU."""

from dataclasses import replace
import struct

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, recover_volume
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import assemble_object, assemble_source
from language.linker import LinkError, link_objects
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture


CODE_ADDRESS = 0x40000000
IVX1_HEADER_BYTES = 16

RIP_SOURCE = """.entry start
Earlier:
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
start:
    mov r8,0x9090909090909090
    mov r10,qword ptr [rip+Earlier]
    cmp r10,r8
    jne fail
    cmp qword ptr [rip+Earlier],r8
    jne fail
    lea r11,qword ptr [rip+Earlier]
    cmp r8,[r11]
    jne fail

    mov r9d,0xc3905850
    mov eax,dword ptr [rip + Later]
    cmp eax,r9d
    jne fail
    cmp r9d,dword ptr [rip + Later]
    jne fail
    lea r12,[rip+Later]
    lea r13d,dword ptr [rip+Later]
    cmp r12,r13
    jne fail
    cmp dword ptr [r12],r9d
    jne fail

    test rdi,rdi
    jz done
    xor esi,esi
    mov eax,9
    int 0x80
    mov r10d,81
    cmp eax,r10d
    je write_qword
    mov r10d,68
    cmp eax,r10d
    jne fail
    mov dword ptr [rip+Later],r9d
    jmp fail
write_qword:
    mov qword ptr [rip+Earlier],r8
    jmp fail
done:
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2
Later:
    push rax
    pop rax
    nop
    ret
"""

MAIN_SOURCE = """.entry start
.extern Remote
.extern compute
Earlier:
    mov eax,0x11223344
    ret
start:
    mov r8d,[rip+Earlier]
    cmp r8d,dword ptr [rip+Later]
    jne fail
    mov r9d,0x223344b8
    cmp r8d,r9d
    jne fail
    mov r10d,dword ptr [rip+Remote]
    cmp dword ptr [rip+Remote],r10d
    jne fail
    mov r9d,0xc3905850
    cmp r10d,r9d
    jne fail
    lea r11,[rip+Remote]
    call compute
    mov edi,eax
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2
Later:
    mov eax,0x11223344
    ret
"""

HELPER_SOURCE = """.global Remote
.global compute
Remote:
    push rax
    pop rax
    nop
    ret
compute:
    lea r12,[rip+Remote]
    cmp r11,r12
    jne fail
    mov eax,[rip+Remote]
    cmp eax,r10d
    jne fail
    mov eax,73
    ret
fail:
    mov eax,1
    ret
"""


def malformed_objects(main):
    external = main.index(bytes.fromhex("44 8b 15 00 00 00 00"))
    rex_x = bytearray(main)
    rex_x[external] |= 2
    rex_b = bytearray(main)
    rex_b[external] |= 1
    placeholder = bytearray(main)
    placeholder[external + 3] = 1

    interior = bytearray(main)
    local = interior.index(bytes.fromhex("44 8b 05")) + 3
    displacement, = struct.unpack_from("<i", interior, local)
    struct.pack_into("<i", interior, local, displacement + 1)
    unresolved = assemble_object(MAIN_SOURCE.replace("Remote", "remote"))
    return bytes(rex_x), bytes(rex_b), bytes(interior), bytes(placeholder), unresolved


def check_native_rip(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "rip.asm", RIP_SOURCE.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "numeric.asm", b".entry start\nstart: mov eax,[rip+1]\n"),
        Entry(6, 1, EntryType.FILE, "unknown.asm", b".entry start\nstart: mov eax,[rip+Missing]\n"),
        Entry(7, 1, EntryType.FILE, "write-q.txt", b"Q"),
        Entry(8, 1, EntryType.FILE, "write-d.txt", b"D"),
    )
    app_slot = Entry(9, 2, EntryType.FILE, "rip.ivx", OLD_EXECUTABLE)
    hosted = assemble_source(RIP_SOURCE)
    if hosted[IVX1_HEADER_BYTES:IVX1_HEADER_BYTES + 8] != b"\x90" * 8 or hosted[-4:] != b"\x50\x58\x90\xc3":
        raise RuntimeError("RIP fixture sentinels must be the first and last instructions")
    run = b"run /notes/rip.ivx"
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "rip-assembly", image, timeout,
                                          standalone + (app_slot,),
                                          standalone + (replace(app_slot, data=hosted),), 2, [
        assemble_in_guest("numeric.asm", "rip.ivx", 1),
        (run, exit_status(17)),
        assemble_in_guest("rip.asm", "rip.ivx"),
        assemble_in_guest("unknown.asm", "rip.ivx", 1),
        ready,
        (run + b" write-q.txt", exit_status(0x010e)),
        (run + b" write-d.txt", exit_status(0x010e)),
        ready,
    ], [ready])
    for offset in (IVX1_HEADER_BYTES, len(hosted) - 4):
        fault = b"vector=0x000000000000000e error=0x0000000000000007 "
        address = f" cr2=0x{CODE_ADDRESS + offset:016x}".encode("ascii")
        if not any(fault in line and address in line for line in standalone_log.splitlines()):
            raise RuntimeError("RIP-relative store did not fault at the protected symbol")

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    forward = link_objects((main_object, helper_object))
    reverse = link_objects((helper_object, main_object))
    malformed = malformed_objects(main_object)
    for bad_object in malformed:
        try:
            link_objects((bad_object, helper_object))
        except LinkError:
            continue
        raise RuntimeError("hosted linker accepted a malformed RIP relocation fixture")

    modules = (
        notes,
        assembler,
        linker,
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", malformed[0])
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    assembled = modules + (replace(main_slot, data=main_object), helper_slot)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    reverse_link = b"run linker.ivx /notes/helper.ivo /notes/linked.ivx /notes/main.ivo"
    run_linked = b"run /notes/linked.ivx"
    link_scratch = scratch / "rip-linking"
    linked_log = run_assembly_fixture(configuration, link_scratch, image, timeout,
                                      modules + (main_slot, helper_slot, linked_slot),
                                      assembled + (replace(linked_slot, data=reverse),), 5, [
        (link, exit_status(1)),
        (run_linked, exit_status(17)),
        assemble_in_guest("main.asm", "main.ivo"),
        assemble_in_guest("helper.asm", "helper.ivo"),
        (link, exit_status(0)),
        (run_linked, exit_status(73)),
        (reverse_link, exit_status(0)),
        (run_linked, exit_status(73)),
    ], [(run_linked, exit_status(73))])
    older = bytearray((link_scratch / "export.raw").read_bytes())
    active, _ = recover_volume(older)
    footer = active.offset + EXPANDED_SLOT_SIZE
    older[footer:footer + 8] = bytes(8)
    prior, snapshot = recover_volume(older)
    if prior.generation != 4 or snapshot != Snapshot(assembled + (replace(linked_slot, data=forward),),
                                                    10, expanded=True):
        raise RuntimeError("forward RIP link did not match the hosted bytes in the previous generation")

    names = ("rex-b.ivo", "interior.ivo", "placeholder.ivo", "unknown.ivo")
    negatives = (
        notes,
        replace(linker, object_id=3),
        replace(helper_slot, object_id=4, parent_id=1),
        *(Entry(number, 1, EntryType.FILE, name, payload)
          for number, (name, payload) in enumerate(zip(names, malformed[1:]), 5)),
        linked_slot,
    )
    reject = [
        (f"run linker.ivx {name} /notes/linked.ivx helper.ivo".encode("ascii"), exit_status(1))
        for name in names
    ]
    rejection_log = run_assembly_fixture(configuration, scratch / "rip-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-rip.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS RIP-relative assembly and both IVXO orders match hosted bytes, preserve RX and old output, "
          "and run after cold boot", flush=True)
