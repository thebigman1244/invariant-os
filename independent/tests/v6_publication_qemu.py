"""Verify scoped V6 publication through the launcher and an interrupted commit."""

from dataclasses import replace
import os
import signal
import subprocess
import sys
from time import monotonic, sleep
from zlib import crc32

from build import assemble
from console_qemu import PROMPT
from directory_volume import Entry, EntryType
from installed_qemu import installed_session
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from v6_detached_qemu import byte_probe, pattern
from volume_v6 import (CHECKSUM_FIRST, FOOTER, FOOTER_MAGIC, FOOTER_SECTOR, MARKER,
                       SECTOR, SLOT_BYTES, SLOT_STARTS, Snapshot, encode_slot, recover_volume)


TARGET = "/notes/target.bin"
PRIOR = b"Prior V6 destination.\n"
UNRELATED = b"Unrelated V6 file retained.\n"
SEED = 107
PUBLICATION_BATCH = 8
RUN_COPY = f"run v6-copy.ivx input.bin {TARGET}".encode("ascii")
STEM = "v6-publication"


def publication_volume(writer, writer_name, verifier, contents, *, prior_slot):
    active = Snapshot((
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, writer_name, writer),
        Entry(4, 1, EntryType.FILE, "input.bin", contents),
        Entry(5, 2, EntryType.FILE, "target.bin", PRIOR),
        Entry(6, 2, EntryType.FILE, "unchanged.txt", UNRELATED),
        Entry(7, 1, EntryType.FILE, "verify.ivx", verifier),
    ), 8)
    previous = Snapshot((Entry(2, 1, EntryType.FILE, "previous.txt", b"Previous V6 generation.\n"),), 3)
    inactive = encode_slot(previous, 1, 1) if prior_slot else bytes(SLOT_BYTES)
    return MARKER + encode_slot(active, 0, 2) + inactive, active


def replaced(snapshot, contents):
    return replace(snapshot, entries=tuple(
        replace(entry, data=contents) if entry.object_id == 5 else entry for entry in snapshot.entries
    ))


def export_command(configuration, image, source, destination):
    qemu, firmware, variables = configuration
    return [sys.executable, str(ROOT / "tools/run_qemu.py"), "--image", str(image),
            "--volume", str(source), "--export-volume", str(destination),
            "--qemu", str(qemu), "--firmware-code", str(firmware), "--firmware-vars", str(variables)]


def cold_reopen(configuration, scratch, image, volume, checks, timeout):
    scratch.mkdir()
    args = command(configuration, image, scratch, no_vga=True, data_fixture=volume,
                   data_readonly=True, export_volume=True)
    transcript = installed_session(args, [(b"fsinfo", b"Typed volume (read-only)"), *checks,
                                          (b"cat /notes/unchanged.txt", UNRELATED)], timeout,
                                  status=EXPORT_EXIT_STATUS)
    if (scratch / "data.raw").read_bytes() != volume:
        raise RuntimeError("the cold read-only V6 mount changed backing bytes")
    return transcript


def check_copy(configuration, scratch, image, writer, clang, timeout, size):
    scratch.mkdir()
    contents = pattern(size, SEED)
    verifier = byte_probe(scratch, clang, size, SEED)
    seed, before = publication_volume(writer, "v6-copy.ivx", verifier, contents, prior_slot=True)
    source = scratch / "source.raw"
    export = scratch / "export.raw"
    source.write_bytes(seed)
    trace = installed_session(export_command(configuration, image, source, export), [
        (RUN_COPY, b"Cannot run file"),
        (b"cat /notes/target.bin", PRIOR),
        (b"grant /notes", b"Write scope: /notes"),
        (RUN_COPY, exit_status(0)),
        (b"cat /notes/unchanged.txt", UNRELATED),
    ], timeout)
    exported = export.read_bytes()
    active = recover_volume(exported)
    if (b"Exported generation 3" not in trace or active.generation != 3
            or active.snapshot != replaced(before, contents) or source.read_bytes() != seed
            or exported[:SLOT_STARTS[1]] != seed[:SLOT_STARTS[1]]):
        raise RuntimeError(f"{size}-byte V6 publication changed the old slot, unrelated bytes, or output")
    return trace + cold_reopen(configuration, scratch / "cold", image, exported, [
        (f"run verify.ivx {TARGET}".encode("ascii"), exit_status(73)),
    ], timeout)


def held_writer(scratch, clang, size):
    path = scratch / "held-writer.s"
    steps = (FOOTER_SECTOR + PUBLICATION_BATCH - 1) // PUBLICATION_BATCH
    path.write_text(f""".intel_syntax noprefix
.text
.equ SIZE, {size}
.equ WINDOW, 0x40004000
image:
    .ascii "IVX2"
    .long 2, image_end - image, start - image, 1
start:
    mov r12, rdi
    mov rdi, rsi
    mov esi, SIZE
    mov rdx, r12
    mov eax, 45
    int 0x80
    test rax, rax
    jle fail
    mov r15, rax
    xor r14d, r14d
page:
    mov rdi, r12
    mov esi, r14d
    mov edx, WINDOW
    mov r10d, 4096
    mov eax, 13
    int 0x80
    cmp rax, 4096
    jne fail
    mov rdi, r15
    mov esi, WINDOW
    mov edx, 4096
    mov r10d, r14d
    mov eax, 46
    int 0x80
    cmp rax, 4096
    jne fail
    add r14d, 4096
    cmp r14d, SIZE
    jb page

    mov ebx, {steps}
prepare:
    mov eax, 47
    mov rdi, r15
    int 0x80
    cmp rax, 1
    jne fail
    dec ebx
    jnz prepare

    # Stop before the separate footer call while the task still owns the transaction.
hold:
    mov eax, 8
    mov edi, 100
    int 0x80
    jmp hold
fail:
    mov eax, 1
    mov edi, 1
    int 0x80
    ud2
image_end:
""", encoding="ascii")
    return assemble(path, clang, scratch)


