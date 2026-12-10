"""Assemble a real kernel unit in the guest, link it, and boot the result."""

from collections import Counter
from dataclasses import replace
from struct import unpack_from
import subprocess
import sys

from directory_volume import Entry, EntryType, recover_volume
from disk import write_disk
from installed_qemu import installed_session
from mkkernelpack import PROBE_FAILURE, PROBE_SUCCESS, kernel_source_pack
from native_assembler_qemu import exit_status
from native_memory_qemu import run_assembly_fixture
from native_raw_loader_qemu import BOOT_FAILURES
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from v6_publication_qemu import export_command
from volume_v6 import SLOT_STARTS, Snapshot, create_volume, recover_volume as recover_v6

from language.compiler import compile_source
from language.include_pack import decode_include_pack
from language.kernel_linker import decode_ivko, encode_bundle, link_ivko
from language.objectfile import OBJECT_HEADER, encode_object


PRIOR = b"Previous linked kernel.\n"
TARGET = "/notes/kernel.bin"
UNIT = "/notes/native.ivko"
PEER = "/notes/peer.ivko"
NOTE_DIRECTORY = Entry(2, 1, EntryType.DIRECTORY, "notes")


def file(object_id, name, data, parent=1):
    return Entry(object_id, parent, EntryType.FILE, name, data)


def build_tools(scratch, clang, timeout):
    scratch.mkdir()
    tools = []
    for name, options in (("assembler", ["--with-include"]), ("kernel_linker", [])):
        output = scratch / f"{name}.ivx"
        subprocess.run(
            [sys.executable, str(ROOT / "tools" / f"build_native_{name}.py"), str(output), "--clang", clang,
             *options],
            check=True, timeout=timeout,
        )
        tools.append(output.read_bytes())
    return tools


def run(program, source, target, auxiliary=None, *, status=0):
    command_line = f"run {program}.ivx {source} {target}"
    if auxiliary is not None:
        command_line += f" {auxiliary}"
    return command_line.encode("ascii"), exit_status(status)


def v6_session(configuration, scratch, console, entries, commands, generation, timeout):
    scratch.mkdir()
    source = scratch / "source.raw"
    output = scratch / "export.raw"
    initial = create_volume(Snapshot(entries, max(entry.object_id for entry in entries) + 1))
    source.write_bytes(initial)
    trace = installed_session(export_command(configuration, console, source, output), [
        (b"grant /notes", b"Write scope: /notes"), *commands,
    ], timeout)
    exported = output.read_bytes()
    saved = recover_v6(exported)
    if (saved.generation != generation or f"Exported generation {generation}".encode("ascii") not in trace
            or source.read_bytes() != initial):
        raise RuntimeError(f"{scratch.name} did not export only the requested V6 generations")
    (scratch / "serial.txt").write_bytes(trace)
    return saved.snapshot, trace


def verify_unit(raw, pack):
    unit = decode_ivko(raw)
    exports = dict(unit.exports)
    expected_exports = {"native_validate", "native_self_test", "native_bad_entry", "native_bad_entry_end",
                        "native_status", "native_status_end", "native_overflow", "native_overflow_end"}
    expected_imports = {"launch_admit", "vm_zero_frame", "process_exec", "frame_free"}
    if (unit.entry is not None or set(exports) != expected_exports or set(unit.imports) != expected_imports
            or Counter(name for _, name in unit.relocations) != dict.fromkeys(expected_imports, 1)):
        raise RuntimeError("the guest kernel unit did not retain its declarations or zero-filled call fixups")
    members = decode_include_pack(pack)
    if members["/kernel/native.inc"] != (ROOT / "kernel/native.inc").read_bytes():
        raise RuntimeError("the unit pack differs from the production kernel source")
    for name in ("status", "overflow"):
        source = (ROOT / "userland" / f"{name}.iv").read_text(encoding="utf-8")
        expected = compile_source(source)
        start, end = exports[f"native_{name}"], exports[f"native_{name}_end"]
        if unit.code[start:end] != expected or members[f"/{name}.ivx"] != expected:
            raise RuntimeError(f"the kernel unit changed the original embedded {name} IVX bytes")
    return unit


