"""Exercise 8192-byte V4 files and the extended RX mapping for IVX2."""

from dataclasses import replace
import struct
import sys

from build import assemble
from directory_volume import Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from large_volume_qemu import page_sized_ivx
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from task_data_qemu import DATA_ADDRESS
from task_data_v2_qemu import executable_v2


PAGE_BYTES = 4096
FILE_BYTES = 2 * PAGE_BYTES
EXTENDED_CODE_ADDRESS = 0x40010000


def wide_executable(scratch, clang):
    source = scratch / "wide-executable.s"
    source.write_text(f""".intel_syntax noprefix
.text
image:
    .ascii "IVX2"
    .long 2, end - image, entry - image, 1
first_page:
    mov r8d, [rip + first_value]
    ret
first_value:
    .long 70

    .org {PAGE_BYTES - 2}, 0x90
seam:
    mov r9d, 3
    ret
entry:
    call first_page
    call seam
    cmp r8d, 70
    jne fail
    cmp r9d, 3
    jne fail
    movabs rax, 0x1122334455667788
    cmp [rip + last_value], rax
    jne fail
    test rdi, rdi
    jz success

    mov r12, rdi
    xor esi, esi
    mov eax, 9
    int 0x80
    cmp eax, 'W'
    je write_code
    cmp eax, 'N'
    je execute_data
    cmp eax, 'F'
    jne fail

    xor esi, esi
    mov r10d, {PAGE_BYTES}
    call read
    cmp eax, {PAGE_BYTES}
    jne fail
    cmp byte ptr [{DATA_ADDRESS}], 'F'
    jne fail
    cmp byte ptr [{DATA_ADDRESS + PAGE_BYTES - 1}], 'A'
    jne fail

    mov esi, {PAGE_BYTES}
    mov r10d, {PAGE_BYTES}
    call read
    cmp eax, {PAGE_BYTES}
    jne fail
    cmp byte ptr [{DATA_ADDRESS}], 'S'
    jne fail
    cmp byte ptr [{DATA_ADDRESS + PAGE_BYTES - 1}], 10
    jne fail

    mov esi, {PAGE_BYTES - 1}
    mov r10d, 2
    call read
    cmp eax, 2
    jne fail
    cmp word ptr [{DATA_ADDRESS}], 0x5341  # bytes A and S across the file seam
    jne fail

    mov esi, {FILE_BYTES}
    mov r10d, 1
    call read
    test rax, rax
    jnz fail
success:
    mov edi, 73
    jmp finish
write_code:
    mov byte ptr [rip + last_value], 0
    jmp fail
execute_data:
    mov eax, {DATA_ADDRESS}
    mov byte ptr [rax], 0xc3
    call rax
fail:
    mov edi, 1
finish:
    mov eax, 1
    int 0x80
    ud2
read:
    mov rdi, r12
    mov edx, {DATA_ADDRESS}
    mov eax, 13
    int 0x80
    ret

    .org {FILE_BYTES - 8}, 0x90
last_value:
    .quad 0x1122334455667788
end:
""", encoding="ascii")
    image = assemble(source, clang, scratch)
    if len(image) != FILE_BYTES:
        raise RuntimeError("extended IVX2 fixture did not fill both code pages")
    return image


def wide_document():
    first = b"First page starts here.\n".ljust(PAGE_BYTES, b"A")
    second = b"Second page starts here.\n".ljust(PAGE_BYTES - 1, b"B") + b"\n"
    return first + second


def check_wide_volume(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    program = wide_executable(scratch, clang)
    document = wide_document()
    legacy = page_sized_ivx()
    oversized_legacy = bytearray(legacy + b"\x90")
    struct.pack_into("<I", oversized_legacy, 8, len(oversized_legacy))
    invalid_entry = executable_v2(b"\x90", 1, FILE_BYTES)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    wide = Entry(4, 2, EntryType.FILE, "wide.txt", document)
    entries = (
        notes,
        Entry(3, 1, EntryType.FILE, "wide.ivx", program),
        wide,
        Entry(5, 1, EntryType.FILE, "write-test.txt", b"W"),
        Entry(6, 1, EntryType.FILE, "nx-test.txt", b"N"),
        Entry(7, 1, EntryType.FILE, "bad-entry.ivx", invalid_entry),
        Entry(8, 1, EntryType.FILE, "large-ivx1.ivx", bytes(oversized_legacy)),
    )
    volume = create_volume(Snapshot(entries, 9, expanded=True), expanded=True)
    source = scratch / "8192-source.raw"
    source.write_bytes(volume)
    exported = scratch / "8192-export.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables),
                "--image", str(image), "--volume", str(source), "--export-volume", str(exported)]

    ok = exit_status(73)
    cant_run = b"Cannot run file"
    fault = exit_status(0x010e)
    warm_log = installed_session(launcher, [
        (b"run wide.ivx", ok),
        (b"run wide.ivx /notes/wide.txt", ok),
        (b"run wide.ivx write-test.txt", fault),
        (b"run wide.ivx nx-test.txt", fault),
        (b"run bad-entry.ivx", cant_run),
        (b"run large-ivx1.ivx", cant_run),
        (b"grant /notes", b"Write scope: /notes"),
        (b"edit /notes/wide.txt", b"File exceeds 4096 bytes"),
        (b"cat /notes/wide.txt", document),
        (b"cp /notes/wide.txt /notes/copy.txt", b"Copied"),
        (b"cat /notes/copy.txt", document),
        (b"run wide.ivx /notes/copy.txt", ok),
    ], timeout)
    for error, address in ((0x07, EXTENDED_CODE_ADDRESS + FILE_BYTES - 8), (0x15, DATA_ADDRESS)):
        prefix = f"vector=0x{0x0e:016x} error=0x{error:016x} ".encode("ascii")
        target = f" cr2=0x{address:016x}".encode("ascii")
        if not any(prefix in line and target in line for line in warm_log.splitlines()):
            raise RuntimeError(f"missing wide executable protection fault at 0x{address:08x}")

    saved = exported.read_bytes()
    active, actual = recover_volume(saved)
    expected = Snapshot(entries + (replace(wide, object_id=9, name="copy.txt"),), 10, expanded=True)
    if active.generation != 2 or actual != expected or source.read_bytes() != volume:
        raise RuntimeError("wide file copy or source image did not persist exactly")

    def read_only_session(name, fixture, commands):
        directory = scratch / name
        directory.mkdir()
        args = command(configuration, image, directory, data_fixture=fixture,
                       data_readonly=True, no_vga=True, export_volume=True)
        transcript = installed_session(args, commands, timeout, status=EXPORT_EXIT_STATUS)
        if (directory / "data.raw").read_bytes() != fixture:
            raise RuntimeError(f"{name} changed the read-only fixture")
        return transcript

    cold_log = read_only_session("cold-v4", saved, [
        (b"cat /notes/copy.txt", document),
        (b"run wide.ivx /notes/copy.txt", ok),
    ])
    v3 = create_volume(Snapshot((Entry(2, 1, EntryType.FILE, "legacy.ivx", legacy),), 3))
    v3_log = read_only_session("legacy-v3", v3, [(b"run legacy.ivx", ok)])
    if evidence:
        (evidence / "wide-volume.txt").write_bytes(warm_log + cold_log + v3_log)
    print("PASS V4 8192-byte files and IVX2 execute across two RX pages, preserve NX, persist copied bytes, "
          "and retain V3 IVX1 compatibility", flush=True)
