"""Run immediate ALU instructions in guest-assembled IVX2 and IVXO code."""

from dataclasses import replace

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.linker import LinkError, link_objects
from language.objectfile import ObjectModule, encode_object
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture
from run_qemu import ROOT


def alu_application():
    console = (ROOT / "kernel/console.inc").read_text(encoding="ascii")
    start = console.index("    cmp rdi, 126\n", console.index("\nconsole_putchar:\n"))
    end = console.index(".Lconsole_write:\n", start)
    filter_body = console[start:end].replace(".Lconsole_invalid", "reject").replace(".Lconsole_write", "accept")
    filter_cases = ((8, 1), (10, 1), (13, 1), (32, 1), (126, 1), (7, 0), (31, 0), (127, 0), (0x100000020, 0))
    check_filter = "".join(f"    mov rdi,{value}\n    call byte_filter\n    cmp eax,{result}\n    jne fail\n"
                           for value, result in filter_cases)
    return """.ivx2 1
.equ Small, 127
.equ FullDword, 0xffffffff
.equ SignedFloor, -0x80000000
.entry start
start:
    mov r10d,0
    add r10d,Small
    add r10d,128
    cmp r10d,255
    jne fail
    sub r10d,128
    sub r10d,Small
    cmp r10d,0
    jne fail

    mov r12d,0
    or r12d,0x80000000
    test r12d,0x80000000
    jz fail
    test r12d,1
    jnz fail
    xor r12d,FullDword
    cmp r12d,0x7fffffff
    jne fail
    and r12d,0xffffff80
    cmp r12d,0x7fffff80
    jne fail

    mov r13,0x100000000
    add r13,-128
    add r13,-129
    mov r14,0xfffffeff
    cmp r13,r14
    jne fail
    sub r13,-129
    sub r13,-128
    mov r14,0x100000000
    cmp r13,r14
    jne fail

    mov r12,-1
    and r12,0x7fffffff
    or r12,SignedFloor
    test r12,SignedFloor
    jz fail
    cmp r12,-1
    jne fail
    xor r12,-1
    cmp r12,0
    jne fail

    mov r10,0xf0
    mov r11,0x3f
    and r10,r11
    cmp r10,0x30
    jne fail
    mov r11d,0x40
    or r10d,r11d
    cmp r10d,0x70
    jne fail
""" + check_filter + """
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2

byte_filter:
""" + filter_body + """accept:
    mov eax,1
    ret
reject:
    mov eax,0
    ret
"""


BAD_SOURCES = {
    "memory.asm": "add dword ptr [r12],1",
    "positive.asm": "cmp rax,0x80000000",
    "negative.asm": "test r10,-2147483649",
    "dword.asm": "or r10d,0x100000000",
}

MAIN_SOURCE = """.equ Addend, 128
.entry start
.extern adjust
start:
    mov r8d,0
    add r8d,Addend
    sub r8d,58
    call adjust
    mov edi,eax
    mov eax,1
    int 0x80
    ud2
"""

HELPER_SOURCE = """.global adjust
adjust:
    mov eax,r8d
    mov r10d,0xff
    and eax,r10d
    mov r10d,1
    or eax,r10d
    xor eax,2
    add eax,4
    test eax,1
    jz fail
    cmp eax,73
    jne fail
    ret
fail:
    mov eax,1
    ret
"""


def check_native_alu(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    source = alu_application()
    hosted = assemble_source(source)
    encodings = ("41 83 c2 7f", "41 81 c2 80 00 00 00", "49 83 c5 80", "49 81 c5 7f ff ff ff",
                 "41 f7 c4 01 00 00 00", "41 83 f4 ff", "4d 21 da", "45 09 da")
    if hosted[:4] != b"IVX2" or any(bytes.fromhex(encoding) not in hosted for encoding in encodings):
        raise RuntimeError("immediate ALU fixture did not exercise its canonical encodings")

    bad_sources = {name: f".entry start\nstart: {statement}\n" for name, statement in BAD_SOURCES.items()}
    for bad in bad_sources.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid immediate fixture")
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "alu.asm", source.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, bad.encode("ascii"))
          for number, (name, bad) in enumerate(bad_sources.items(), 5)),
    )
    app_slot = Entry(9, 2, EntryType.FILE, "alu.ivx", OLD_EXECUTABLE)
    run = b"run /notes/alu.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "immediate-alu", image, timeout,
                                          standalone + (app_slot,),
                                          standalone + (replace(app_slot, data=hosted),), 2, [
        *(command for name in bad_sources for command in (assemble_in_guest(name, "alu.ivx", 1), before)),
        assemble_in_guest("alu.asm", "alu.ivx"),
        ready,
        assemble_in_guest("positive.asm", "alu.ivx", 1),
        ready,
    ], [ready])

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    hosted_linked = link_objects((main_object, helper_object))
    invalid_extension = bytearray(main_object)
    marker = invalid_extension.index(bytes.fromhex("41 81 c0 80 00 00 00"))
    invalid_extension[marker + 2] |= 0x10  # Group1 /2 is outside the allowed profile.
    try:
        link_objects((bytes(invalid_extension), helper_object))
    except LinkError:
        pass
    else:
        raise RuntimeError("hosted linker accepted the reserved Group1 extension")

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
    linked_log = run_assembly_fixture(configuration, scratch / "alu-linking", image, timeout,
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
        "prefix.ivo": "45 83 c0 7f c3",
        "truncated.ivo": "41 81 c0 80 00",
        "long-small.ivo": "41 81 c0 7f 00 00 00 c3",
    }
    invalid_objects = {name: encode_object(ObjectModule(bytes.fromhex(code), 0, (), (), ()))
                       for name, code in invalid_encodings.items()}
    for obj in invalid_objects.values():
        try:
            link_objects((obj, helper_object))
        except LinkError:
            continue
        raise RuntimeError("hosted linker accepted a malformed immediate encoding")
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
    rejection_log = run_assembly_fixture(configuration, scratch / "alu-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-alu.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS immediate ALU guest IVX2 and IVXO match hosted bytes, preserve prior output on rejection, "
          "and run after cold boot", flush=True)
