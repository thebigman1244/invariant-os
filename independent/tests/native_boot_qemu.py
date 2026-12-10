"""Boot exact EFI and IVK1 files produced by native tools in QEMU."""

from dataclasses import replace
from struct import unpack_from
import subprocess
import sys

from build import assemble_kernel, pe32_plus
from directory_volume import LARGE_SLOT_SIZE, Entry, EntryType, recover_volume
from disk import write_disk
from native_assembler_qemu import exit_status
from native_memory_qemu import run_assembly_fixture
from native_raw_loader_qemu import BOOT_FAILURES, SOURCE, boot_efi_loader, loader_pack
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command

from language.assembler import assemble_raw
from language.include_pack import encode_include_pack


PROBE = ROOT / "tests/native_boot_handoff.asm"
HANDOFF_OK = b"INV guest-built kernel probe: handoff validated"
HANDOFF_BAD = b"INV guest-built kernel probe: invalid handoff"


def guest_file(identity, name, data, *, parent=1):
    return Entry(identity, parent, EntryType.FILE, name, data)


def native_boot_tools(scratch, clang, timeout):
    scratch.mkdir()
    prefix = [sys.executable]
    assembler = scratch / "assembler.ivx"
    wrapper = scratch / "native-pe.ivx"
    for builder, target, options in (
        ("build_native_assembler.py", assembler, ["--with-include"]),
        ("build_native_pe.py", wrapper, []),
    ):
        subprocess.run(prefix + [str(ROOT / "tools" / builder), str(target), "--clang", clang] + options,
                       check=True, timeout=timeout)
    return assembler.read_bytes(), wrapper.read_bytes()


def wrap(source, target, status=0):
    return f"run native-pe.ivx {source} /notes/{target}".encode("ascii"), exit_status(status)


def check_efi_chain(configuration, scratch, console, assembler, wrapper, timeout):
    pack = loader_pack()
    raw = assemble_raw(SOURCE, include_pack=pack)
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        guest_file(3, "assembler.ivx", assembler),
        guest_file(4, "native-pe.ivx", wrapper),
        guest_file(5, "loader.asm", SOURCE.encode("ascii")),
        guest_file(6, "sources.pack", pack),
    )
    staged_raw = guest_file(7, "loader.bin", b"previous loader", parent=2)
    staged_efi = guest_file(8, "BOOTX64.EFI", b"previous EFI application", parent=2)
    produced_raw = replace(staged_raw, data=raw)
    produced_efi = replace(staged_efi, data=pe32_plus(raw))
    trace = run_assembly_fixture(
        configuration, scratch, console, timeout, inputs + (staged_raw, staged_efi),
        inputs + (produced_raw, produced_efi), 3, [
            (b"run assembler.ivx loader.asm /notes/loader.bin sources.pack", exit_status(0)),
            (b"run native-pe.ivx /notes/loader.bin", exit_status(2)),
            wrap("/notes/loader.bin", staged_efi.name),
        ], [], version=5,
    )
    exported = (scratch / "export.raw").read_bytes()
    active, current = recover_volume(exported)
    older = bytearray(exported)
    footer = active.offset + LARGE_SLOT_SIZE
    older[footer:footer + 8] = bytes(8)
    previous, prior = recover_volume(older)
    if previous.generation != 2 or prior.entries != inputs + (produced_raw, staged_efi):
        raise RuntimeError("guest EFI wrapping changed the preceding committed generation")
    return current.lookup("/notes/loader.bin").data, current.lookup("/notes/BOOTX64.EFI").data, trace


def check_pe_limits(configuration, scratch, console, wrapper, timeout):
    maximum = bytes(range(256)) * 60
    old = guest_file(7, "result.efi", b"previous EFI application", parent=2)
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        guest_file(3, "native-pe.ivx", wrapper),
        guest_file(4, "max.bin", maximum),
        guest_file(5, "oversize.bin", maximum + b"\x01"),
        guest_file(6, "empty.bin", b""),
    )
    wrapped = replace(old, data=pe32_plus(maximum))
    trace = run_assembly_fixture(
        configuration, scratch, console, timeout, inputs + (old,), inputs + (wrapped,), 2, [
            wrap("empty.bin", old.name, 1),
            (b"cat /notes/result.efi", old.data),
            wrap("max.bin", old.name),
            wrap("oversize.bin", old.name, 1),
        ], [], version=5,
    )
    if len(wrapped.data) != 16384:
        raise RuntimeError("maximum-size PE wrapping did not exercise all four output slices")
    return trace


