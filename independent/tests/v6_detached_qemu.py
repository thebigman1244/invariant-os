"""Exercise the detached V6 mount with production codec fixtures."""

import subprocess
import sys

from build import assemble
from directory_volume import Entry, EntryType, RECORD
from installed_qemu import installed_session
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from volume_v6 import (SECTOR, SLOT_STARTS, Snapshot, create_volume, encode_slot,
                       recover_volume, replacement_writes)


KERNEL_SIZE = 39623
FULL_SIZE = 65536
VARIANTS = {1: (11, 29), 2: (73, 101)}
DEEP = "/" + "/".join(f"d{level}" for level in range(1, 8))
CASES = {
    "generation-one": (1, True),
    "generation-two": (2, True),
    "corrupt-newest": (1, True),
    "duplicate-generation": (None, True),
}


def pattern(size, seed):
    return bytes((((offset * 29 + (offset >> 8) * 37 + seed) ^ (offset >> 3)) & 255)
                 for offset in range(size))


def byte_probe(scratch, clang, size, seed):
    path = scratch / f"probe-{size}-{seed}.s"
    path.write_text(f""".intel_syntax noprefix
.text
image:
    .ascii "IVX2"
    .long 2, image_end - image, start - image, 1
.equ DATA, 0x40004000
.equ SIZE, {size}
.equ SEED, {seed}
start:
    mov r12, rdi
    mov ebp, 1
    mov byte ptr [DATA + 4095], 0xa5
    xor esi, esi
    mov edx, DATA + 4095
    mov r10d, 2
    call read
    cmp rax, -14
    jne finish
    cmp byte ptr [DATA + 4095], 0xa5
    jne finish

    mov ebp, 2
    xor r13d, r13d
    mov r15d, 1
page:
    mov esi, r13d
    mov edx, DATA
    mov r10d, r15d
    call read
    mov ecx, SIZE
    sub ecx, r13d
    cmp ecx, r15d
    cmova ecx, r15d
    cmp rax, rcx
    jne finish
    mov r14d, eax
    xor r9d, r9d
.Lbyte:
    lea esi, [r13 + r9]
    call expected
    cmp al, byte ptr [r9 + DATA]
    jne wrong_byte
    inc r9d
    cmp r9d, r14d
    jb .Lbyte
    add r13d, r14d
    mov r15d, 4096
    cmp r13d, SIZE
    jb page

    mov ebp, 3
    mov esi, SIZE
    mov edx, DATA
    mov r10d, 1
    call read
    test rax, rax
    jne finish
    mov esi, SIZE + 1
    mov edx, DATA
    mov r10d, 1
    call read
    cmp rax, -22
    jne finish

    mov ebp, 4
    mov esi, SIZE - 1
    call expected
    movzx r14d, al
    mov rdi, r12
    mov esi, SIZE - 1
    mov eax, 9
    int 0x80
    cmp rax, r14
    jne finish
    mov rdi, r12
    mov esi, SIZE
    mov eax, 9
    int 0x80
    cmp rax, -22
    jne finish

    mov ebp, 73
    jmp finish
wrong_byte:
    mov ebp, 5
finish:
    mov edi, ebp
    mov eax, 1
    int 0x80
    ud2

# Offset in ESI. Match the fixture generator, returning the expected low byte.
expected:
    imul eax, esi, 29
    mov ecx, esi
    shr ecx, 8
    imul ecx, 37
    lea eax, [rax + rcx + SEED]
    shr esi, 3
    xor eax, esi
    ret
read:
    mov rdi, r12
    mov eax, 13
    int 0x80
    ret
image_end:
""", encoding="ascii")
    return assemble(path, clang, scratch)


def snapshot(scratch, clang, generation):
    seeds = VARIANTS[generation]
    entries = [Entry(number, number - 1, EntryType.DIRECTORY, f"d{number - 1}")
               for number in range(2, 9)]
    entries += [Entry(9, 1, EntryType.DIRECTORY, "notes")]
    entries += [Entry(number, 1, EntryType.FILE, f"filler-{number}") for number in range(10, 59)]
    entries += [
        Entry(59, 1, EntryType.FILE, "verify-kernel.ivx", byte_probe(scratch, clang, KERNEL_SIZE, seeds[0])),
        Entry(60, 1, EntryType.FILE, "verify-full.ivx", byte_probe(scratch, clang, FULL_SIZE, seeds[1])),
        Entry(61, 8, EntryType.FILE, "kernel.bin", pattern(KERNEL_SIZE, seeds[0])),
        Entry(62, 8, EntryType.FILE, "max.bin", pattern(FULL_SIZE, seeds[1])),
        Entry(63, 1, EntryType.FILE, "generation.txt", f"Detached V6 generation {generation}.\n".encode("ascii")),
        Entry(64, 9, EntryType.FILE, "guard.txt", b"unchanged\n"),
    ]
    return Snapshot(tuple(entries), 65)


