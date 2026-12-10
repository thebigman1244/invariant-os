"""Run guest-assembled ALU instructions with immediate memory destinations."""

from dataclasses import replace

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.linker import LinkError, link_objects
from language.objectfile import ObjectModule, encode_object
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture
from run_qemu import ROOT


def memory_alu_application():
    source = (ROOT / "fs/handles.inc").read_text(encoding="ascii")
    fields = ("VFS_HANDLE_ID", "VFS_HANDLE_OWNER")
    declarations = [next(line for line in source.splitlines() if line.startswith(f".equ {field},"))
                    for field in fields]
    start = source.index("    mov qword ptr [rdx + VFS_HANDLE_ID], 0\n", source.index("\nvfs_close:\n"))
    tail = source[start:].split("\n\n", 1)[0]
    return "\n".join((".ivx2 2", *declarations, """
.equ Record, 0x40004000
.equ Array, Record + 4096
.equ Slot, 128
.equ FullDword, 0xffffffff
.equ SignedFloor, -0x80000000
.entry start
start:
    mov rdx,Record
    mov qword ptr [rdx+VFS_HANDLE_ID],-1
    mov qword ptr [rdx+VFS_HANDLE_OWNER],-2
    mov qword ptr [rdx+16],0x1234
    call clear_record
    cmp qword ptr [rdx+VFS_HANDLE_ID],0
    jne fail
    cmp qword ptr [rdx+VFS_HANDLE_OWNER],0
    jne fail
    cmp qword ptr [rdx+16],0x1234
    jne fail

    mov r12,Array
    mov r9,1
    mov dword ptr [r12+r9*4+Slot],FullDword
    cmp dword ptr [r12+r9*4+Slot],-1
    jne fail
    xor dword ptr [r12+r9*4+Slot],FullDword
    add dword ptr [r12+r9*4+Slot],127
    add dword ptr [r12+r9*4+Slot],128
    sub dword ptr [r12+r9*4+Slot],129
    or dword ptr [r12+r9*4+Slot],0x80000000
    test dword ptr [r12+r9*4+Slot],0x80000000
    jz fail
    test dword ptr [r12+r9*4+Slot],1
    jnz fail
    and dword ptr [r12+r9*4+Slot],0x7fffffff
    cmp dword ptr [r12+r9*4+Slot],126
    jne fail

    lea r13,[r12+256]
    mov qword ptr [r13],SignedFloor
    cmp qword ptr [r13],SignedFloor
    jne fail
    test qword ptr [r13],SignedFloor
    jz fail
    add qword ptr [r13],-128
    add qword ptr [r13],-129
    mov rax,[r13]
    mov r10,-2147483905
    cmp rax,r10
    jne fail
    sub qword ptr [r13],-129
    sub qword ptr [r13],-128
    or qword ptr [r13],0x7fffffff
    cmp qword ptr [r13],-1
    jne fail
    and qword ptr [r13],0x7fffffff
    cmp qword ptr [r13],0x7fffffff
    jne fail
    xor qword ptr [r13],0x7fffffff
    cmp qword ptr [r13],0
    jne fail
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2
clear_record:
""".strip(), tail, ""))


BAD_SOURCES = {
    "width.asm": "mov [r12],1",
    "rip.asm": "mov dword ptr [rip+start+1],1",
    "qword.asm": "mov qword ptr [r12],0x80000000",
    "dword.asm": "test dword ptr [r12],0x100000000",
}

MAIN_SOURCE = """.equ Slot, 128
.entry start
.extern adjust
start:
    mov r12,0x40004000
    mov r9,1
    mov dword ptr [r12+r9*4+Slot],128
    sub dword ptr [r12+r9*4+Slot],58
    call adjust
    mov edi,eax
    mov eax,1
    int 0x80
    ud2
"""