def check_handoff_image(configuration, scratch, console, assembler, timeout):
    source = PROBE.read_text(encoding="ascii")
    pack = encode_include_pack({path: (ROOT / path).read_bytes()
                                for path in ("boot/abi.inc", "boot/serial.inc")})
    expected = assemble_raw(source, include_pack=pack)
    if unpack_from("<4sIII", expected) != (b"IVK1", 1, len(expected), 16):
        raise RuntimeError("invalid hosted IVK1 reference")
    bad = source.replace("    cli\n", "    jmp image_end\n    cli\n", 1)
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        guest_file(3, "assembler.ivx", assembler),
        guest_file(4, "kernel.asm", source.encode("ascii")),
        guest_file(5, "sources.pack", pack),
        guest_file(6, "terminal-branch.asm", bad.encode("ascii")),
    )
    old = guest_file(7, "KERNEL.BIN", b"previous kernel", parent=2)
    fail = (b"run assembler.ivx terminal-branch.asm /notes/KERNEL.BIN sources.pack", exit_status(1))
    trace = run_assembly_fixture(
        configuration, scratch, console, timeout, inputs + (old,),
        inputs + (replace(old, data=expected),), 2, [
            fail,
            (b"cat /notes/KERNEL.BIN", old.data),
            (b"run assembler.ivx kernel.asm /notes/KERNEL.BIN sources.pack", exit_status(0)),
            fail,
        ], [], version=5,
    )
    _, saved = recover_volume((scratch / "export.raw").read_bytes())
    return saved.lookup("/notes/KERNEL.BIN").data, trace


def boot_handoff(configuration, scratch, efi, probe, timeout):
    scratch.mkdir()
    disk = scratch / "invariant-os.img"
    write_disk(disk, efi, probe)
    result = subprocess.run(
        command(configuration, disk, scratch, no_vga=True, export_volume=True),
        input=b"", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
    )
    if result.returncode != EXPORT_EXIT_STATUS or any(
            marker in result.stdout for marker in (*BOOT_FAILURES, HANDOFF_BAD)):
        raise RuntimeError(f"guest-produced EFI/IVK1 boot failed: {result.stdout!r}")
    cursor = 0
    for marker in (b"INV loader: UEFI x86-64 entry", b"INV loader: KERNEL.BIN validated", HANDOFF_OK):
        position = result.stdout.find(marker, cursor)
        if position < 0:
            raise RuntimeError(f"guest-produced EFI/IVK1 did not reach {marker!r}")
        cursor = position + len(marker)
    return result.stdout


def check_native_boot(configuration, scratch, console, clang, timeout, evidence):
    scratch.mkdir()
    assembler, wrapper = native_boot_tools(scratch / "tools", clang, timeout)
    chain = scratch / "chain"
    handoff = scratch / "handoff"
    raw, efi, chain_trace = check_efi_chain(configuration, chain, console, assembler, wrapper, timeout)
    limits_trace = check_pe_limits(configuration, scratch / "limits", console, wrapper, timeout)
    probe, handoff_trace = check_handoff_image(configuration, handoff, console, assembler, timeout)
    kernel = assemble_kernel(clang, scratch, console=True)
    _, console_trace = boot_efi_loader(configuration, scratch / "efi-boot", efi, kernel, timeout)
    probe_trace = boot_handoff(configuration, scratch / "probe-boot", efi, probe, timeout)

    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        for name, payload in {
            "native-pe.ivx": wrapper,
            "native-boot-chain.bin": raw,
            "native-boot-chain.efi": efi,
            "native-boot-chain-seed.raw": (chain / "source.raw").read_bytes(),
            "native-boot-chain-export.raw": (chain / "export.raw").read_bytes(),
            "native-boot-chain.txt": chain_trace + limits_trace + console_trace,
            "native-boot-handoff.bin": probe,
            "native-boot-handoff-seed.raw": (handoff / "source.raw").read_bytes(),
            "native-boot-handoff-export.raw": (handoff / "export.raw").read_bytes(),
            "native-boot-handoff.txt": handoff_trace + probe_trace,
        }.items():
            (evidence / name).write_bytes(payload)
    print("PASS guest assembles and wraps the original EFI loader and boots a guest-built IVK1 handoff probe",
          flush=True)
