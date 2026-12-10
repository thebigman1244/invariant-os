"""Exercise scoped native input through the compiled language and console."""

from directory_volume import Entry, EntryType, Snapshot, create_volume
from installed_qemu import installed_session
from language.assembler import assemble_source
from language.compiler import compile_source
from run_qemu import EXPORT_EXIT_STATUS, command


FULL_INPUT = bytes(offset % 251 for offset in range(4096))
SMALL_INPUT = bytes((0, 255, 128, 1, 127))

FULL_PROGRAM = """
fn read_page i64 i64 i64 -> i64 { input_read return }
task status {
    0 var offset
    0 var expected
    0 0 data_size call read_page var count
    73 var result
    get count 4096 ne if { 1 set result } else {}
    while { get offset data_size lt } do {
        get offset load8 get expected ne if { 2 set result } else {}
        get expected 1 add set expected
        get expected 251 eq if { 0 set expected } else {}
        get offset 1 add set offset
    }
    get result to_status exit
}
"""

NO_INPUT_PROGRAM = """task status {
    0 19 store8
    0 0 1 input_read -13 eq if {
        0 load8 19 eq if { 75 } else { 2 }
    } else { 1 }
    to_status exit
}"""

# The source is opened by the console, while the task can only read its grant.
# A short write, a fresh open of full.bin, and a scoped launch must fail.
RIGHTS_PROGRAM = """
.entry start
start:
    mov rbx, rdi
    mov r8, 1
    mov r9d, 1
    mov eax, 13
    mov esi, 0
    mov edx, 0x40004000
    mov r10d, 1
    int 0x80
    cmp rax, r8
    jne fail

    mov r8, -13
    mov r9d, 2
    mov rdi, rbx
    mov esi, 0x40004000
    mov edx, 1
    mov eax, 17
    int 0x80
    cmp rax, r8
    jne fail

    mov r9d, 3
    mov rax, 0x6e69622e6c6c7566 # full.bin, little endian
    push rax
    mov rdi, rsp
    mov esi, 8
    mov eax, 12
    int 0x80
    cmp rax, r8
    jne fail

    mov r9d, 4
    mov rdi, rbx
    mov rsi, rbx
    mov eax, 39
    int 0x80
    cmp rax, r8
    jne fail

    mov r9d, 5
    mov rdi, rbx
    mov esi, 1
    mov r8d, 255
    mov eax, 9
    int 0x80
    cmp rax, r8
    jne fail

    mov r9d, 76
fail:
    mov edi, r9d
    mov eax, 1
    int 0x80
    ud2
"""


def small_program():
    checks = (
        ("1 7 8 input_read", 4),
        ("7 load8", 255),
        ("8 load8", 128),
        ("9 load8", 1),
        ("10 load8", 127),
        ("11 load8", 0),
        ("5 6 1 input_read", 0),
        ("0 6 0 input_read", 0),
        ("0 data_size 0 input_read", 0),
        ("-1 6 1 input_read", -22),
        ("4294967296 6 1 input_read", -22),
        ("9223372036854775807 6 1 input_read", -22),
        ("0 -1 1 input_read", -22),
        ("0 4294967302 1 input_read", -22),
        ("0 data_size 1 add 0 input_read", -22),
        ("0 4095 2 input_read", -22),
        ("0 6 -1 input_read", -22),
        ("0 6 4294967297 input_read", -22),
        ("0 6 9223372036854775807 input_read", -22),
        ("6 load8", 37),
        ("4095 load8", 42),
    )
    conditions = "\n".join(
        f"{expression} {value} ne if {{ {index} set result }} else {{}}"
        for index, (expression, value) in enumerate(checks, 1)
    )
    return f"""task status {{
        6 37 store8
        4095 42 store8
        74 var result
        {conditions}
        get result to_status exit
    }}"""


def check_input(configuration, scratch, image, timeout, evidence):
    scratch.mkdir()
    entries = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "page.ivx", compile_source(FULL_PROGRAM)),
        Entry(4, 1, EntryType.FILE, "binary.ivx", compile_source(small_program())),
        Entry(5, 1, EntryType.FILE, "no-input.ivx", compile_source(NO_INPUT_PROGRAM)),
        Entry(6, 1, EntryType.FILE, "rights.ivx", assemble_source(RIGHTS_PROGRAM)),
        Entry(7, 2, EntryType.FILE, "small.bin", SMALL_INPUT),
        Entry(8, 1, EntryType.FILE, "full.bin", FULL_INPUT),
    )
    volume = create_volume(Snapshot(entries, 9, expanded=True), expanded=True)
    args = command(configuration, image, scratch, data_fixture=volume,
                   no_vga=True, export_volume=True)
    full = (b"run page.ivx full.bin", b"Exit status 0x0049")
    binary = (b"run /binary.ivx /notes/small.bin", b"Exit status 0x004a")
    unscoped = (b"run no-input.ivx", b"Exit status 0x004b")
    cant_run = b"Cannot run file"
    usage = b"Usage: run <program> [<source> [<output> [<aux-source>]]]"
    invalid_image = (b"run /notes/small.bin /notes/small.bin", cant_run)
    missing_source = (b"run binary.ivx missing.bin", cant_run)
    transcript = installed_session(args, [
        unscoped,
        full,
        binary,
        (b"run  /binary.ivx   /notes/small.bin  ", b"Exit status 0x004a"),
        (b"run rights.ivx /notes/small.bin", b"Exit status 0x004c"),
        unscoped,
        (b"run binary.ivx /notes", cant_run),
        (b"run missing.ivx /notes/small.bin", cant_run),
        (b"run binary.ivx /notes/small.bin extra", usage),
        (b"run binary.ivx /" + b"a" * 256, usage),
        # More attempts than the shared eight-handle table can hold.
        *[launch for _ in range(9) for launch in (invalid_image, missing_source, binary)],
        full,
        unscoped,
    ], timeout, status=EXPORT_EXIT_STATUS)
    if (scratch / "data.raw").read_bytes() != volume:
        raise RuntimeError("scoped input changed the writable source volume")
    if evidence:
        (evidence / "native-language-input.txt").write_bytes(transcript)
    print("PASS scoped native binary and 4096-byte input, errno bounds, read-only rights, and handle cleanup",
          flush=True)
