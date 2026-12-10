"""Verify RIP-relative memory immediates, including linked displacement bases."""

from dataclasses import replace
import struct

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, recover_volume
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.objectfile import ObjectModule, decode_object, encode_object
from language.linker import link_objects
from native_memory_alu_qemu import require_bad_object
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture


CODE_ADDRESS = 0x40000000
IVX1_HEADER_BYTES = 16


def rip_immediate_application():
    cases = (("byte", "Earlier", "0x89"), ("word", "Later", "0x1234"),
             ("dword", "Earlier", "0x12345678"), ("qword", "Later", "-0x1234567"))
    writes = "".join(f"    {op} {width} ptr [rip+{label}],{value}\n"
                     for width, label, value in cases for op in ("mov", "add", "or", "and", "sub", "xor"))
    return """.ivx2 1
.entry start
Earlier:
    mov rax,-1
    ret
start:
    cmp byte ptr [rip+Earlier],0x48
    jne fail
    test byte ptr [rip+Earlier],0x08
    jz fail
    cmp word ptr [rip+Earlier],0xb848
    jne fail
    test word ptr [rip+Earlier],0x8000
    jz fail
    cmp dword ptr [rip+Earlier],0xffffb848
    jne fail
    test dword ptr [rip+Earlier],0x80000000
    jz fail
    cmp qword ptr [rip+Earlier],-0x47b8
    jne fail
    test qword ptr [rip+Earlier],-0x80000000
    jz fail

    cmp byte ptr [rip+ByteForward],0xc3
    jne fail
    test byte ptr [rip+ByteForward],0x04
    jnz fail
    cmp word ptr [rip+ShortWord],57
    jne fail
    cmp word ptr [rip+Later],0xba48
    jne fail
    test word ptr [rip+Later],0x0200
    jz fail
    cmp dword ptr [rip+Later],0xffffba48
    jne fail
    test dword ptr [rip+Later],0x10000
    jz fail
    cmp qword ptr [rip+Later],-0x45b8
    jne fail
    test qword ptr [rip+Later],1
    jnz fail

    test rdi,rdi
    jz finish_ok
    mov eax,9
    xor esi,esi
    int 0x80
    cmp eax,87
    jne fail
    mov qword ptr [rip+Later],-1
    jmp fail
finish_ok:
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2

""" + writes + """    ud2
ByteForward:
    ret
ShortWord:
    cmp dword ptr [rax],eax
    ret
Later:
    mov rdx,-1
    ret
"""


BAD_SOURCES = {
    "width.asm": "cmp [rip+start],1",
    "undefined.asm": "test word ptr [rip+Missing],1",
    "range.asm": "mov qword ptr [rip+start],0x80000000",
}

MAIN_SOURCE = """.entry start
.extern Remote
.extern RemoteByte
ShortWord:
    cmp dword ptr [rax],eax
    ret
start:
    cmp word ptr [rip+ShortWord],57
    jne fail
    cmp byte ptr [rip+RemoteByte],0xc3
    jne fail
    test byte ptr [rip+RemoteByte],0x04
    jnz fail
    cmp word ptr [rip+Remote],0xba48
    jne fail
    test word ptr [rip+Remote],0x0200
    jz fail
    cmp dword ptr [rip+Remote],0xffffba48
    jne fail
    test dword ptr [rip+Remote],0x10000
    jz fail
    cmp qword ptr [rip+Remote],-0x45b8
    jne fail
    test qword ptr [rip+Remote],1
    jnz fail
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2

    mov byte ptr [rip+RemoteByte],0x90
    mov word ptr [rip+Remote],0x1234
    mov dword ptr [rip+Remote],0x12345678
    mov qword ptr [rip+Remote],-1
    ud2
"""

HELPER_SOURCE = """.global Remote
.global RemoteByte
Remote:
    mov rdx,-1
    ret
RemoteByte:
    ret
"""


