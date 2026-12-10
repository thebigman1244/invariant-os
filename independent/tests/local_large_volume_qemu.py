"""Verify V5 files, four-page IVX2, and installed generation recovery in QEMU."""

from dataclasses import replace
import subprocess
import sys

from build import assemble
from directory_volume import Entry, EntryType, Snapshot, V5_FORMAT, create_volume, recover_volume, volume_format
from disk import INSTALLED_VOLUME_FIRST_LBA, read_installed_volume
from expanded_volume_qemu import file_lba
from installed_qemu import installed_session
from mkvolume import SECTOR
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from task_data_qemu import DATA_ADDRESS
from task_data_v2_qemu import executable_v2
from wide_volume_qemu import EXTENDED_CODE_ADDRESS


PAGE_BYTES = 4096
FILE_BYTES = 4 * PAGE_BYTES
V5_DATA_SECTORS = 120
LAST_VALUE = 0x1122334455667788


def binary_data():
    # Every page differs, including its first and last bytes.
    return bytes(((offset & 255) ^ (offset >> 8) ^ 0x5a) for offset in range(FILE_BYTES))


def binary_verifier(scratch, clang):
    source = scratch / "binary-verifier.s"
    source.write_text(f""".intel_syntax noprefix
.text
    mov r12, rdi
    xor r14d, r14d
read_page:
    mov rdi, r12
    mov rsi, r14
    mov edx, {DATA_ADDRESS}
    mov r10d, {PAGE_BYTES}
    mov eax, 13
    int 0x80
    cmp eax, {PAGE_BYTES}
    jne fail
    xor ecx, ecx
    mov esi, {DATA_ADDRESS}
check_byte:
    lea edx, [r14 + rcx]
    mov r8d, edx
    shr r8d, 8
    xor edx, r8d
    xor edx, 0x5a
    cmp byte ptr [rsi + rcx], dl
    jne fail
    inc ecx
    cmp ecx, {PAGE_BYTES}
    jb check_byte
    add r14d, {PAGE_BYTES}
    cmp r14d, {FILE_BYTES}
    jb read_page

    mov rdi, r12
    mov esi, {FILE_BYTES}
    mov edx, {DATA_ADDRESS}
    mov r10d, 1
    mov eax, 13
    int 0x80
    test rax, rax
    jne fail
    mov edi, 73
    jmp finish
fail:
    mov edi, 1
finish:
    mov eax, 1
    int 0x80
    ud2
""", encoding="ascii")
    return executable_v2(assemble(source, clang, scratch), 1)


def four_page_executable(scratch, clang):
    source = scratch / "four-page-executable.s"
    source.write_text(f""".intel_syntax noprefix
.text
image:
    .ascii "IVX2"
    .long 2, end - image, entry - image, 1
page_one:
    mov r8d, [rip + first_value]
    ret
first_value:
    .long 70

    .org {PAGE_BYTES - 2}, 0x90
seam_one:
    mov r9d, 1
    ret
    .org {2 * PAGE_BYTES - 2}, 0x90
seam_two:
    mov r10d, 1
    ret
    .org {3 * PAGE_BYTES - 2}, 0x90
seam_three:
    mov r11d, 1
    ret
entry:
    mov r12, rdi
    mov r13, rsi
    call page_one
    call seam_one
    call seam_two
    call seam_three
    mov edi, r8d
    add edi, r9d
    add edi, r10d
    add edi, r11d
    cmp edi, 73
    jne fail
    movabs rax, {LAST_VALUE:#x}
    cmp [rip + last_value], rax
    jne fail
    test r13, r13
    jnz publish_code_bytes
    test r12, r12
    jz success
    mov rdi, r12
    xor esi, esi
    mov eax, 9
    int 0x80
    cmp eax, 'W'
    je write_code
    cmp eax, 0x5a
    je execute_data
    cmp eax, 'R'
    je read_guard
    jmp fail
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
    jmp fail
read_guard:
    mov eax, {EXTENDED_CODE_ADDRESS + FILE_BYTES}
    movzx edi, byte ptr [rax]
    jmp finish
publish_code_bytes:
    mov rdi, r13
    lea rsi, [rip + last_value]
    mov edx, 9
    mov eax, 17
    int 0x80
    cmp rax, -14
    jne fail
    mov rdi, r13
    lea rsi, [rip + last_value]
    mov edx, 8
    mov eax, 17
    int 0x80
    cmp rax, 8
    je success
fail:
    mov edi, 1
finish:
    mov eax, 1
    int 0x80
    ud2

    .org {FILE_BYTES - 8}, 0x90
last_value:
    .quad {LAST_VALUE:#x}
end:
""", encoding="ascii")
    image = assemble(source, clang, scratch)
    if len(image) != FILE_BYTES:
        raise RuntimeError("V5 executable fixture did not fill four code pages")
    return image


