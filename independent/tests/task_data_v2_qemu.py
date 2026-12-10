"""Verify IVX2 admission and private-data page boundaries in the guest."""

import struct

from build import assemble
from installed_qemu import installed_session
from mkvolume import volume_image
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, command
from task_data_qemu import DATA_ADDRESS, executable


PAGE_BYTES = 4096
MAX_DATA_PAGES = 7
V2_HEADER = struct.Struct("<4sIIII")
EXIT_TASK = b"\xb8\x01\x00\x00\x00\xcd\x80"  # mov eax, 1; int 0x80


def executable_v2(code, pages, entry=V2_HEADER.size):
    return V2_HEADER.pack(b"IVX2", 2, V2_HEADER.size + len(code), entry, pages) + code


def at_page(offset, operation):
    return b"\xbf" + struct.pack("<I", DATA_ADDRESS + offset * PAGE_BYTES) + operation + EXIT_TASK


def private_pages_probe(scratch, clang):
    source = scratch / "private-pages.s"
    source.write_text(f""".intel_syntax noprefix
.text
    cld
    mov edi, {DATA_ADDRESS}
    xor eax, eax
    mov ecx, {MAX_DATA_PAGES * PAGE_BYTES // 8}
    repe scasq
    jne fail

    mov edi, {DATA_ADDRESS}
    mov r8d, 1
fill:
    mov eax, r8d
    mov ecx, {PAGE_BYTES // 8}
    rep stosq
    inc r8d
    cmp r8d, {MAX_DATA_PAGES + 1}
    jne fill

    mov edi, {DATA_ADDRESS}
    mov r8d, 1
verify:
    mov eax, r8d
    mov ecx, {PAGE_BYTES // 8}
    repe scasq
    jne fail
    inc r8d
    cmp r8d, {MAX_DATA_PAGES + 1}
    jne verify

    movabs rax, 0x7876692e6f72657a  # zero.ivx
    push rax
    mov rdi, rsp
    mov esi, 8
    mov eax, 12
    int 0x80
    add rsp, 8
    cmp rax, -13
    jne fail

    xor edi, edi
    xor esi, esi
    mov edx, {DATA_ADDRESS}
    mov r10d, 1
    mov eax, 13
    int 0x80
    cmp rax, -13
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
    return assemble(source, clang, scratch)


def check_task_data_v2(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    probe = private_pages_probe(scratch, clang)
    read = b"\x0f\xb6\x3f"  # movzx edi, byte ptr [rdi]
    execute = b"\xc6\x07\xc3\xff\xd7"  # mov byte ptr [rdi], 0xc3; call rdi
    volume = volume_image({
        "data-seven.ivx": executable_v2(probe, MAX_DATA_PAGES),
        "nx-seven.ivx": executable_v2(at_page(MAX_DATA_PAGES - 1, execute), MAX_DATA_PAGES),
        "guard-three.ivx": executable_v2(at_page(3, read), 3),
        "guard-legacy.ivx": executable(at_page(1, read)),
        "zero.ivx": executable_v2(probe, 0),
        "eight.ivx": executable_v2(probe, MAX_DATA_PAGES + 1),
        "truncated.ivx": executable_v2(probe, 5)[:V2_HEADER.size - 1],
        "header-entry.ivx": executable_v2(probe, 5, V2_HEADER.size - 1),
    })
    args = command(configuration, image, scratch, data_fixture=volume,
                   data_readonly=True, no_vga=True, export_volume=True)
    ready = (b"run data-seven.ivx", exit_status(73))
    malformed = b"Cannot run file"
    transcript = installed_session(args, [
        ready,
        (b"run nx-seven.ivx", exit_status(0x010e)),
        (b"run guard-three.ivx", exit_status(0x010e)),
        (b"run guard-legacy.ivx", exit_status(0x010e)),
        (b"run zero.ivx", malformed),
        (b"run eight.ivx", malformed),
        (b"run truncated.ivx", malformed),
        (b"run header-entry.ivx", malformed),
        ready,
        ready,
    ], timeout, status=EXPORT_EXIT_STATUS)
    for index, error in ((MAX_DATA_PAGES - 1, 0x15), (3, 0x04), (1, 0x04)):
        address = DATA_ADDRESS + index * PAGE_BYTES
        fault = f"vector=0x{0x0e:016x} error=0x{error:016x} ".encode("ascii")
        target = f" cr2=0x{address:016x}".encode("ascii")
        if not any(fault in line and target in line for line in transcript.splitlines()):
            raise RuntimeError(f"missing expected IVX data-page fault at 0x{address:08x}")
    if (scratch / "data.raw").read_bytes() != volume:
        raise RuntimeError("IVX data-page tests changed the read-only fixture")
    if evidence:
        (evidence / "task-data-v2.txt").write_bytes(transcript)
    print("PASS IVX2 header admission, seven private zeroed NX data pages, unchanged file rights, "
          "and IVX1 page boundary", flush=True)