def verify_store_relocations(main, helper, linked, *, reverse=False):
    stores = (("c6 05", "90", "RemoteByte"), ("66 c7 05", "34 12", "Remote"),
              ("c7 05", "78 56 34 12", "Remote"), ("48 c7 05", "ff ff ff ff", "Remote"))
    base = len(helper.code) if reverse else 0
    helper_base = 0 if reverse else len(main.code)
    exports = dict(helper.exports)
    body = linked[IVX1_HEADER_BYTES:]
    for prefix_hex, imm_hex, symbol in stores:
        prefix, immediate = bytes.fromhex(prefix_hex), bytes.fromhex(imm_hex)
        start = main.code.index(prefix + bytes(4) + immediate)
        offset = start + len(prefix)
        displacement, = struct.unpack_from("<i", body, base + offset)
        end = base + offset + 4 + len(immediate)
        if ((offset, symbol) not in main.relocations or body[base + start:base + offset] != prefix
                or body[end - len(immediate):end] != immediate or end + displacement != helper_base + exports[symbol]):
            raise RuntimeError(f"RIP-relative store to {symbol} did not use its complete instruction as the base")


def check_native_rip_immediate(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    source = rip_immediate_application()
    hosted = assemble_source(source)
    late_marker = bytes.fromhex("48 ba ff ff ff ff ff ff ff ff c3")
    if hosted[:4] != b"IVX2" or hosted[-len(late_marker):] != late_marker:
        raise RuntimeError("RIP immediate fixture did not place its protected instruction marker")
    bad_sources = {name: f".entry start\nstart: {statement}\n" for name, statement in BAD_SOURCES.items()}
    for bad in bad_sources.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid RIP immediate fixture")
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "rip-immediate.asm", source.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, bad.encode("ascii"))
          for number, (name, bad) in enumerate(bad_sources.items(), 5)),
        Entry(8, 1, EntryType.FILE, "write.txt", b"W"),
    )
    app_slot = Entry(9, 2, EntryType.FILE, "rip.ivx", OLD_EXECUTABLE)
    run = b"run /notes/rip.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "rip-immediate", image, timeout,
                                          standalone + (app_slot,),
                                          standalone + (replace(app_slot, data=hosted),), 2, [
        *(operation for name in bad_sources for operation in (assemble_in_guest(name, "rip.ivx", 1), before)),
        assemble_in_guest("rip-immediate.asm", "rip.ivx"),
        ready,
        (run + b" write.txt", exit_status(0x010e)),
        assemble_in_guest("range.asm", "rip.ivx", 1),
        ready,
    ], [ready])
    address = f" cr2=0x{CODE_ADDRESS + len(hosted) - len(late_marker):016x}".encode("ascii")
    fault = b"vector=0x000000000000000e error=0x0000000000000007 "
    if not any(fault in line and address in line for line in standalone_log.splitlines()):
        raise RuntimeError("RIP-relative immediate store did not fault at its protected target")

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    main = decode_object(main_object)
    helper = decode_object(helper_object)
    forward = link_objects((main_object, helper_object))
    reverse = link_objects((helper_object, main_object))
    offset, symbol = main.relocations[0]
    wrong_field = encode_object(replace(main, relocations=((offset + 1, symbol), *main.relocations[1:])))
    require_bad_object(wrong_field, helper_object)
    modules = (
        notes,
        assembler,
        linker,
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "helper.asm", (".object\n" + HELPER_SOURCE).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", wrong_field)
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    assembled = modules + (replace(main_slot, data=main_object), helper_slot)
    link = b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo"
    reverse_link = b"run linker.ivx /notes/helper.ivo /notes/linked.ivx /notes/main.ivo"
    run_linked = b"run /notes/linked.ivx"
    link_scratch = scratch / "rip-immediate-linking"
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
        raise RuntimeError("forward RIP immediate link did not retain the hosted bytes")
    verify_store_relocations(main, helper, snapshot.lookup("/notes/linked.ivx").data)
    verify_store_relocations(main, helper, latest.lookup("/notes/linked.ivx").data, reverse=True)

    invalid_encodings = {
        "prefix.ivo": "42 80 3d 00 00 00 00 c3 c3",
        "long-small.ivo": "66 81 3d 00 00 00 00 39 00 c3",
        "past-end.ivo": "80 3d ff ff ff 7f c3 c3",
    }
    invalid_objects = {name: encode_object(ObjectModule(bytes.fromhex(code), 0, (), (), ()))
                       for name, code in invalid_encodings.items()}
    nonzero = bytearray(main.code)
    nonzero[offset] = 1
    invalid_objects["placeholder.ivo"] = encode_object(replace(main, code=bytes(nonzero)))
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
    rejection_log = run_assembly_fixture(configuration, scratch / "rip-immediate-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-rip-immediate.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS RIP-relative memory immediates match hosted IVX2 and both IVXO orders, preserve RX and old output, "
          "and run after cold boot", flush=True)