def expect_generation(volume, expected, generation):
    active, actual = recover_volume(volume)
    footer = active.offset + 122 * SECTOR
    if (len(volume) != 247 * SECTOR or volume_format(volume) != V5_FORMAT
            or volume[:8] != b"INVSL005" or volume[active.offset:active.offset + 8] != b"INVFS005"
            or volume[footer:footer + 8] != b"INVCOM05"):
        raise RuntimeError("volume did not retain the V5 layout")
    if active.generation != generation or actual.version != 5 or actual != expected:
        raise RuntimeError(f"V5 generation {generation} did not contain the exact binary snapshot")
    return active


def check_local_large_volume(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    verifier = binary_verifier(scratch, clang)
    code = four_page_executable(scratch, clang)
    source = Entry(3, 2, EntryType.FILE, "source.bin", binary_data())
    remaining = V5_DATA_SECTORS - 3 * FILE_BYTES // SECTOR - (len(verifier) + SECTOR - 1) // SECTOR - 1
    entries = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        source,
        Entry(4, 1, EntryType.FILE, "verify.ivx", verifier),
        Entry(5, 1, EntryType.FILE, "four.ivx", code),
        Entry(6, 1, EntryType.FILE, "filler.bin", b"R" * (remaining * SECTOR)),
        Entry(7, 1, EntryType.FILE, "write.txt", b"W"),
    )
    copied = replace(source, object_id=8, name="copy.bin")
    reborn = replace(source, object_id=9, name="reborn.bin")
    original_tree = Snapshot(entries, 8, version=5)
    full_tree = Snapshot(entries + (copied,), 9, version=5)
    previous_tree = Snapshot(entries, 9, version=5)
    final_tree = Snapshot(entries + (reborn,), 10, version=5)
    original = create_volume(original_tree, version=5)
    source_path = scratch / "v5-source.raw"
    source_path.write_bytes(original)
    exported = scratch / "v5-export.raw"
    qemu, firmware, variables = configuration
    firmware_options = ["--qemu", str(qemu), "--firmware-code", str(firmware), "--firmware-vars", str(variables)]
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), *firmware_options]
    ok = exit_status(73)
    fault = exit_status(0x010e)
    verify_source = (b"run verify.ivx /notes/source.bin", ok)
    verify_copy = (b"run verify.ivx /notes/copy.bin", ok)
    verify_reborn = (b"run verify.ivx /notes/reborn.bin", ok)
    run_code = (b"run four.ivx", ok)
    grant = (b"grant /notes", b"Write scope: /notes")
    no_room = (b"cp /verify.ivx /notes/no-room.ivx", b"Volume is full")
    detached = launcher + ["--image", str(image), "--volume", str(source_path), "--export-volume", str(exported)]
    detached_log = installed_session(detached, [
        run_code,
        (b"run four.ivx write.txt", fault),
        (b"run four.ivx /notes/source.bin", fault),
        (b"run four.ivx filler.bin", fault),
        verify_source,
        grant,
        (b"edit /notes/source.bin", b"File exceeds 4096 bytes"),
        (b"cp /notes/source.bin /notes/copy.bin", b"Copied"),
        verify_copy,
        no_room,
    ], timeout)
    faults = ((0x07, EXTENDED_CODE_ADDRESS + FILE_BYTES - 8), (0x15, DATA_ADDRESS),
              (0x04, EXTENDED_CODE_ADDRESS + FILE_BYTES))
    for error, address in faults:
        prefix = f"vector=0x{0x0e:016x} error=0x{error:016x} ".encode("ascii")
        target = f" cr2=0x{address:016x}".encode("ascii")
        if not any(prefix in line and target in line for line in detached_log.splitlines()):
            raise RuntimeError(f"four-page IVX2 did not protect address 0x{address:08x}")
    if source_path.read_bytes() != original:
        raise RuntimeError("detached export changed the V5 input image")
    full = exported.read_bytes()
    active = expect_generation(full, full_tree, 2)
    if file_lba(full, active, b"copy.bin") + FILE_BYTES // SECTOR != 122:
        raise RuntimeError("V5 detached copy did not fill through the last data sector")

    detached_cold = scratch / "detached-cold"
    detached_cold.mkdir()
    args = command(configuration, image, detached_cold, data_fixture=full,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold_log = installed_session(args, [run_code, verify_copy], timeout, status=EXPORT_EXIT_STATUS)
    if (detached_cold / "data.raw").read_bytes() != full:
        raise RuntimeError("detached cold boot changed the read-only V5 volume")

    code_copy = scratch / "code-usercopy"
    code_copy.mkdir()
    args = command(configuration, image, code_copy, data_fixture=original, no_vga=True, export_volume=True)
    usercopy_log = installed_session(args, [grant, (b"run four.ivx write.txt /notes/source.bin", ok)],
                                      timeout, status=EXPORT_EXIT_STATUS)
    copied_code = replace(source, data=LAST_VALUE.to_bytes(8, "little"))
    code_tree = Snapshot((entries[0], copied_code, *entries[2:]), 8, version=5)
    expect_generation((code_copy / "data.raw").read_bytes(), code_tree, 2)

    installed = scratch / "v5-installed.raw"
    reference = scratch / "v5-reference.raw"
    saved = scratch / "v5-installed-saved.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), str(reference),
                    "--volume", str(exported), "--clang", clang], check=True, capture_output=True, timeout=timeout)
    native = subprocess.run([sys.executable, str(ROOT / "tools/native_install.py"), str(installed),
                             "--volume", str(exported), "--clang", clang, "--timeout", str(timeout),
                             *firmware_options], capture_output=True, timeout=timeout + 10)
    if native.returncode != 0 or b"native disk installation complete" not in native.stdout:
        raise RuntimeError(f"native installer rejected V5: {native.stdout!r} {native.stderr!r}")
    installed_input = installed.read_bytes()
    if installed_input != reference.read_bytes() or read_installed_volume(installed) != full:
        raise RuntimeError("native V5 installation did not reproduce the prepared disk")

    installed_log = installed_session(launcher + ["--installed-disk", str(installed),
                                                  "--export-installed-disk", str(saved)], [
        run_code,
        verify_copy,
        grant,
        (b"rm /notes/copy.bin", b"Removed"),
        (b"cp /notes/source.bin /notes/reborn.bin", b"Copied"),
        verify_reborn,
        no_room,
    ], timeout)
    if installed.read_bytes() != installed_input:
        raise RuntimeError("installed V5 export changed its input disk")
    durable = read_installed_volume(saved)
    active = expect_generation(durable, final_tree, 4)
    boot_saved = installed_session(launcher + ["--installed-disk", str(saved)],
                                   [run_code, verify_reborn], timeout)
    if read_installed_volume(saved) != durable:
        raise RuntimeError("installed cold boot changed its committed V5 volume")

    lba = file_lba(durable, active, b"reborn.bin")
    if lba + FILE_BYTES // SECTOR != 122:
        raise RuntimeError("V5 installed copy did not reuse the highest data sectors")
    offset = active.offset + lba * SECTOR + FILE_BYTES - 1
    damaged_volume = bytearray(durable)
    damaged_volume[offset] ^= 1
    expect_generation(damaged_volume, previous_tree, 3)
    damaged_image = bytearray(saved.read_bytes())
    damaged_image[INSTALLED_VOLUME_FIRST_LBA * SECTOR + offset] ^= 1
    damaged = scratch / "v5-installed-damaged.raw"
    damaged.write_bytes(damaged_image)
    recover_log = installed_session(launcher + ["--installed-disk", str(damaged)], [
        run_code,
        verify_source,
        (b"cat /notes/reborn.bin", b"Cannot open file"),
    ], timeout)
    if damaged.read_bytes() != damaged_image:
        raise RuntimeError("V5 recovery boot wrote to its damaged source disk")

    if evidence:
        (evidence / "v5-volume.txt").write_bytes(detached_log + cold_log + usercopy_log + native.stdout + installed_log
                                                 + boot_saved + recover_log)
        (evidence / "v5-volume-full.raw").write_bytes(full)
    print("PASS V5 copies exact 16 KiB binary files, runs four-page IVX2, installs, and recovers from corruption",
          flush=True)