HELPER_SOURCE = """.equ Slot, 128
.global adjust
adjust:
    or dword ptr [r12+r9*4+Slot],1
    xor dword ptr [r12+r9*4+Slot],2
    add dword ptr [r12+r9*4+Slot],4
    test dword ptr [r12+r9*4+Slot],1
    jz fail
    cmp dword ptr [r12+r9*4+Slot],73
    jne fail
    mov eax,[r12+r9*4+Slot]
    ret
fail:
    mov eax,1
    ret
"""


def require_bad_object(payload, helper):
    try:
        link_objects((payload, helper))
    except LinkError:
        return
    raise RuntimeError("hosted linker accepted a malformed memory-immediate encoding")


def check_native_memory_alu(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    source = memory_alu_application()
    hosted = assemble_source(source)
    encodings = ("43 c7 84 8c 80 00 00 00 ff ff ff ff", "43 83 84 8c 80 00 00 00 7f",
                 "43 81 84 8c 80 00 00 00 80 00 00 00", "43 f7 84 8c 80 00 00 00 01 00 00 00",
                 "49 c7 45 00 00 00 00 80", "49 83 45 00 80", "49 81 45 00 7f ff ff ff")
    if hosted[:4] != b"IVX2" or any(bytes.fromhex(encoding) not in hosted for encoding in encodings):
        raise RuntimeError("memory-immediate fixture missed a canonical encoding")
    bad_sources = {name: f".entry start\nstart: {statement}\n" for name, statement in BAD_SOURCES.items()}
    for bad in bad_sources.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid memory-immediate fixture")
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "memory-alu.asm", source.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, bad.encode("ascii"))
          for number, (name, bad) in enumerate(bad_sources.items(), 5)),
    )
    app_slot = Entry(9, 2, EntryType.FILE, "alu.ivx", OLD_EXECUTABLE)
    run = b"run /notes/alu.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "memory-alu", image, timeout,
                                          standalone + (app_slot,),
                                          standalone + (replace(app_slot, data=hosted),), 2, [
        *(operation for name in bad_sources for operation in (assemble_in_guest(name, "alu.ivx", 1), before)),
        assemble_in_guest("memory-alu.asm", "alu.ivx"),
        ready,
        assemble_in_guest("rip.asm", "alu.ivx", 1),
        ready,
    ], [ready])

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    hosted_linked = link_objects((main_object, helper_object))
    invalid_extension = bytearray(main_object)
    marker = invalid_extension.index(bytes.fromhex("43 c7 84 8c 80 00 00 00 80 00 00 00"))
    invalid_extension[marker + 2] |= 8  # C7 requires extension /0.
    require_bad_object(bytes(invalid_extension), helper_object)
    modules = (
        notes,
        assembler,
        linker,
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", bytes(invalid_extension))
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    run_linked = b"run /notes/linked.ivx"
    linked_log = run_assembly_fixture(configuration, scratch / "memory-alu-linking", image, timeout,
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

    invalid_encodings = {
        "rip.ivo": "42 c7 05 00 00 00 00 01 00 00 00 c3",
        "prefix.ivo": "44 83 00 01 c3",
        "truncated.ivo": "81 00 80 00",
        "long-small.ivo": "81 00 7f 00 00 00 c3",
    }
    invalid_objects = {name: encode_object(ObjectModule(bytes.fromhex(code), 0, (), (), ()))
                       for name, code in invalid_encodings.items()}
    for obj in invalid_objects.values():
        require_bad_object(obj, helper_object)
    negatives = (
        notes,
        replace(linker, object_id=3),
        replace(helper_slot, object_id=4, parent_id=1),
        *(Entry(number, 1, EntryType.FILE, name, obj)
          for number, (name, obj) in enumerate(invalid_objects.items(), 5)),
        linked_slot,
    )
    reject = [(f"run linker.ivx {name} /notes/linked.ivx helper.ivo".encode("ascii"), exit_status(1))
              for name in invalid_objects]
    rejection_log = run_assembly_fixture(configuration, scratch / "memory-alu-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-memory-alu.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS memory-immediate guest IVX2 and IVXO match hosted bytes, retain prior output on rejection, "
          "and run after cold boot", flush=True)
