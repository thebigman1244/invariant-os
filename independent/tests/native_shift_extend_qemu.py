"""Verify guest shift and extending-move assembly, linking, and execution."""

from dataclasses import replace
import struct

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, recover_volume
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.linker import link_objects
from language.objectfile import ObjectModule, decode_object, encode_object
from native_memory_alu_qemu import require_bad_object
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture
from run_qemu import ROOT


CODE_ADDRESS = 0x40000000
IVX1_HEADER_BYTES = 16
SHIFT_PREFIX = bytes.fromhex("c0 25")


def shift_extend_application():
    console = (ROOT / "userland/console.inc").read_text(encoding="ascii")
    status = console.index(".Lconsole_status_digit:\n")
    digit = console[status:console.index("    lea edi,", status)]
    start = console.index("    movzx edi, byte ptr [r9]\n", console.index(".Lconsole_file_byte:\n"))
    cat_byte = console[start:console.index("    cmp edi, 32\n", start)]
    start = console.index("    movsxd rsi, dword ptr [rdx + r12 * 4]\n")
    usage = console[start:console.index("    jmp .Lconsole_report\n", start)]
    return """.ivx2 2
.entry .Lstart
.equ Slot, 128
.Lstart:
    mov r15,rdi
    mov al,0x81
    sal al,1
    jnc .Lfail
    cmp al,2
    jne .Lfail
    mov r8d,0x80000000
    shl r8d,1
    jnc .Lfail
    jnz .Lfail
    mov r10w,0x8001
    mov ecx,1
    shr r10w,cl
    jnc .Lfail
    cmp r10w,0x4000
    jne .Lfail
    mov r11,0x8000000000000000
    sar r11,63
    cmp r11,-1
    jne .Lfail
    shr r11,255
    cmp r11,1
    jne .Lfail
    mov eax,1
    cmp eax,2
    shl eax,0
    jnc .Lfail
    cmp eax,1
    jne .Lfail

    mov rbx,0xb379
    mov ecx,12
    call .Lconsole_status_digit
    cmp eax,11
    jne .Lfail
    mov rbx,0x40004000
    mov byte ptr [rbx],0x80
    mov r9,rbx
    mov ecx,1
    call .Lcat_byte
    cmp edi,128
    jne .Lfail
    cmp ecx,0
    jne .Lfail
    lea r8,[rbx+1]
    cmp r9,r8
    jne .Lfail
    lea rdx,[rbx+32]
    mov r12,1
    mov dword ptr [rdx+r12*4],-12
    call .Lusage_offset
    lea r8,[rdx-12]
    cmp rsi,r8
    jne .Lfail

    mov r12b,0xfe
    movzx r8w,r12b
    cmp r8w,254
    jne .Lfail
    movsx r9w,r12b
    cmp r9w,-2
    jne .Lfail
    mov ah,0xfe
    movzx ecx,ah
    cmp ecx,254
    jne .Lfail
    movsx edx,ah
    cmp edx,-2
    jne .Lfail
    mov r13w,0x8123
    movzx r10d,r13w
    cmp r10d,0x8123
    jne .Lfail
    movsx r14d,r13w
    cmp r14d,0xffff8123
    jne .Lfail
    movsx r11,r13w
    cmp r11,-32477
    jne .Lfail
    movsxd r8,r14d
    cmp r8,r11
    jne .Lfail

    lea r12,[rbx+4096]
    mov r9,1
    mov dword ptr [r12+r9*2+Slot],0x5aa58081
    shl byte ptr [r12+r9*2+Slot],1
    cmp dword ptr [r12+r9*2+Slot],0x5aa58002
    jne .Lfail
    mov ecx,4
    sar word ptr [r12+r9*2+Slot],cl
    cmp dword ptr [r12+r9*2+Slot],0x5aa5f800
    jne .Lfail
    mov dword ptr [r12+256],0x80000000
    sar dword ptr [r12+256],31
    cmp dword ptr [r12+256],-1
    jne .Lfail
    mov qword ptr [r12+264],-1
    shr qword ptr [r12+264],63
    cmp qword ptr [r12+264],1
    jne .Lfail
    mov dword ptr [r12+352],0x80000001
    movsxd r10,[r12+352]
    cmp r10,-2147483647
    jne .Lfail

    movzx r8d,byte ptr [rip+.LMarker]
    cmp r8d,0x90
    jne .Lfail
    movsx r9,byte ptr [rip+.LMarker]
    cmp r9,-112
    jne .Lfail
    movzx r10,word ptr [rip+.LMarker]
    cmp r10,0xc390
    jne .Lfail
    movsx r11,word ptr [rip+.LMarker]
    cmp r11,-15472
    jne .Lfail
    movsxd r10,dword ptr [rip+.LDword]
    cmp r10,-72
    jne .Lfail
    test r15,r15
    jz .Ldone
    mov rdi,r15
    xor esi,esi
    mov eax,9
    int 0x80
    cmp eax,87
    jne .Lfail
    shl byte ptr [rip+.LMarker],2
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

    shr word ptr [rip+.LMarker],cl
    sar dword ptr [rip+.LDword],1
    shl qword ptr [rip+.LDword],255
    ud2

""" + digit + "    ret\n.Lcat_byte:\n" + cat_byte + "    ret\n.Lusage_offset:\n" + usage + """    ret
.LDword:
    mov eax,0x00ffffff
    ret
.LMarker:
    nop
    ret
"""


BAD_SOURCES = {
    "count.asm": "shl eax,256",
    "width.asm": "movsx ax,word ptr [r12]",
    "high-byte.asm": "movzx r8d,ah",
}

