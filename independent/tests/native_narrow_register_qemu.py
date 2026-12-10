"""Verify guest byte and word registers, memory operands, and IVXO relocations."""

from dataclasses import replace

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.linker import link_objects
from language.objectfile import ObjectModule, encode_object
from native_memory_alu_qemu import require_bad_object
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture
from run_qemu import ROOT


def narrow_register_application():
    console = (ROOT / "userland/console.inc").read_text(encoding="ascii")
    start = console.index("\n.Lconsole_classify:\n") + len("\n.Lconsole_classify:\n")
    end = console.index("    cmp r14d, CONSOLE_LINE_CAPACITY\n", start)
    classifier = console[start:end]
    for label in ("return", "submit", "erase", "read"):
        classifier = classifier.replace(f".Lconsole_{label}", f"class_{label}")
    append = next(line for line in console[end:].splitlines() if line.strip() == "mov [r15 + r14], al")
    cases = ((13, 1), (10, 2), (8, 3), (127, 3), (7, 0), (32, 4), (126, 4), (33, 4), (255, 0))
    check_classifier = "".join(f"    mov al,{value}\n    call classify\n    cmp eax,{result}\n    jne fail\n"
                               for value, result in cases)
    byte_registers = ("al", "cl", "dl", "bl", "bpl", "sil", "dil", "ah", "ch", "dh", "bh",
                      *(f"r{index}b" for index in range(8, 16)))
    word_registers = ("ax", "cx", "dx", "bx", "bp", "si", "di", *(f"r{index}w" for index in range(8, 16)))
    check_registers = "".join(f"    mov {register},{value}\n    cmp {register},{value}\n    jne fail\n"
                              for registers, value in ((byte_registers, 0xa5), (word_registers, 0xa55a))
                              for register in registers)
    return """.ivx2 2
.equ Slot, 128
.entry start
start:
""" + check_registers + """
    mov r11,rsp
    sub rsp,16
    mov spl,0xe0
    cmp spl,0xe0
    mov rsp,r11
    jne fail
    mov sp,0x2fe0
    cmp sp,0x2fe0
    mov rsp,r11
    jne fail

    mov ah,10
    mov bh,3
    add ah,bh
    or ah,0x80
    and ah,0x7f
    sub ah,2
    xor ah,1
    test ah,2
    jz fail
    cmp ah,10
    jne fail
    mov r8b,0xa0
    mov r10b,0x31
    and r8b,r10b
    or r8b,r10b
    test r8b,r10b
    jz fail
    cmp r8b,r10b
    jne fail
    xor r8b,r10b
    cmp r8b,0
    jne fail

    mov r8w,0xffff
    xor r8w,0xffff
    add r8w,127
    add r8w,128
    sub r8w,-128
    mov r10w,0x01f0
    and r8w,r10w
    mov r10w,0x000f
    or r8w,r10w
    test r8w,0x0100
    jz fail
    cmp r8w,383
    jne fail

    mov rsi,0x40004000
    mov dword ptr [rsi],0x5a5adead
    mov ah,0xa5
    mov [rsi],ah
    mov dh,[rsi]
    cmp dh,ah
    jne fail
    cmp byte ptr [rsi],dh
    jne fail
    cmp dword ptr [rsi],0x5a5adea5
    jne fail

    lea r12,[rsi+4096]
    mov r9,1
    mov dword ptr [r12+r9*2+Slot],0x5aa50000
    mov r13b,0x55
    mov byte ptr [r12+r9*2+Slot],r13b
    mov r15b,[r12+r9*2+Slot]
    cmp r15b,byte ptr [r12+r9*2+Slot]
    jne fail
    cmp r15b,0x55
    jne fail
    cmp dword ptr [r12+r9*2+Slot],0x5aa50055
    jne fail
    mov r13w,0xabcd
    mov word ptr [r12+r9*2+Slot],r13w
    mov r10w,[r12+r9*2+Slot]
    cmp r10w,word ptr [r12+r9*2+Slot]
    jne fail
    cmp [r12+r9*2+Slot],r10w
    jne fail
    cmp r10w,0xabcd
    jne fail
    cmp dword ptr [r12+r9*2+Slot],0x5aa5abcd
    jne fail

    mov ah,[rip+ByteMarker]
    cmp ah,0x90
    jne fail
    cmp ah,[rip+ByteMarker]
    jne fail
    cmp byte ptr [rip+ByteMarker],ah
    jne fail
    mov r10w,[rip+WordMarker]
    cmp r10w,0x5850
    jne fail
    cmp word ptr [rip+WordMarker],r10w
    jne fail

    lea r15,[rsi+32]
    mov r14,0
    mov dword ptr [r15],0x12345600
""" + check_classifier + """
    cmp dword ptr [r15],0x12345621
    jne fail
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2

classify:
""" + classifier + append + """
    mov eax,4
    ret
class_read:
    mov eax,0
    ret
class_return:
    mov eax,1
    ret
class_submit:
    mov eax,2
    ret
class_erase:
    mov eax,3
    ret
ByteMarker:
    nop
WordMarker:
    push rax
    pop rax
    ret
"""


