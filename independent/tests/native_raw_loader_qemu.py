"""Boot the original UEFI loader assembled by a guest from a scoped V5 pack."""

from dataclasses import replace
from pathlib import Path
import subprocess
import sys

from build import assemble, assemble_kernel, pe32_plus
from directory_volume import LARGE_SLOT_SIZE, Entry, EntryType, Snapshot, create_volume, recover_volume
from disk import write_disk
from installed_qemu import installed_session
from native_assembler_qemu import exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command

from language.assembler import assemble_raw
from language.include_pack import encode_include_pack


SOURCE = '.raw\n.entry uefi_entry\n.include "boot/uefi.s"\n'
SOURCES = ("boot/uefi.s", "boot/abi.inc", "boot/serial.inc")
TARGET = "/notes/loader.bin"
PREVIOUS = b"Previous loader output.\n"
STEM = "native-assembler-raw-loader"
BOOT_MARKERS = (
    b"INV loader: UEFI x86-64 entry",
    b"INV loader: KERNEL.BIN validated",
    b"Invariant OS 0.2.0 development | original kernel | boot services exited",
    b"INV kernel: GDT/TSS/IDT ready",
    b"invariant> version",
    b"invariant> help",
    b"INV console: closed",
    b"INV kernel: idle (CLI/HLT)",
)
BOOT_FAILURES = (b"INV loader error:", b"INV panic:", b"INV kernel error:",
                 b"INV tasks error:")


def loader_pack():
    return encode_include_pack({f"/{name}": (ROOT / name).read_bytes() for name in SOURCES})


def prepare_clang_loader(scratch, clang):
    scratch.mkdir()
    raw = assemble(ROOT / "boot/uefi.s", clang, scratch)
    kernel = assemble_kernel(clang, scratch, console=True)
    (scratch / "clang-loader.bin").write_bytes(raw)
    (scratch / "KERNEL.BIN").write_bytes(kernel)
    return raw, kernel


def boot_wrapped_loader(configuration, scratch, raw, kernel, timeout):
    if not raw.startswith(bytes.fromhex("53 56 57")) or len(raw) <= 256:
        raise RuntimeError("expected a headerless loader starting at the original UEFI entry")
    wrapped = pe32_plus(raw)
    if wrapped[512:512 + len(raw)] != raw:
        raise RuntimeError("PE wrapping altered the loader payload")
    return boot_efi_loader(configuration, scratch, wrapped, kernel, timeout)


def boot_efi_loader(configuration, scratch, efi, kernel, timeout):
    scratch.mkdir()
    (scratch / "BOOTX64.EFI").write_bytes(efi)
    image = scratch / "invariant-os.img"
    write_disk(image, efi, kernel)
    session = scratch / "session"
    session.mkdir()
    transcript = installed_session(
        command(configuration, image, session, no_vga=True, export_volume=True),
        [(b"version", b"Invariant OS 0.2.0"), (b"help", b"help version fsinfo exit")],
        timeout, status=EXPORT_EXIT_STATUS,
    )
    cursor = 0
    for marker in BOOT_MARKERS:
        position = transcript.find(marker, cursor)
        if position < 0:
            raise RuntimeError(f"{scratch.name} did not reach {marker.decode('ascii')!r}")
        cursor = position + len(marker)
    if any(marker in transcript for marker in BOOT_FAILURES):
        raise RuntimeError(f"{scratch.name} emitted a loader, kernel, or task failure")
    (scratch / "boot.txt").write_bytes(transcript)
    return image, transcript


def compile_command(name, status=0):
    return f"run assembler.ivx {name} {TARGET} sources.pack".encode("ascii"), exit_status(status)