MAIN_SOURCE = """.entry start
.extern Remote
.extern Adjust
start:
    movzx r10d,byte ptr [rip+Remote]
    cmp r10d,0x90
    jne fail
    movsx r11,byte ptr [rip+Remote]
    cmp r11,-112
    jne fail
    movsxd r13,dword ptr [rip+Remote]
    mov r14,0xffffffffc390c390
    cmp r13,r14
    jne fail
    mov eax,9
    shl eax,3
    cmp eax,72
    jne fail
    call Adjust
    mov edi,eax
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2

    shl byte ptr [rip+Remote],2
    ud2
"""

HELPER_SOURCE = """.global Remote
.global Adjust
Remote:
    nop
    ret
    nop
    ret
Adjust:
    mov r8w,0x9000
    mov ecx,8
    shr r8w,cl
    movzx eax,r8w
    sar eax,1
    add eax,1
    ret
"""


def verify_shift_relocation(main, helper, linked, *, reverse=False):
    start = main.code.index(SHIFT_PREFIX + bytes(4) + b"\x02")
    offset = start + len(SHIFT_PREFIX)
    base = len(helper.code) if reverse else 0
    helper_base = 0 if reverse else len(main.code)
    end = base + offset + 5
    body = linked[IVX1_HEADER_BYTES:]
    displacement, = struct.unpack_from("<i", body, base + offset)
    if ((offset, "Remote") not in main.relocations or body[base + start:base + offset] != SHIFT_PREFIX
            or body[end - 1] != 2 or end + displacement != helper_base + dict(helper.exports)["Remote"]):
        raise RuntimeError("RIP-relative shift did not place its displacement before the count")
    return offset


def check_native_shift_extend(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    source = shift_extend_application()
    hosted = assemble_source(source)
    encodings = ("d0 e0", "41 d1 e0", "66 41 d3 ea", "49 c1 fb 3f", "49 c1 eb ff",
                 "66 45 0f b6 c4", "66 45 0f be cc", "0f b6 cc", "0f be d4", "4d 63 c6")
    if (hosted[:4] != b"IVX2" or hosted[-2:] != b"\x90\xc3"
            or any(bytes.fromhex(encoding) not in hosted for encoding in encodings)):
        raise RuntimeError("shift/extend fixture missed a canonical encoding or final marker")
    bad_sources = {name: f".entry start\nstart: {statement}\n" for name, statement in BAD_SOURCES.items()}
    for bad in bad_sources.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid shift/extend fixture")
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "shift.asm", source.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, bad.encode("ascii"))
          for number, (name, bad) in enumerate(bad_sources.items(), 5)),
        Entry(8, 1, EntryType.FILE, "write.txt", b"W"),
    )
    app_slot = Entry(9, 2, EntryType.FILE, "shift.ivx", OLD_EXECUTABLE)
    run = b"run /notes/shift.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "shift-extend", image, timeout,
                                          standalone + (app_slot,),
                                          standalone + (replace(app_slot, data=hosted),), 2, [
        *(operation for name in bad_sources for operation in (assemble_in_guest(name, "shift.ivx", 1), before)),
        assemble_in_guest("shift.asm", "shift.ivx"),
        ready,
        (run + b" write.txt", exit_status(0x010e)),
        assemble_in_guest("count.asm", "shift.ivx", 1),
        ready,
    ], [ready])
    address = f" cr2=0x{CODE_ADDRESS + len(hosted) - 2:016x}".encode("ascii")
    fault = b"vector=0x000000000000000e error=0x0000000000000007 "
    if not any(fault in line and address in line for line in standalone_log.splitlines()):
        raise RuntimeError("RIP-relative shift did not fault at its protected symbol")

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    main = decode_object(main_object)
    helper = decode_object(helper_object)
    forward = link_objects((main_object, helper_object))
    reverse = link_objects((helper_object, main_object))
    offset = verify_shift_relocation(main, helper, forward)
    noncanonical = bytearray(main.code)
    noncanonical[offset + 4] = 1  # Count one requires D0 rather than C0.
    noncanonical = encode_object(replace(main, code=bytes(noncanonical)))
    require_bad_object(noncanonical, helper_object)
    modules = (
        notes,
        assembler,
        linker,
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", noncanonical)
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    assembled = modules + (replace(main_slot, data=main_object), helper_slot)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    reverse_link = b"run linker.ivx /notes/helper.ivo /notes/linked.ivx /notes/main.ivo"
    run_linked = b"run /notes/linked.ivx"
    link_scratch = scratch / "shift-extend-linking"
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
    active, latest = recover_volume(older)
    footer = active.offset + EXPANDED_SLOT_SIZE
    older[footer:footer + 8] = bytes(8)
    prior, snapshot = recover_volume(older)
    if prior.generation != 4 or snapshot != Snapshot(assembled + (replace(linked_slot, data=forward),),
                                                    10, expanded=True):
        raise RuntimeError("forward shift/extend link did not retain the hosted bytes")
    verify_shift_relocation(main, helper, snapshot.lookup("/notes/linked.ivx").data)
    verify_shift_relocation(main, helper, latest.lookup("/notes/linked.ivx").data, reverse=True)

    invalid_encodings = {
        "word.ivo": "66 0f bf c0 c3",
        "sxd.ivo": "63 c0 c3",
        "rex.ivo": "44 d1 e0 c3",
        "truncated.ivo": "c0 e0",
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
    rejection_log = run_assembly_fixture(configuration, scratch / "shift-extend-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-shift-extend.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS shifts and extending moves match hosted bytes, preserve RX and prior output, "
          "and run after cold boot", flush=True)
