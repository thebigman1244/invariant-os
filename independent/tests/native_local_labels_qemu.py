"""Verify guest local labels, INC/DEC, and flag branches through cold boot."""

from dataclasses import replace

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, recover_volume
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.linker import link_objects
from language.objectfile import ObjectModule, encode_object
from native_memory_alu_qemu import require_bad_object
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture
from run_qemu import ROOT


CODE_ADDRESS = 0x40000000


def local_application():
    console = (ROOT / "userland/console.inc").read_text(encoding="ascii")
    names = ("CONSOLE_PATH_CAPACITY", "CONSOLE_LINE_CAPACITY")
    definitions = [next(line for line in console.splitlines() if line.startswith(f".equ {name},")) for name in names]
    start = console.index(".Lconsole_classify:\n")
    append_end = console.index("    movzx edi, al\n", start)
    overflow = console.index(".Lconsole_overflow:\n", append_end)
    return_start = console.index(".Lconsole_return:\n", overflow)
    classify = console[start:append_end]
    overflow_and_erase = console[overflow:return_start]
    return "\n".join((".ivx2 1", *definitions, """
.entry .Lstart
.Lstart:
    xor eax,eax
    cmp eax,1
    mov al,0x7f
    inc al
    jnc .Lfail
    js .L1negative
    jmp .Lfail
.L1negative:
    jp .Lfail
    jpo .L_odd
    jmp .Lfail
.L_odd:
    cmp al,0x80
    jne .Lfail
    mov al,1
    cmp al,1
    dec al
    jc .Lfail
    jns .Lnonnegative
    jmp .Lfail
.Lnonnegative:
    jnp .Lfail
    jpe .Leven
    jmp .Lfail
.Leven:
    mov ah,0xff
    inc ah
    cmp ah,0
    jne .Lfail
    dec ah
    cmp ah,0xff
    jne .Lfail

    mov r10w,0xffff
    inc r10w
    cmp r10w,0
    jne .Lfail
    dec r10w
    cmp r10w,0xffff
    jne .Lfail
    mov r11d,0xffffffff
    inc r11d
    cmp r11d,0
    jne .Lfail
    dec r11d
    cmp r11d,0xffffffff
    jne .Lfail
    mov r13,-1
    inc r13
    cmp r13,0
    jne .Lfail
    dec r13
    cmp r13,-1
    jne .Lfail

    mov r12,0x40004000
    mov r9,1
    mov dword ptr [r12+r9*2+128],0x5a5aff7f
    xor eax,eax
    cmp eax,1
    inc byte ptr [r12+r9*2+128]
    jnc .Lfail
    jns .Lfail
    jp .Lfail
    cmp dword ptr [r12+r9*2+128],0x5a5aff80
    jne .Lfail
    dec byte ptr [r12+r9*2+128]
    cmp dword ptr [r12+r9*2+128],0x5a5aff7f
    jne .Lfail
    mov dword ptr [r12+r9*2+128],0x5a5a8000
    cmp eax,eax
    dec word ptr [r12+r9*2+128]
    jc .Lfail
    js .Lfail
    jpo .Lfail
    cmp dword ptr [r12+r9*2+128],0x5a5a7fff
    jne .Lfail
    inc word ptr [r12+r9*2+128]
    cmp dword ptr [r12+r9*2+128],0x5a5a8000
    jne .Lfail
    mov dword ptr [r12+144],-1
    inc dword ptr [r12+144]
    cmp dword ptr [r12+144],0
    jne .Lfail
    dec dword ptr [r12+144]
    cmp dword ptr [r12+144],-1
    jne .Lfail
    mov qword ptr [r12+152],-1
    inc qword ptr [r12+152]
    cmp qword ptr [r12+152],0
    jne .Lfail
    dec qword ptr [r12+152]
    cmp qword ptr [r12+152],-1
    jne .Lfail

    lea r15,[r12+32]
    mov dword ptr [r15],0xcafebabe
    xor r14d,r14d
    xor ebp,ebp
    mov al,65
    call .Lconsole_classify
    cmp r14d,1
    jne .Lfail
    cmp dword ptr [r15],0xcafeba41
    jne .Lfail
    mov al,8
    call .Lconsole_classify
    cmp r14d,0
    jne .Lfail
    call .Lconsole_classify
    cmp r14d,0
    jne .Lfail
    mov r14d,CONSOLE_LINE_CAPACITY
    mov al,66
    call .Lconsole_classify
    cmp ebp,1
    jne .Lfail
    cmp r14d,CONSOLE_LINE_CAPACITY
    jne .Lfail
    mov r14d,1
    mov al,8
    call .Lconsole_classify
    cmp r14d,1
    jne .Lfail

    lea r10,[rip+.LMarker]
    cmp byte ptr [r10],0x90
    jne .Lfail
    cmp byte ptr [rip+.LMarker],0x90
    jne .Lfail
    test rdi,rdi
    jz .Ldone
    mov eax,9
    xor esi,esi
    int 0x80
    cmp eax,87
    jne .Lfail
    inc byte ptr [rip+.LMarker]
    jmp .Lfail
.Ldone:
    mov edi,73
    jmp .Lexit
.Lfail:
    mov edi,1
.Lexit:
    mov eax,1
    int 0x80
    ud2

    dec byte ptr [rip+.LMarker]
    inc word ptr [rip+.LMarker]
    dec word ptr [rip+.LMarker]
    inc dword ptr [rip+.LMarker]
    dec dword ptr [rip+.LMarker]
    inc qword ptr [rip+.LMarker]
    dec qword ptr [rip+.LMarker]
    ud2
""".strip(), classify.rstrip(), "    ret", overflow_and_erase.rstrip(), """
.Lconsole_read:
    ret
.Lconsole_return:
    ret
.Lconsole_submit:
    ret
console_erase:
    ret
console_puts:
    ret
.LMarker:
    nop
    ret
""".lstrip()))


