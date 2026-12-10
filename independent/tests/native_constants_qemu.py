"""Verify native assembler constants and durable IVX/IVXO output in QEMU."""

from dataclasses import replace

from directory_volume import Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from language.assembler import AssemblyError, assemble_object, assemble_source
from language.linker import link_objects
from native_memory_qemu import assemble_in_guest, build_guest_assembly_tools, run_assembly_fixture
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


CONSTANT_LIMIT = 56
LONG_NAME = "Result_" + "x" * 56
DEFINITIONS = (
    ("Page", "0x1000"),
    ("Data", "0x40004000"),
    ("Buffer", "Data + Page"),
    ("Pointer", "Buffer + 128"),
    ("OtherBase", "Pointer + 128"),
    ("Slot", "0x80 - 2"),
    ("slot", "Slot + 2"),
    ("Below", "-0x80"),
    ("Index", "1"),
    ("ExitCall", "1"),
    ("Vector", "0x40 + 64"),
    ("ReadByte", "9"),
    ("Denied", "-13"),
    ("Minimum", "-0x8000000000000000"),
    ("Maximum", "0x7fffffffffffffff"),
    ("Zero", "Minimum + Maximum + 1"),
    ("Result", "Maximum - Maximum + 80 - 7"),
)


def constants_application():
    console = (ROOT / "userland/console.inc").read_text(encoding="ascii")
    close_definition = next(line for line in console.splitlines() if line.startswith(".equ CONSOLE_CLOSE,"))
    close_body = console[console.index("\nconsole_file_close:\n") + 1:].split("\n\n", 1)[0]
    prefix = "".join(f".equ {name}, {value}\n" for name, value in DEFINITIONS)
    prefix += close_definition + "\n"
    previous = "Result"
    for index in range(CONSTANT_LIMIT - len(DEFINITIONS) - 2):
        name = f"Pass{index}"
        prefix += f".equ {name}, {previous} + 1 - 1\n"
        previous = name
    prefix += f".equ {LONG_NAME}, {previous}\n"
    return ".ivx2 2\n" + prefix + f""".entry start
start:
    mov r12,Buffer
    mov r9,Index
    mov r8d,{LONG_NAME}
    mov dword ptr [r12+r9*2+Slot],r8d
    lea r13,[r12+r9*2+Slot]
    mov rdx,Pointer
    cmp r13,rdx
    jne fail
    mov r10,OtherBase
    mov r11d,dword ptr [r10-slot]
    cmp r11d,[r10+Below]
    jne fail
    cmp r11d,r8d
    jne fail
    mov rax,Minimum
    mov rcx,Zero
    cmp rax,rcx
    jge fail

    mov rbx,rdi
    xor esi,esi
    mov eax,ReadByte
    int Vector
    mov rcx,0x2e
    cmp rax,rcx
    jne fail
    call console_file_close
    cmp rax,rcx
    jne fail
    mov rdi,rbx
    xor esi,esi
    mov eax,ReadByte
    int Vector
    mov rcx,Denied
    cmp rax,rcx
    jne fail
    mov edi,r11d
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,ExitCall
    int Vector
    ud2
{close_body}
"""


BAD_SOURCES = {
    "duplicate.asm": ".equ Value, 73\n.equ Value, 74\n.entry start\nstart: mov edi,Value\n",
    "undefined.asm": ".equ Value, Missing + 1\n.entry start\nstart: mov edi,Value\n",
    "overflow.asm": ".equ Value, 0x7fffffffffffffff + 1 - 1\n.entry start\nstart: mov rax,Value\n",
    "displacement.asm": ".equ Far, 0x80000000\n.entry start\nstart: mov eax,[r12+Far]\n",
}

MAIN_SOURCE = """.equ Data, 0x40004000
.equ Slot, 0x80
.equ Delta, 60 + 10
.equ ExitCall, 1
.equ Vector, 0x40 + 64
.entry start
.extern adjust
start:
    mov r12,Data
    mov r9d,Delta
    mov dword ptr [r12+Slot],r9d
    call adjust
    mov edi,eax
    mov eax,ExitCall
    int Vector
    ud2
"""

HELPER_SOURCE = """.equ Slot, 0x80
.equ Delta, 3
.global adjust
adjust:
    mov eax,dword ptr [r12+Slot]
    mov r9d,Delta
    add eax,r9d
    ret
"""


