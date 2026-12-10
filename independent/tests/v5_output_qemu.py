"""Verify V5 scatter output preflight, publication, and cold persistence."""

from dataclasses import replace

from build import assemble
from directory_volume import LARGE_SLOT_SIZE, Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, command
from task_data_qemu import DATA_ADDRESS
from task_data_v2_qemu import executable_v2


PAGE_BYTES = 4096
PANELS = (b"ABCD", b"wxyz", b"1234", b"!@#$")
FULL = b"".join(panel * (PAGE_BYTES // 4) for panel in PANELS)
SHORT = b"234CDABC$"
ORIGINAL = b"Previous scatter output.\n"


def scatter_writer(scratch, clang):
    source = scratch / "scatter-writer.s"
    preamble = f".intel_syntax noprefix\n.text\n.equ PAGE, {PAGE_BYTES}\n.equ DATA, {DATA_ADDRESS}\n"
    fill = "".join(f"    mov eax, {int.from_bytes(panel, 'little'):#x}\n    mov ecx, PAGE / 4\n    rep stosd\n"
                   for panel in PANELS)
    source.write_text(preamble + r"""
.macro expect value, stage
    cmp rax, \value
    je 0f
    mov edi, \stage
    jmp finish
0:
.endm
.macro record index, base, length
    mov qword ptr [rbp + 16 * \index], \base
    mov qword ptr [rbp + 16 * \index + 8], \length
.endm

    cld
    mov r12, rsi
    mov r13, rdi
    xor esi, esi
    mov eax, 9
    int 0x80
    mov r9d, eax
    mov edi, DATA
""" + fill + r"""
    sub rsp, 64
    mov rbp, rsp
    record 0, DATA, PAGE
    record 1, DATA+PAGE, PAGE
    record 2, DATA+2*PAGE, PAGE
    record 3, DATA+3*PAGE, PAGE

    cmp r9d, 'P'
    je preflight
    cmp r9d, 'C'
    je publish
    cmp r9d, 'S'
    je short_output
    cmp r9d, 'V'
    je legacy
    mov edi, 1
    jmp finish

preflight:
    call prepare
    mov rdi, r13
    call scatter
    expect -13, 10

    call prepare
    xor edx, edx
    call scatter
    expect -22, 11

    call prepare
    mov edx, 5
    call scatter
    expect -22, 12

    call prepare
    movabs rdx, 0x100000001
    call scatter
    expect -22, 13

    call prepare
    mov esi, DATA+2*PAGE-32
    call scatter
    expect -14, 14

    record 3, DATA+3*PAGE, 0
    call prepare
    call scatter
    expect -22, 15

    record 3, DATA+3*PAGE, PAGE+1
    call prepare
    call scatter
    expect -22, 16

    record 3, DATA+4*PAGE-1, 2
    call prepare
    call scatter
    expect -14, 17
    mov edi, 74
    jmp finish

publish:
    record 3, DATA+5*PAGE, PAGE
    call prepare
    call scatter
    expect -14, 20
    record 3, DATA+3*PAGE, PAGE
    call prepare
    call scatter
    expect 16384, 21

    mov dword ptr [DATA], 0x4c494146
    call prepare
    call scatter
    expect -13, 22
    mov rdi, r13
    xor esi, esi
    mov eax, 9
    int 0x80
    expect -13, 23
    mov edi, 73
    jmp finish

short_output:
    record 0, DATA+2*PAGE+1, 3
    record 1, DATA+2, 5
    record 2, DATA+3*PAGE+3, 1
    call prepare
    mov edx, 3
    call scatter
    expect 9, 30
    mov edi, 76
    jmp finish

legacy:
    call prepare
    call scatter
    expect -22, 40
    mov edi, 75
finish:
    mov eax, 1
    int 0x80
    ud2

prepare:
    mov rdi, r12
    mov rsi, rbp
    mov edx, 4
    ret
scatter:
    mov eax, 43
    int 0x80
    ret
""", encoding="ascii")
    return executable_v2(assemble(source, clang, scratch), 5)


def check_v5_output(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    full = Entry(4, 2, EntryType.FILE, "full.bin", ORIGINAL)
    short = Entry(5, 2, EntryType.FILE, "short.bin", ORIGINAL)
    entries = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "writer.ivx", scatter_writer(scratch, clang)),
        full,
        short,
        Entry(6, 1, EntryType.FILE, "preflight.txt", b"P"),
        Entry(7, 1, EntryType.FILE, "commit.txt", b"C"),
        Entry(8, 1, EntryType.FILE, "short.txt", b"S"),
        Entry(9, 1, EntryType.FILE, "legacy.txt", b"V"),
    )
    v5 = create_volume(Snapshot(entries, 10, version=5))
    v4 = create_volume(Snapshot(entries, 10, version=4))

    def session(name, fixture, commands, *, readonly=False):
        directory = scratch / name
        directory.mkdir()
        args = command(configuration, image, directory, data_fixture=fixture,
                       data_readonly=readonly, no_vga=True, export_volume=True)
        log = installed_session(args, commands, timeout, status=EXPORT_EXIT_STATUS)
        return log, (directory / "data.raw").read_bytes()

    grant = (b"grant /notes", b"Write scope: /notes")
    inspect_old = (b"cat /notes/full.bin", ORIGINAL)
    inspect_full = (b"cat /notes/full.bin", FULL)
    inspect_short = (b"cat /notes/short.bin", SHORT)
    warm, saved = session("v5-writable", v5, [
        grant,
        (b"run writer.ivx preflight.txt /notes/full.bin", exit_status(74)),
        inspect_old,
        (b"run writer.ivx commit.txt /notes/full.bin", exit_status(73)),
        (b"run writer.ivx short.txt /notes/short.bin", exit_status(76)),
        inspect_full,
        inspect_short,
    ])
    active, actual = recover_volume(saved)
    new_full = replace(full, data=FULL)
    new_short = replace(short, data=SHORT)
    expected = Snapshot((*entries[:2], new_full, new_short, *entries[4:]), 10, version=5)
    if active.generation != 3 or actual.version != 5 or actual != expected:
        raise RuntimeError("scatter output did not publish the exact two V5 replacements")
    prior_image = bytearray(saved)
    footer = active.offset + LARGE_SLOT_SIZE
    prior_image[footer:footer + 8] = bytes(8)
    prior, prior_snapshot = recover_volume(prior_image)
    if prior.generation != 2 or prior_snapshot != Snapshot((*entries[:2], new_full, *entries[3:]), 10, version=5):
        raise RuntimeError("full scatter commit was not preserved independently of the later short commit")

    cold, reopened = session("v5-cold", saved, [inspect_full, inspect_short], readonly=True)
    if reopened != saved:
        raise RuntimeError("cold boot changed the committed scatter outputs")
    legacy, unchanged = session("v4-writable", v4, [
        grant,
        (b"run writer.ivx legacy.txt /notes/full.bin", exit_status(75)),
        inspect_old,
    ])
    if unchanged != v4:
        raise RuntimeError("V4 rejection changed the volume")
    if evidence:
        (evidence / "v5-scatter-output.txt").write_bytes(warm + cold + legacy)
    print("PASS V5 scatter output rejects invalid spans, revoked grants and V4, publishes exact full and short "
          "output, and survives cold boot", flush=True)