BAD_SOURCES = {
    "lower.asm": ".entry .lstart\n.lstart: nop\n",
    "constant.asm": ".equ .Lhidden, 1\n.entry .Lstart\n.Lstart: mov eax,0\n",
    "size.asm": ".entry .Lstart\n.Lstart: inc [r12]\n",
}

MAIN_SOURCE = """.entry .Lstart
.extern Adjust
.extern Marker
.Lseed:
    nop
.Lstart:
    cmp byte ptr [rip+.Lseed],0x90
    jne .Lfail
    cmp byte ptr [rip+Marker],0xc3
    jne .Lfail
    mov r10w,71
    inc r10w
    call Adjust
    cmp eax,73
    jne .Lfail
    mov edi,eax
    jmp .Lexit
.Lfail:
    mov edi,1
.Lexit:
    mov eax,1
    int 0x80
    ud2
"""

HELPER_SOURCE = """.global Adjust
.global Marker
Adjust:
    call .Lplus
    jns .Lreturn
    mov eax,1
.Lreturn:
    ret
.Lplus:
    inc r10w
    mov eax,0
    mov ax,r10w
    ret
Marker:
    ret
"""


def check_native_local_labels(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    source = local_application()
    hosted = assemble_source(source)
    encodings = ("fe c0", "fe c8", "66 41 ff c2", "41 ff c3", "49 ff c5", "43 fe 84 4c 80 00 00 00",
                 "66 43 ff 8c 4c 80 00 00 00", "0f 88", "0f 89", "0f 8a", "0f 8b")
    if (hosted[:4] != b"IVX2" or hosted[-2:] != b"\x90\xc3"
            or any(bytes.fromhex(encoding) not in hosted for encoding in encodings)):
        raise RuntimeError("local-label fixture missed an INC/DEC or condition encoding")
    for bad in BAD_SOURCES.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid local-label fixture")
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "local.asm", source.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, bad.encode("ascii"))
          for number, (name, bad) in enumerate(BAD_SOURCES.items(), 5)),
        Entry(8, 1, EntryType.FILE, "write.txt", b"W"),
    )
    app_slot = Entry(9, 2, EntryType.FILE, "local.ivx", OLD_EXECUTABLE)
    run = b"run /notes/local.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "local-labels", image, timeout,
                                          standalone + (app_slot,),
                                          standalone + (replace(app_slot, data=hosted),), 2, [
        *(operation for name in BAD_SOURCES for operation in (assemble_in_guest(name, "local.ivx", 1), before)),
        assemble_in_guest("local.asm", "local.ivx"),
        ready,
        (run + b" write.txt", exit_status(0x010e)),
        assemble_in_guest("size.asm", "local.ivx", 1),
        ready,
    ], [ready])
    address = f" cr2=0x{CODE_ADDRESS + len(hosted) - 2:016x}".encode("ascii")
    fault = b"vector=0x000000000000000e error=0x0000000000000007 "
    if not any(fault in line and address in line for line in standalone_log.splitlines()):
        raise RuntimeError("RIP INC did not fault at its protected local target")

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    forward = link_objects((main_object, helper_object))
    reverse = link_objects((helper_object, main_object))
    bad_extension = bytearray(main_object)
    marker = bad_extension.index(bytes.fromhex("66 41 ff c2"))
    bad_extension[marker + 3] |= 0x10  # FF /2 is not an INC/DEC encoding.
    require_bad_object(bytes(bad_extension), helper_object)
    modules = (
        notes,
        assembler,
        linker,
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", bytes(bad_extension))
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    assembled = modules + (replace(main_slot, data=main_object), helper_slot)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    reverse_link = b"run linker.ivx /notes/helper.ivo /notes/linked.ivx /notes/main.ivo"
    run_linked = b"run /notes/linked.ivx"
    link_scratch = scratch / "local-label-linking"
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
        raise RuntimeError("forward local-label link did not retain the hosted bytes")

    invalid_encodings = {
        "prefix.ivo": "66 fe c0 c3",
        "rex.ivo": "44 ff c0 c3",
        "truncated.ivo": "ff 05 00 00",
        "target.ivo": "fe 05 fb ff ff ff c3",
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
    rejection_log = run_assembly_fixture(configuration, scratch / "local-label-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-local-labels.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS local labels and INC/DEC match hosted bytes, preserve carry and prior output, "
          "and run after cold boot", flush=True)