def prepare_fixtures(scratch, clang):
    scratch.mkdir()
    first = snapshot(scratch, clang, 1)
    second = snapshot(scratch, clang, 2)
    initial = create_volume(first)
    newer = bytearray(initial)
    for offset, payload in replacement_writes(initial, second):
        newer[offset:offset + len(payload)] = payload

    damaged = bytearray(newer)
    start = SLOT_STARTS[1]
    index = next(index for index, item in enumerate(second.entries) if item.name == "max.bin")
    _, relative_lba, length, *_ = RECORD.unpack_from(damaged, start + SECTOR + index * RECORD.size)
    damaged[start + relative_lba * SECTOR + length - 1] ^= 0x80

    duplicate = bytearray(initial)
    duplicate[SLOT_STARTS[1]:] = encode_slot(first, 1, 1)
    fixtures = {"generation-one": initial, "generation-two": bytes(newer),
                "corrupt-newest": bytes(damaged), "duplicate-generation": bytes(duplicate)}
    for name, contents in fixtures.items():
        expected_generation, _ = CASES[name]
        try:
            commit = recover_volume(contents)
        except ValueError:
            if expected_generation is not None:
                raise
        else:
            expected_snapshot = first if expected_generation == 1 else second
            if commit.generation != expected_generation or commit.snapshot != expected_snapshot:
                raise RuntimeError(f"production V6 codec recovered unexpected {name} fixture")
        (scratch / f"{name}.raw").write_bytes(contents)
    return fixtures


def verify_guest(configuration, image, scratch, name, fixture, timeout):
    scratch.mkdir()
    generation, readonly = CASES[name]
    if generation is None:
        commands = [(b"fsinfo", b"No mounted volume")]
    else:
        directory = DEEP.encode("ascii")
        commands = [
            (b"fsinfo", b"Typed volume (read-only)"),
            (b"ls", b"generation.txt"),
            (b"ls " + directory, b"kernel.bin"),
            (b"ls " + directory, b"max.bin"),
            (b"cat generation.txt", f"Detached V6 generation {generation}.".encode("ascii")),
            (b"run verify-kernel.ivx " + directory + b"/kernel.bin", exit_status(73)),
            (b"run verify-full.ivx " + directory + b"/max.bin", exit_status(73)),
        ]
        if name == "generation-two":
            commands += [(b"grant /notes", b"Write denied"),
                         (b"write /notes/guard.txt altered", b"Write denied"),
                         (b"touch /notes/absent.txt", b"Write denied"),
                         (b"cat /notes/guard.txt", b"unchanged")]
    args = command(configuration, image, scratch, no_vga=True, data_fixture=fixture,
                   data_readonly=readonly, export_volume=True)
    trace = installed_session(args, commands, timeout, status=EXPORT_EXIT_STATUS)
    if (scratch / "data.raw").read_bytes() != fixture:
        raise RuntimeError(f"{name} boot changed detached V6 backing bytes")
    if any(marker in trace for marker in (b"INV panic:", b"INV loader error:", b"INV kernel error:")):
        raise RuntimeError(f"{name} emitted a loader or kernel error")
    (scratch / "serial.txt").write_bytes(trace)
    return trace


def verify_export_denied(configuration, image, scratch, source, fixture, timeout):
    qemu, code, variables = configuration
    destination = scratch / "denied.raw"
    args = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--image", str(image),
            "--volume", str(source), "--export-volume", str(destination),
            "--qemu", str(qemu), "--firmware-code", str(code), "--firmware-vars", str(variables)]
    result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout)
    error = result.stdout.lower()
    if (result.returncode != 2 or b"duplicate committed v6 generation" not in error
            or destination.exists() or source.read_bytes() != fixture):
        raise RuntimeError(f"the normal runner did not deny V6 export safely: {result.stdout!r}")
    return result.stdout


def check_detached_v6(configuration, scratch, console_image, clang, timeout, evidence):
    scratch.mkdir()
    directory = scratch / "fixtures"
    fixtures = prepare_fixtures(directory, clang)
    current = fixtures["generation-two"]
    invalid = fixtures["duplicate-generation"]
    denied = verify_export_denied(configuration, console_image, scratch,
                                  directory / "duplicate-generation.raw", invalid, timeout)
    traces = [verify_guest(configuration, console_image, scratch / name, name, fixture, timeout)
              for name, fixture in fixtures.items()]
    if evidence:
        (evidence / "v6-detached.raw").write_bytes(current)
        (evidence / "v6-detached.txt").write_bytes(denied + b"".join(traces))
    print("PASS detached V6 exact large-file reads, recovery, read-only write denial, and invalid export denial",
          flush=True)