BAD_SOURCES = {
    "high-register.asm": "mov ah,r8b",
    "high-index.asm": "cmp ah,[rax+r9*2]",
    "range.asm": "test r10b,256",
    "width.asm": "mov ax,byte ptr [rax]",
}

MAIN_SOURCE = """.entry start
.extern WordTarget
.extern ByteTarget
.extern adjust
start:
    mov r8w,[rip+WordTarget]
    mov ah,[rip+ByteTarget]
    cmp ah,0x90
    jne fail
    call adjust
    mov edi,eax
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2
"""

HELPER_SOURCE = """.global WordTarget
.global ByteTarget
.global adjust
WordTarget:
    push rax
    pop rax
    ret
ByteTarget:
    nop
adjust:
    cmp r8w,[rip+WordTarget]
    jne fail
    cmp ah,byte ptr [rip+ByteTarget]
    jne fail
    mov r10w,0x5850
    sub r8w,r10w
    add r8w,73
    xor eax,eax
    mov ax,r8w
    ret
fail:
    mov eax,1
    ret
"""


def check_native_narrow_register(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    source = narrow_register_application()
    hosted = assemble_source(source)
    encodings = ("b4 a5", "40 b4 e0", "40 b5 a5", "41 b7 a5", "66 41 bf 5a a5", "8a 36",
                 "47 88 ac 4c 80 00 00 00", "66 47 89 ac 4c 80 00 00 00")
    if hosted[:4] != b"IVX2" or any(bytes.fromhex(encoding) not in hosted for encoding in encodings):
        raise RuntimeError("narrow-register fixture missed a canonical encoding")
    bad_sources = {name: f".entry start\nstart: {statement}\n" for name, statement in BAD_SOURCES.items()}
    for bad in bad_sources.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid narrow-register fixture")
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "registers.asm", source.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, bad.encode("ascii"))
          for number, (name, bad) in enumerate(bad_sources.items(), 5)),
    )
    app = Entry(9, 2, EntryType.FILE, "registers.ivx", OLD_EXECUTABLE)
    run = b"run /notes/registers.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "narrow-registers", image, timeout,
                                          standalone + (app,),
                                          standalone + (replace(app, data=hosted),), 2, [
        *(operation for name in bad_sources for operation in (assemble_in_guest(name, "registers.ivx", 1), before)),
        assemble_in_guest("registers.asm", "registers.ivx"),
        ready,
        assemble_in_guest("high-index.asm", "registers.ivx", 1),
        ready,
    ], [ready])

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    hosted_linked = link_objects((main_object, helper_object))
    wrong_order = encode_object(ObjectModule(bytes.fromhex("41 66 b8 49 00 c3"), 0, (), (), ()))
    require_bad_object(wrong_order, helper_object)
    modules = (
        notes,
        assembler,
        linker,
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", wrong_order)
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    run_linked = b"run /notes/linked.ivx"
    linked_log = run_assembly_fixture(configuration, scratch / "narrow-register-linking", image, timeout,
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
        "missing-66.ivo": "b8 49 00 c3",
        "extra-66.ivo": "66 b0 01 c3",
        "empty-rex.ivo": "40 88 c0 c3",
        "register-rex-x.ivo": "42 88 c0 c3",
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
    rejection_log = run_assembly_fixture(configuration, scratch / "narrow-register-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-narrow-register.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS byte and word guest registers match hosted IVX2 and IVXO, retain prior output, "
          "and run after cold boot", flush=True)
