"""Verify the V4 two-buffer replace syscall across failures and cold boot."""

from dataclasses import replace

from build import assemble
from directory_volume import Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, command
from task_data_qemu import DATA_ADDRESS
from task_data_v2_qemu import executable_v2


PAGE_BYTES = 4096
ORIGINAL = b"Original atomic output.\n"
REPLACEMENT = b"ABCD" * (PAGE_BYTES // 4) + b"wxyz" * (PAGE_BYTES // 4)


def atomic_writer(scratch, clang):
    source = scratch / "atomic-writer.s"
    preamble = f".intel_syntax noprefix\n.text\n.equ PAGE_BYTES, {PAGE_BYTES}\n.equ DATA_PAGE, {DATA_ADDRESS}\n"
    source.write_text(preamble + r"""
.macro expect value, stage
    cmp rax, \value
    je 0f
    mov edi, \stage
    jmp finish
0:
.endm

    cld
    mov r12, rsi
    mov r13, rdi
    xor esi, esi
    mov eax, 9
    int 0x80
    mov r9d, eax
    mov edi, DATA_PAGE
    mov eax, 0x44434241  # ABCD
    mov ecx, PAGE_BYTES / 4
    rep stosd
    mov eax, 0x7a797877  # wxyz
    mov ecx, PAGE_BYTES / 4
    rep stosd

    cmp r9d, 'V'
    je legacy_span
    cmp r9d, 'S'
    je publish
    cmp r9d, 'P'
    je preflight
    mov edi, 1
    jmp finish

preflight:
    call prepare
    mov rdi, r13
    call replace_file
    expect -13, 10

    call prepare
    xor edx, edx
    call replace_file
    expect -22, 11

    call prepare
    xor r8d, r8d
    call replace_file
    expect -22, 12

    call prepare
    movabs rdx, 0x100000001
    call replace_file
    expect -22, 13

    call prepare
    mov r8d, PAGE_BYTES + 1
    call replace_file
    expect -22, 14

    call prepare
    mov r10d, DATA_PAGE + PAGE_BYTES - 1
    mov r8d, 2
    call replace_file
    expect -14, 15

    call prepare
    mov r10d, DATA_PAGE + 2 * PAGE_BYTES
    call replace_file
    expect -14, 16

    call prepare
    mov edx, 2 * PAGE_BYTES
    mov eax, 17
    int 0x80
    expect -22, 17
    mov edi, 74
    jmp finish

legacy_span:
    call prepare
    call replace_file
    expect -22, 20
    mov edi, 75
    jmp finish

publish:
    call prepare
    call replace_file
    expect 8192, 30

    mov dword ptr [DATA_PAGE], 0x4c494146  # FAIL
    call prepare
    call replace_file
    expect -13, 31

    mov rdi, r13
    xor esi, esi
    mov eax, 9
    int 0x80
    expect -13, 32
    mov edi, 73
finish:
    mov eax, 1
    int 0x80
    ud2

prepare:
    mov rdi, r12
    mov esi, DATA_PAGE
    mov edx, PAGE_BYTES
    mov r10d, DATA_PAGE + PAGE_BYTES
    mov r8d, PAGE_BYTES
    ret
replace_file:
    mov eax, 42
    int 0x80
    ret
""", encoding="ascii")
    return executable_v2(assemble(source, clang, scratch), 2)


def check_atomic_output(configuration, scratch, image, clang, timeout, evidence, *, deny_image=None):
    scratch.mkdir()
    output = Entry(4, 2, EntryType.FILE, "output.bin", ORIGINAL)
    entries = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "writer.ivx", atomic_writer(scratch, clang)),
        output,
        Entry(5, 1, EntryType.FILE, "preflight.txt", b"P"),
        Entry(6, 1, EntryType.FILE, "commit.txt", b"S"),
        Entry(7, 1, EntryType.FILE, "legacy.txt", b"V"),
    )
    v4 = create_volume(Snapshot(entries, 8, expanded=True), expanded=True)
    v3 = create_volume(Snapshot(entries, 8))

    def session(name, boot, fixture, commands, *, readonly=False):
        directory = scratch / name
        directory.mkdir()
        args = command(configuration, boot, directory, data_fixture=fixture,
                       data_readonly=readonly, no_vga=True, export_volume=True)
        log = installed_session(args, commands, timeout, status=EXPORT_EXIT_STATUS)
        return log, (directory / "data.raw").read_bytes()

    grant = (b"grant /notes", b"Write scope: /notes")
    target = b" /notes/output.bin"
    inspect_old = (b"cat /notes/output.bin", ORIGINAL)
    inspect_new = (b"cat /notes/output.bin", REPLACEMENT)
    publish = b"run writer.ivx commit.txt" + target

    warm, saved = session("v4-writable", image, v4, [
        grant,
        (b"run writer.ivx preflight.txt" + target, exit_status(74)),
        inspect_old,
        (publish, exit_status(73)),
        inspect_new,
    ])
    active, actual = recover_volume(saved)
    updated = tuple(replace(entry, data=REPLACEMENT) if entry == output else entry for entry in entries)
    if active.generation != 2 or actual != Snapshot(updated, 8, expanded=True):
        raise RuntimeError("two-buffer replace did not publish exactly one complete 8192-byte replacement")

    cold, reopened = session("v4-cold", image, saved, [inspect_new], readonly=True)
    if reopened != saved:
        raise RuntimeError("cold boot changed the committed wide output")

    legacy, unchanged = session("v3-writable", image, v3, [
        grant,
        (b"run writer.ivx legacy.txt" + target, exit_status(75)),
        inspect_old,
    ])
    if unchanged != v3:
        raise RuntimeError("V3 rejection changed the volume")

    denied = b""
    if deny_image is not None:
        denied_marker = b"INV launch: volume executable denied by build policy"
        # Repeat each variant more than the eight available handle slots.
        scoped_launches = [
            (b"run writer.ivx commit.txt", denied_marker),
            (publish, denied_marker),
            (publish + b" preflight.txt", denied_marker),
        ] * 9
        denied, unchanged = session("v4-denied", deny_image, v4, [
            grant,
            *scoped_launches,
            inspect_old,
        ])
        attempts = len(scoped_launches)
        if (unchanged != v4 or denied.count(denied_marker) != attempts
                or denied.count(b"Cannot run file") != attempts
                or b"Exit status 0x" in denied):
            raise RuntimeError("scoped launch denial executed a child or changed the volume")
    if evidence:
        (evidence / "atomic-output.txt").write_bytes(warm + cold + legacy + denied)
    print("PASS V4 atomic 8192-byte output, span and ownership checks, replay denial, V3 and cold boot",
          flush=True)