def check_chain(configuration, scratch, console, assembler, linker, pack, timeout):
    examples = ROOT / "language/examples"
    unit_source = (examples / "kernel-unit.asm").read_bytes()
    peer_source = (examples / "kernel-link-probe.asm").read_bytes()
    entries = (
        NOTE_DIRECTORY,
        file(3, "assembler.ivx", assembler),
        file(4, "linker.ivx", linker),
        file(5, "kernel.pack", pack),
        file(6, "kernel-unit.asm", unit_source),
        file(7, "kernel-link-probe.asm", peer_source),
        file(8, "native.ivko", b"", parent=2),
        file(9, "peer.ivko", b"", parent=2),
        file(10, "kernel.bin", PRIOR, parent=2),
    )
    swapped = run("linker", UNIT, TARGET, PEER, status=1)
    saved, trace = v6_session(configuration, scratch, console, entries, [
        run("assembler", "kernel-unit.asm", UNIT, status=1),
        run("assembler", "kernel-unit.asm", UNIT, "kernel.pack"),
        run("assembler", "kernel-link-probe.asm", PEER, "kernel.pack"),
        run("linker", PEER, TARGET, status=2),
        swapped,
        (b"run linker.ivx /notes/peer.ivko /notes/peer.ivko /notes/native.ivko",
         b"Cannot run file"),
        (b"run linker.ivx /notes/peer.ivko /notes/native.ivko /notes/native.ivko",
         b"Cannot run file"),
        (b"cat /notes/kernel.bin", PRIOR),
        (b"run /notes/native.ivko", b"Cannot run file"),
        run("linker", PEER, TARGET, UNIT),
        swapped,
    ], 4, timeout)
    unit_raw, peer_raw, kernel = (saved.lookup(path).data for path in (UNIT, PEER, TARGET))
    unit = verify_unit(unit_raw, pack)
    peer = decode_ivko(peer_raw)
    if (peer.entry != 16 or peer.imports != ("native_validate",)
            or tuple(name for _, name in peer.relocations) != ("native_validate", "native_validate")):
        raise RuntimeError("the guest peer lacks the IVK1 entry or both linked production-validator calls")
    wanted = entries[:6] + tuple(replace(entry, data=data)
                                 for entry, data in zip(entries[6:], (unit_raw, peer_raw, kernel)))
    if (saved != Snapshot(wanted, 11) or kernel != link_ivko(peer_raw, unit_raw)
            or unpack_from("<4sIII", kernel) != (b"IVK1", 1, len(kernel), 16)):
        raise RuntimeError("the V6 chain changed unrelated entries or diverged from hosted kernel link bytes")
    exported = (scratch / "export.raw").read_bytes()
    preceding = recover_v6(exported[:SLOT_STARTS[1]] + bytes(len(exported) - SLOT_STARTS[1]))
    if preceding.generation != 3 or preceding.snapshot != Snapshot(wanted[:-1] + (entries[-1],), 11):
        raise RuntimeError("V6 linking changed the preceding committed generation")
    return unit_raw, peer_raw, kernel, unit, peer, trace


def check_v5(configuration, scratch, console, linker, unit, peer, kernel, timeout):
    # The linker must reject a nonzero REL32 placeholder before replacing the destination.
    bad_unit = bytearray(unit)
    first_fixup = decode_ivko(unit).relocations[0][0]
    bad_unit[OBJECT_HEADER.size + first_fixup] = 1
    entries = (
        NOTE_DIRECTORY,
        file(3, "linker.ivx", linker),
        file(4, "peer.ivko", peer),
        file(5, "native.ivko", unit),
        file(6, "malformed.ivko", bytes(bad_unit)),
        file(7, "modules.ivkb", encode_bundle((unit,))),
        file(8, "kernel.bin", PRIOR, parent=2),
    )
    unsupported = run("linker", "peer.ivko", TARGET, "modules.ivkb", status=1)
    failed = run("linker", "peer.ivko", TARGET, "malformed.ivko", status=1)
    return run_assembly_fixture(
        configuration, scratch, console, timeout, entries, entries[:-1] + (replace(entries[-1], data=kernel),),
        2, [unsupported, failed, (b"cat /notes/kernel.bin", PRIOR),
            run("linker", "peer.ivko", TARGET, "native.ivko"), failed],
        [(b"ls /notes", b"kernel.bin")], version=5,
    )