def expression_application():
    handles = (ROOT / "fs/handles.inc").read_text(encoding="ascii").splitlines()
    names = ("VFS_HANDLE_TABLE", "VFS_HANDLE_COUNT", "VFS_HANDLE_STRIDE", "VFS_PATH_BUFFER")
    vfs = [next(line for line in handles if line.startswith(f".equ {name},")) for name in names]
    table, count, stride = (int(line.split(",", 1)[1].strip(), 0) for line in vfs[:3])
    keyboard = (ROOT / "kernel/keyboard.inc").read_text(encoding="ascii").splitlines()
    mask = next(line for line in keyboard if line.startswith(".equ KBD_OUTPUT_ERROR,"))
    checks = (
        ("VFS_PATH_BUFFER", table + count * stride),
        ("KBD_OUTPUT_ERROR", 0xc0),
        ("Depth", 12),
        ("Product", 23),
        ("Quotient", -6),
        ("SignedShift", -5),
        ("Precedence", 5),
        ("Associative", 24),
        ("Minimum", -(1 << 63)),
        ("HighShift", 0),
    )
    check_assembly = "".join(f"    mov rax,{name}\n    mov rcx,{expected}\n    cmp rax,rcx\n    jne fail\n"
                             for name, expected in checks)
    return "\n".join((".ivx2 1", *vfs, mask, f".equ Depth, {'(' * 8}3 << 2{')' * 8}", """
.equ Product, 3 + 4 * 5
.equ Quotient, (-37) / 6
.equ SignedShift, (-33) >> 3
.equ Precedence, 1 | 7 & 3 << 1 + 1
.equ Associative, 96 / 4 * 2 >> 2 << 1
.equ Minimum, (-1) << 63
.equ HighShift, 0x7fffffffffffffff >> 63
.equ Status, Product + Depth + Associative - Quotient - SignedShift + Precedence - (1 << 1)
.equ Vector, (1 << 7) | 0
.entry start
start:
""".strip(), check_assembly.rstrip(), """
    mov edi,Status
    jmp finish
fail:
    mov edi,1
finish:
    mov eax,1
    int Vector
    ud2
""".lstrip("\n")))


BAD_EXPRESSIONS = {
    "depth.asm": "(" * 9 + "1" + ")" * 9,
    "divide-zero.asm": "7 / (2 - 2)",
    "divide-overflow.asm": "(-0x8000000000000000) / (-1)",
    "shift-count.asm": "1 << (8 * 8)",
    "shift-overflow.asm": "(1 << 62) << 1",
}


def check_expression_constants(configuration, scratch, image, assembler, timeout):
    scratch.mkdir()
    application = expression_application()
    hosted = assemble_source(application)
    bad_sources = {name: f".equ Bad, {expression}\n.entry start\nstart: mov rax,Bad\n"
                   for name, expression in BAD_EXPRESSIONS.items()}
    for source in bad_sources.values():
        try:
            assemble_source(source)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid expression fixture")

    inputs = (
        replace(assembler, object_id=2),
        Entry(3, 1, EntryType.FILE, "expressions.asm", application.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
          for number, (name, source) in enumerate(bad_sources.items(), 4)),
    )
    result = Entry(9, 1, EntryType.FILE, "expressions.ivx", OLD_EXECUTABLE)
    initial = create_volume(Snapshot(inputs + (result,), 10, expanded=True), expanded=True)
    args = command(configuration, image, scratch, data_fixture=initial, no_vga=True, export_volume=True)
    target = b" /expressions.ivx"
    run = b"run /expressions.ivx"
    before = (run, exit_status(17))
    ready = (run, exit_status(73))
    failed = [(b"run assembler.ivx " + name.encode("ascii") + target, exit_status(1)) for name in bad_sources]
    warm = installed_session(args, [
        (b"grant /", b"Write scope: /"),
        *(operation for failure in failed for operation in (failure, before)),
        (b"run assembler.ivx expressions.asm" + target, exit_status(0)),
        ready,
        failed[-1],
        ready,
    ], timeout, status=EXPORT_EXIT_STATUS)
    saved = (scratch / "data.raw").read_bytes()
    active, actual = recover_volume(saved)
    expected = Snapshot(inputs + (replace(result, data=hosted),), 10, expanded=True)
    if active.generation != 2 or actual != expected:
        raise RuntimeError("constant expressions did not publish the exact hosted image once")

    cold = scratch / "cold"
    cold.mkdir()
    args = command(configuration, image, cold, data_fixture=saved, data_readonly=True,
                   no_vga=True, export_volume=True)
    reboot = installed_session(args, [ready], timeout, status=EXPORT_EXIT_STATUS)
    if (cold / "data.raw").read_bytes() != saved:
        raise RuntimeError("read-only boot changed the constant-expression volume")
    return warm + reboot