def await_runner(process, condition, description, serial, timeout):
    deadline = monotonic() + timeout
    while monotonic() < deadline and process.poll() is None:
        if condition():
            return
        sleep(0.02)
    raise RuntimeError(f"did not reach {description}: {serial.read_bytes()!r}")


def interrupt_export(configuration, scratch, image, source, export, timeout):
    runner_tmp = scratch / "runner-tmp"
    runner_tmp.mkdir()
    serial = scratch / "interrupted.txt"
    args = export_command(configuration, image, source, export)
    with serial.open("wb") as output, subprocess.Popen(
        args, env=dict(os.environ, TMPDIR=str(runner_tmp)), start_new_session=True,
        stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT,
    ) as process:
        try:
            await_runner(process, lambda: PROMPT in serial.read_bytes(), "console prompt", serial, timeout)
            process.stdin.write(b"grant /notes\r")
            process.stdin.flush()
            await_runner(process, lambda: b"Write scope: /notes" in serial.read_bytes(),
                         "V6 write scope", serial, timeout)
            backing, = runner_tmp.glob("invariant-qemu-*/data.raw")
            last_table = SLOT_STARTS[1] + (FOOTER_SECTOR - 1) * SECTOR
            process.stdin.write(f"run held-writer.ivx input.bin {TARGET}\r".encode("ascii"))
            process.stdin.flush()
            with backing.open("rb", buffering=0) as data:
                def complete_body():
                    data.seek(last_table)
                    return any(data.read(SECTOR))

                await_runner(process, complete_body, "last inactive checksum sector", serial, timeout)
            if b"Exit status" in serial.read_bytes():
                raise RuntimeError("the held V6 writer exited before the interruption")
            os.killpg(process.pid, signal.SIGKILL)
            if process.wait(timeout=timeout) != -signal.SIGKILL:
                raise RuntimeError("the V6 launcher did not terminate through the forced interruption")
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    return backing.read_bytes(), serial.read_bytes()


def check_interruption(configuration, scratch, image, clang, timeout):
    scratch.mkdir()
    size = 65536
    contents = pattern(size, SEED)
    writer = held_writer(scratch, clang, size)
    seed, before = publication_volume(writer, "held-writer.ivx", b"", contents, prior_slot=False)
    source = scratch / "source.raw"
    export = scratch / "must-not-exist.raw"
    source.write_bytes(seed)
    stopped, trace = interrupt_export(configuration, scratch, image, source, export, timeout)
    active = recover_volume(stopped)
    footer = SLOT_STARTS[1] + FOOTER_SECTOR * SECTOR
    if (export.exists() or source.read_bytes() != seed or active.generation != 2 or active.snapshot != before
            or stopped[:SLOT_STARTS[1]] != seed[:SLOT_STARTS[1]] or stopped[footer:] != bytes(SECTOR)):
        raise RuntimeError("interrupted V6 export changed the source, active slot, footer, or destination")

    # Verify a complete staged body without publishing or changing this disk.
    table = SLOT_STARTS[1] + CHECKSUM_FIRST * SECTOR
    candidate_footer = FOOTER.pack(FOOTER_MAGIC, 1, 3, crc32(stopped[table:footer]))
    candidate_footer += crc32(candidate_footer).to_bytes(4, "little")
    candidate = recover_volume(stopped[:footer] + candidate_footer.ljust(SECTOR, b"\0"))
    if candidate.generation != 3 or candidate.snapshot != replaced(before, contents):
        raise RuntimeError("the interruption did not reach a complete unpublished V6 slot")

    (scratch / "stopped.raw").write_bytes(stopped)
    return trace + b"\nQEMU interrupted before V6 footer publication. No export created.\n" + cold_reopen(
        configuration, scratch / "cold", image, stopped, [(b"cat /notes/target.bin", PRIOR)], timeout,
    )


def check_v6_publication(configuration, scratch, console_image, clang, timeout, evidence):
    scratch.mkdir()
    tool = scratch / "v6-copy.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_v6_copy.py"), str(tool), "--clang", clang],
                   check=True, timeout=timeout)
    writer = tool.read_bytes()
    traces = [check_copy(configuration, scratch / str(size), console_image, writer, clang, timeout, size)
              for size in (39623, 65536)]
    interrupted = scratch / "interrupted"
    traces.append(check_interruption(configuration, interrupted, console_image, clang, timeout))
    if evidence:
        (evidence / "v6-copy.ivx").write_bytes(writer)
        (evidence / f"{STEM}.txt").write_bytes(b"".join(traces))
        for size in (39623, 65536):
            pair = scratch / str(size)
            (evidence / f"{STEM}-{size}-seed.raw").write_bytes((pair / "source.raw").read_bytes())
            (evidence / f"{STEM}-{size}-export.raw").write_bytes((pair / "export.raw").read_bytes())
        (evidence / f"{STEM}-interrupted.raw").write_bytes((interrupted / "stopped.raw").read_bytes())
    print("PASS V6 streamed publication exports exact large files, reopens cold, and preserves "
          "the active generation on pre-footer interruption", flush=True)