def check_large(configuration, scratch, console, linker, unit, peer, timeout):
    # Place the first unit relocation across the 4 KiB staging seam.
    seam = 4094
    size = 65536
    head_size = seam - unit.relocations[0][0]
    head = b"IVKO" + encode_object(replace(peer, code=peer.code.ljust(head_size, b"\0")))[4:]
    module = b"IVKO" + encode_object(replace(unit, code=unit.code.ljust(size - head_size, b"\0")))[4:]
    expected = link_ivko(head, module)
    symbol = unit.relocations[0][1]
    if len(expected) != size or seam + 4 + unpack_from("<i", expected, seam)[0] != dict(peer.exports)[symbol]:
        raise RuntimeError("invalid full-size reference or REL32 seam")
    entries = (
        NOTE_DIRECTORY,
        file(3, "linker.ivx", linker),
        file(4, "peer.ivko", head),
        file(5, "native.ivko", module),
        file(6, "kernel.bin", PRIOR, parent=2),
    )
    saved, trace = v6_session(configuration, scratch, console, entries, [
        run("linker", "peer.ivko", TARGET, "native.ivko"),
    ], 2, timeout)
    if saved != Snapshot(entries[:-1] + (replace(entries[-1], data=expected),), 7):
        raise RuntimeError("the V6 linker did not publish the exact 65,536-byte kernel")
    return saved.lookup(TARGET).data, trace


def boot_kernel(configuration, scratch, efi, kernel, timeout, *, success=PROBE_SUCCESS, failure=PROBE_FAILURE):
    scratch.mkdir()
    disk = scratch / "invariant-os.img"
    write_disk(disk, efi, kernel, exclusive=True)
    result = subprocess.run(
        command(configuration, disk, scratch, no_vga=True, export_volume=True),
        input=b"", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
    )
    (scratch / "serial.txt").write_bytes(result.stdout)
    if result.returncode != EXPORT_EXIT_STATUS or any(
            marker in result.stdout for marker in (*BOOT_FAILURES, failure)):
        raise RuntimeError(f"linked IVK1 did not boot: {result.stdout!r}")
    cursor = 0
    for marker in (b"INV loader: UEFI x86-64 entry", b"INV loader: KERNEL.BIN validated", success):
        position = result.stdout.find(marker, cursor)
        if position < 0:
            raise RuntimeError(f"linked IVK1 boot did not reach {marker!r}")
        cursor = position + len(marker)
    return result.stdout


def check_native_ivko(configuration, scratch, console_image, clang, timeout, evidence, *, efi=None):
    scratch.mkdir()
    if efi is None:
        _, prior = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = prior.lookup("/notes/BOOTX64.EFI").data
    assembler, linker = build_tools(scratch / "tools", clang, timeout)
    pack = kernel_source_pack()
    chain = scratch / "chain"
    v5 = scratch / "v5"
    large = scratch / "full"
    unit_raw, peer_raw, kernel, unit, peer, chain_trace = check_chain(
        configuration, chain, console_image, assembler, linker, pack, timeout,
    )
    v5_trace = check_v5(configuration, v5, console_image, linker, unit_raw, peer_raw, kernel, timeout)
    full, large_trace = check_large(configuration, large, console_image, linker, unit, peer, timeout)
    chain_boot = boot_kernel(configuration, scratch / "chain-boot", efi, kernel, timeout)
    large_boot = boot_kernel(configuration, scratch / "full-boot", efi, full, timeout)
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        for name, data in {
            "native-kernel-linker.ivx": linker,
            "native-ivko.pack": pack,
            "native-ivko-unit.ivko": unit_raw,
            "native-ivko-peer.ivko": peer_raw,
            "native-ivko-kernel.bin": kernel,
            "native-ivko-full.bin": full,
            "native-ivko.txt": chain_trace + v5_trace + large_trace + chain_boot + large_boot,
        }.items():
            (evidence / name).write_bytes(data)
        for label, path in (("chain", chain), ("v5", v5), ("full", large)):
            (evidence / f"native-ivko-{label}-seed.raw").write_bytes((path / "source.raw").read_bytes())
            (evidence / f"native-ivko-{label}-export.raw").write_bytes((path / "export.raw").read_bytes())
    print("PASS native IVKO assembles the real kernel unit, links exact V5 and V6 kernels, "
          "and boots the validator from compact and 65,536-byte images", flush=True)