def guest_assemble_loader(configuration, scratch, image, assembler, pack, timeout):
    scratch.mkdir()
    source = scratch / "seed.raw"
    exported = scratch / "export.raw"
    named = SOURCE.replace("uefi_entry", "serial_init")
    missing = SOURCE.replace("uefi_entry", "missing_raw_entry")
    target = Entry(8, 2, EntryType.FILE, "loader.bin", PREVIOUS)
    entries = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", assembler),
        Entry(4, 1, EntryType.FILE, "loader.asm", SOURCE.encode("ascii")),
        Entry(5, 1, EntryType.FILE, "sources.pack", pack),
        Entry(6, 1, EntryType.FILE, "nonzero-entry.asm", named.encode("ascii")),
        Entry(7, 1, EntryType.FILE, "missing-entry.asm", missing.encode("ascii")),
        target,
    )
    seed = create_volume(Snapshot(entries, 9, version=5))
    source.write_bytes(seed)
    qemu, firmware, variables = configuration
    args = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
            "--firmware-code", str(firmware), "--firmware-vars", str(variables),
            "--image", str(image), "--volume", str(source), "--export-volume", str(exported)]
    prior = f"cat {TARGET}".encode("ascii"), PREVIOUS
    transcript = installed_session(args, [
        (b"grant /notes", b"Write scope: /notes"),
        prior,
        compile_command("nonzero-entry.asm", 1),
        prior,
        compile_command("missing-entry.asm", 1),
        prior,
        compile_command("loader.asm"),
        compile_command("nonzero-entry.asm", 1),
        compile_command("missing-entry.asm", 1),
    ], timeout)
    older = bytearray(exported.read_bytes())
    slot, saved = recover_volume(older)
    raw = saved.lookup(TARGET).data
    expected = Snapshot(entries[:-1] + (replace(target, data=raw),), 9, version=5)
    if slot.generation != 2 or saved != expected or raw == PREVIOUS or source.read_bytes() != seed:
        raise RuntimeError("raw assembly changed the seed, failed to preserve scoped files, or published a rejection")
    footer = slot.offset + LARGE_SLOT_SIZE
    older[footer:footer + 8] = bytes(8)
    if recover_volume(older) != recover_volume(seed):
        raise RuntimeError("raw assembly did not preserve the prior volume generation")
    (scratch / "assembly.txt").write_bytes(transcript)
    (scratch / "guest-loader.bin").write_bytes(raw)
    return raw, transcript


def check_native_raw_loader(configuration, scratch, clang, timeout, evidence, *, assembler=None):
    scratch.mkdir()
    raw_clang, kernel = prepare_clang_loader(scratch / "clang", clang)
    control, trace_clang = boot_wrapped_loader(configuration, scratch / "clang-boot", raw_clang, kernel, timeout)
    pack = loader_pack()
    if assembler is None:
        assembler = scratch / "assembler.ivx"
        subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(assembler),
                        "--clang", clang, "--with-include"], check=True, timeout=timeout)
    guest_case = scratch / "guest-assembly"
    raw_guest, trace_assembly = guest_assemble_loader(configuration, guest_case, control,
                                                      Path(assembler).read_bytes(), pack, timeout)
    result = scratch / "guest-boot"
    _, trace_guest = boot_wrapped_loader(configuration, result, raw_guest, kernel, timeout)

    raw_hosted = assemble_raw(SOURCE, include_pack=pack)
    (scratch / "hosted-loader.bin").write_bytes(raw_hosted)
    if raw_guest != raw_hosted:
        raise RuntimeError("guest and hosted differ after the native loader passed its boot test")

    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / f"{STEM}.txt").write_bytes(trace_clang + trace_assembly + trace_guest)
        (evidence / f"{STEM}.asm").write_text(SOURCE, encoding="ascii")
        (evidence / f"{STEM}.pack").write_bytes(pack)
        (evidence / f"{STEM}.bin").write_bytes(raw_guest)
        (evidence / f"{STEM}.efi").write_bytes((result / "BOOTX64.EFI").read_bytes())
        (evidence / f"{STEM}-seed.raw").write_bytes((guest_case / "seed.raw").read_bytes())
        (evidence / f"{STEM}-export.raw").write_bytes((guest_case / "export.raw").read_bytes())
    print("PASS native raw assembler rebuilds the original UEFI loader and boots through the "
          "kernel and interactive console", flush=True)
