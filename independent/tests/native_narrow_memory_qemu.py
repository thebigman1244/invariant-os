"""Verify guest byte and word memory immediates through assembly and linking."""

from dataclasses import replace

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.linker import link_objects
from language.objectfile import ObjectModule, encode_object
from native_memory_alu_qemu import require_bad_object
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture
from run_qemu import ROOT


def narrow_application():
    driver = (ROOT / "kernel/virtio_blk.inc").read_text(encoding="ascii")
    names = ("VB_RING_BYTES", "VB_IO_BASE", "VB_INITIALIZED", "VB_FAILED", "VB_NEGOTIATED", "VB_CAPACITY",
             "VB_QUEUE_MASK", "VB_NEXT_USED")
    definitions = [next(line for line in driver.splitlines() if line.startswith(f".equ {name},")) for name in names]
    start = driver.index("    mov word ptr [r8], 1  # Suppress used interrupts")
    writes = driver[start:].split("\n\n", 1)[0]
    return "\n".join((".ivx2 5", *definitions, """
.equ Slot, 128
.equ AllWord, 0xffff
.equ AllByte, 0xff
.entry start
start:
    mov rbx,0x40004000
    lea r8,[rbx+128]
    mov dword ptr [r8],0x4433ffff
    mov dword ptr [rbx+VB_NEXT_USED],0x8877ffff
    mov byte ptr [r8-1],0xa7
    call configure_ring
    cmp dword ptr [r8],0x44330001
    jne fail
    cmp dword ptr [rbx+VB_NEXT_USED],0x88770000
    jne fail
    cmp byte ptr [r8-1],0xa7
    jne fail

    lea r12,[rbx+4096]
    mov r9,1
    mov dword ptr [r12+r9*2+Slot],0x5aa5ffff
    mov word ptr [r12+r9*2+Slot],AllWord
    xor word ptr [r12+r9*2+Slot],AllWord
    add word ptr [r12+r9*2+Slot],127
    add word ptr [r12+r9*2+Slot],128
    sub word ptr [r12+r9*2+Slot],129
    or word ptr [r12+r9*2+Slot],0x8000
    test word ptr [r12+r9*2+Slot],0x8000
    jz fail
    test word ptr [r12+r9*2+Slot],1
    jnz fail
    and word ptr [r12+r9*2+Slot],0x7fff
    add word ptr [r12+r9*2+Slot],-128
    add word ptr [r12+r9*2+Slot],-129
    cmp word ptr [r12+r9*2+Slot],-131
    jne fail
    sub word ptr [r12+r9*2+Slot],-129
    sub word ptr [r12+r9*2+Slot],-128
    cmp dword ptr [r12+r9*2+Slot],0x5aa5007e
    jne fail

    lea r13,[r12+256]
    mov dword ptr [r13],0x112233ff
    mov byte ptr [r13-1],0xa7
    mov byte ptr [r13],AllByte
    xor byte ptr [r13],AllByte
    add byte ptr [r13],AllByte
    sub byte ptr [r13],-128
    cmp byte ptr [r13],127
    jne fail
    or byte ptr [r13],128
    test byte ptr [r13],128
    jz fail
    and byte ptr [r13],0x7e
    cmp byte ptr [r13],126
    jne fail
    cmp byte ptr [r13-1],0xa7
    jne fail
    cmp dword ptr [r13],0x1122337e
    jne fail
    mov edi,73
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int 0x80
    ud2

configure_ring:
""".strip(), writes, "    ret\n"))


BAD_SOURCES = {
    "register.asm": "mov word ptr [r12],al",
    "rip.asm": "mov byte ptr [rip+start+1],1",
    "byte-range.asm": "add byte ptr [r12],256",
    "word-range.asm": "test word ptr [r12],-32769",
}

MAIN_SOURCE = """.equ Slot, 128
.entry start
.extern adjust
start:
    mov r12,0x40004000
    mov r9,1
    mov dword ptr [r12+r9*2+Slot],0x5aa5ffff
    mov word ptr [r12+r9*2+Slot],70
    call adjust
    mov edi,eax
    mov eax,1
    int 0x80
    ud2
"""

HELPER_SOURCE = """.equ Slot, 128
.global adjust
adjust:
    add byte ptr [r12+r9*2+Slot],2
    add word ptr [r12+r9*2+Slot],1
    cmp word ptr [r12+r9*2+Slot],73
    jne fail
    test byte ptr [r12+r9*2+Slot],1
    jz fail
    cmp dword ptr [r12+r9*2+Slot],0x5aa50049
    jne fail
    mov eax,73
    ret
fail:
    mov eax,1
    ret
"""


def check_native_narrow_memory(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    linker = Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"])
    source = narrow_application()
    hosted = assemble_source(source)
    encodings = ("66 43 c7 84 4c 80 00 00 00 ff ff", "66 43 83 84 4c 80 00 00 00 7f",
                 "66 43 81 84 4c 80 00 00 00 80 00", "66 43 f7 84 4c 80 00 00 00 01 00",
                 "66 43 83 84 4c 80 00 00 00 80", "66 43 81 84 4c 80 00 00 00 7f ff",
                 "41 c6 45 00 ff", "41 80 45 00 ff", "41 f6 45 00 80")
    if hosted[:4] != b"IVX2" or any(bytes.fromhex(encoding) not in hosted for encoding in encodings):
        raise RuntimeError("narrow-memory fixture missed a canonical encoding")
    bad_sources = {name: f".entry start\nstart: {statement}\n" for name, statement in BAD_SOURCES.items()}
    for bad in bad_sources.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid narrow-memory fixture")
    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "narrow.asm", source.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, bad.encode("ascii"))
          for number, (name, bad) in enumerate(bad_sources.items(), 5)),
    )
    app = Entry(9, 2, EntryType.FILE, "narrow.ivx", OLD_EXECUTABLE)
    run = b"run /notes/narrow.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    standalone_log = run_assembly_fixture(configuration, scratch / "narrow-memory", image, timeout,
                                          standalone + (app,),
                                          standalone + (replace(app, data=hosted),), 2, [
        *(operation for name in bad_sources for operation in (assemble_in_guest(name, "narrow.ivx", 1), before)),
        assemble_in_guest("narrow.asm", "narrow.ivx"),
        ready,
        assemble_in_guest("rip.asm", "narrow.ivx", 1),
        ready,
    ], [ready])

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    hosted_linked = link_objects((main_object, helper_object))
    invalid_extension = bytearray(main_object)
    marker = invalid_extension.index(bytes.fromhex("66 43 c7 84 4c 80 00 00 00 46 00"))
    invalid_extension[marker + 3] |= 8  # Word C7 also requires extension /0.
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
    linked_log = run_assembly_fixture(configuration, scratch / "narrow-linking", image, timeout,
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
        "prefix.ivo": "66 c6 00 01 c3",
        "truncated.ivo": "66 c7 00 49",
        "long-small.ivo": "66 81 00 7f 00 c3",
        "rip.ivo": "41 f6 05 00 00 00 00 01 c3",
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
    rejection_log = run_assembly_fixture(configuration, scratch / "narrow-rejections", image, timeout,
                                         negatives, negatives, 1, [*reject, (run_linked, exit_status(17))],
                                         [(run_linked, exit_status(17))])

    if evidence:
        (evidence / "native-assembler-narrow-memory.txt").write_bytes(standalone_log + linked_log + rejection_log)
    print("PASS byte and word memory immediates match hosted IVX2 and IVXO, retain prior output, "
          "and run after cold boot", flush=True)