def check_native_constants(configuration, scratch, image, clang, timeout, evidence):
    tools = build_guest_assembly_tools(scratch, clang, timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    assembler = Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"])
    application = constants_application()
    hosted = assemble_source(application)
    if hosted[:4] != b"IVX2" or len(LONG_NAME) != 63 or application.count(".equ ") != CONSTANT_LIMIT:
        raise RuntimeError("constants fixture must use IVX2 and reach the name and definition limits")
    for bad in BAD_SOURCES.values():
        try:
            assemble_source(bad)
        except AssemblyError:
            continue
        raise RuntimeError("hosted assembler accepted an invalid constant fixture")

    standalone = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "constants.asm", application.encode("ascii")),
        *(Entry(number, 1, EntryType.FILE, name, source.encode("ascii"))
          for number, (name, source) in enumerate(BAD_SOURCES.items(), 5)),
    )
    result = Entry(9, 2, EntryType.FILE, "constants.ivx", OLD_EXECUTABLE)
    run = b"run /notes/constants.ivx"
    ready = (run + b" constants.asm", exit_status(73))
    before = (run, exit_status(17))
    rejected = [command for name in BAD_SOURCES
                for command in (assemble_in_guest(name, "constants.ivx", 1), before)]
    standalone_log = run_assembly_fixture(configuration, scratch / "named-constants", image, timeout,
                                          standalone + (result,),
                                          standalone + (replace(result, data=hosted),), 2, [
        *rejected,
        assemble_in_guest("constants.asm", "constants.ivx"),
        ready,
        assemble_in_guest("displacement.asm", "constants.ivx", 1),
        ready,
    ], [ready])

    main_object = assemble_object(MAIN_SOURCE)
    helper_object = assemble_object(HELPER_SOURCE)
    linked = link_objects((main_object, helper_object))
    old_main = assemble_object(".entry start\nstart: mov edi,17\nmov eax,1\nint 0x80\nud2\n")
    too_many = "".join(f".equ C{index}, {index}\n" for index in range(CONSTANT_LIMIT + 1))
    too_many += f".entry start\nstart: mov eax,C{CONSTANT_LIMIT}\nret\n"
    modules = (
        notes,
        assembler,
        Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"]),
        Entry(5, 1, EntryType.FILE, "main.asm", (".object\n" + MAIN_SOURCE).encode("ascii")),
        Entry(6, 1, EntryType.FILE, "too-many.asm", (".object\n" + too_many).encode("ascii")),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", old_main)
    helper_slot = Entry(8, 2, EntryType.FILE, "helper.ivo", helper_object)
    linked_slot = Entry(9, 2, EntryType.FILE, "linked.ivx", OLD_EXECUTABLE)
    link = (b"run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/helper.ivo", exit_status(0))
    run_linked = b"run /notes/linked.ivx"
    linked_log = run_assembly_fixture(configuration, scratch / "constant-objects", image, timeout,
                                      modules + (main_slot, helper_slot, linked_slot),
                                      modules + (replace(main_slot, data=main_object), helper_slot,
                                                 replace(linked_slot, data=linked)), 4, [
        assemble_in_guest("too-many.asm", "main.ivo", 1),
        link,
        (run_linked, exit_status(17)),
        assemble_in_guest("main.asm", "main.ivo"),
        link,
        (run_linked, exit_status(73)),
    ], [(run_linked, exit_status(73))])

    expression_log = check_expression_constants(configuration, scratch / "constant-expressions",
                                                image, assembler, timeout)
    if evidence:
        (evidence / "native-assembler-constants.txt").write_bytes(standalone_log + linked_log + expression_log)
    print("PASS named constants and checked expressions match hosted IVX2 and IVXO, preserve output on "
          "rejection, and run after cold boot", flush=True)
