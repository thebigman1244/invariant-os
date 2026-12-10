"""Build and execute mixed-version IVKO objects in a V6 session."""

from dataclasses import replace
from struct import unpack_from
import subprocess
import sys

from directory_volume import recover_volume
from mkkernelpack import kernel_source_pack
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, boot_kernel, build_tools, file, run, v6_session
from run_qemu import ROOT
from volume_v6 import Snapshot

from language.include_pack import decode_include_pack, encode_include_pack
from language.kernel_linker import KernelObject, Kind, RELOCATION_LIMIT, Relocation, V2_RELOCATION, decode_bundle, decode_ivko, encode_bundle, encode_ivko, link_ivko

SUCCESS = b"INV IVKO v2: relocated addresses and signed differences passed"
FAILURE = b"INV IVKO v2: relocation execution failed"
HEAD = "/notes/head.ivko"
TARGET = "/notes/target.ivko"
SERIAL = "/notes/serial.ivko"
BUNDLE = "/notes/probe.ivkb"
IMAGE = "/notes/kernel.bin"


def source_pack():
    files = decode_include_pack(kernel_source_pack(full_serial=True))
    files["/messages/relocations-ok.bin"] = SUCCESS + b"\r\n\0"
    files["/messages/relocations-bad.bin"] = FAILURE + b"\r\n\0"
    return encode_include_pack(files)


def guest_chain(configuration, scratch, console, assembler, linker, bundler, timeout):
    examples = ROOT / "language/examples"
    sources = ("kernel-relocation-probe.asm", "kernel-relocation-target.asm", "kernel-serial-unit.asm")
    names = ("head.asm", "target.asm", "serial.asm")
    inputs = (
        NOTE_DIRECTORY,
        file(3, "assembler.ivx", assembler),
        file(4, "linker.ivx", linker),
        file(5, "bundler.ivx", bundler),
        file(6, "probe.pack", source_pack()),
        *(file(index, name, (examples / source).read_bytes())
          for index, (name, source) in enumerate(zip(names, sources), 7)),
    )
    paths = (HEAD, TARGET, SERIAL, BUNDLE, IMAGE)
    outputs = tuple(file(index, path.rsplit("/", 1)[1], PRIOR, parent=2)
                    for index, path in enumerate(paths, 10))
    saved, trace = v6_session(configuration, scratch, console, inputs + outputs, [
        run("assembler", "head.asm", HEAD, "probe.pack"),
        run("assembler", "target.asm", TARGET),
        run("assembler", "serial.asm", SERIAL, "probe.pack"),
        run("bundler", TARGET, BUNDLE, SERIAL),
        run("linker", HEAD, IMAGE, BUNDLE),
    ], 6, timeout)
    artifacts = tuple(saved.lookup(path).data for path in paths)
    head_raw, target_raw, serial_raw, bundle, image = artifacts
    head, target = decode_ivko(head_raw), decode_ivko(target_raw)
    differences = [(item.lhs, item.rhs) for item in head.relocations if item.kind == Kind.DIFF32]
    addresses = [item.lhs for item in head.relocations if item.kind == Kind.LEA32]
    if (head.version != 2 or target.version != 2 or dict(head.exports) != {"image_start": 0}
            or differences != [("target", 0), (0, "target"), ("target_end", "target")]
            or addresses != ["target", "target_end"]
            or dict(target.exports) != {"target": 0, "target_end": len(target.code), "worker": 4}):
        raise RuntimeError("the guest assembler emitted unexpected IVKO v2 relocations")
    expected = inputs + tuple(replace(entry, data=data) for entry, data in zip(outputs, artifacts))
    if (saved != Snapshot(expected, 15) or bundle != encode_bundle((target_raw, serial_raw))
            or image != link_ivko(head_raw, bundle)):
        raise RuntimeError("the guest V2 archive or IVK1 diverged from the hosted reference")
    return artifacts, trace


def relocation_bounds(configuration, scratch, console, linker, head, members, timeout):
    bundle = encode_bundle(members)
    seam = 4094
    padded = encode_ivko(replace(head, code=head.code.ljust(seam + 4, b"\0"),
                                 relocations=(*head.relocations, Relocation(seam, Kind.DIFF32, 0, "target"))))
    expected = link_ivko(padded, bundle)
    if unpack_from("<i", expected, seam)[0] != -(seam + 4):
        raise RuntimeError("expected a negative signed relocation across the staging seam")
    fixups = tuple(Relocation(seam + 4 * index, Kind.DIFF32, 0, "target")
                   for index in range(RELOCATION_LIMIT - len(head.relocations)))
    padded_code = head.code.ljust(fixups[-1].offset + 4, b"\0")
    at_limit = encode_ivko(replace(head, code=padded_code, relocations=(*head.relocations, *fixups)))
    used = len(padded_code) + sum(len(module.code) for module in decode_bundle(bundle))
    padding = encode_ivko(KernelObject(bytes(65536 - used)))
    full_bundle = encode_bundle((*members, padding))
    full = link_ivko(at_limit, full_bundle)
    if len(full) != 65536:
        raise RuntimeError("expected an exact 65,536-byte linked image")

    variants = []
    for name, offset, value in (("kind.ivko", 2, 7), ("flags.ivko", 3, 4), ("import.ivko", 6, 255)):
        raw = bytearray(padded)
        raw[len(raw) - V2_RELOCATION.size + offset] = value
        variants.append((name, bytes(raw)))
    header = Relocation(8, Kind.DIFF32, "target", 0)
    variants.append(("header.ivko", encode_ivko(replace(head, relocations=(header, *head.relocations)))))
    bad_calls = tuple(replace(item, lhs="target_end") if item.kind == Kind.CALL32 and item.lhs == "worker" else item
                      for item in head.relocations)
    variants.append(("call-end.ivko", encode_ivko(replace(head, relocations=bad_calls))))
    inputs = (
        NOTE_DIRECTORY,
        file(3, "linker.ivx", linker),
        file(4, "probe.ivkb", bundle),
        file(5, "padded.ivko", padded),
        *(file(index, name, raw) for index, (name, raw) in enumerate(variants, 6)),
    )
    inputs += (file(11, "limit.ivko", at_limit), file(12, "limit.ivkb", full_bundle))
    outputs = (file(13, "kernel.bin", PRIOR, parent=2), file(14, "limit.bin", PRIOR, parent=2))
    saved, trace = v6_session(configuration, scratch, console, inputs + outputs, [
        run("linker", "padded.ivko", IMAGE, "probe.ivkb"),
        run("linker", "limit.ivko", "/notes/limit.bin", "limit.ivkb"),
        *(run("linker", name, IMAGE, "probe.ivkb", status=1) for name, _ in variants),
    ], 3, timeout)
    wanted = inputs + (replace(outputs[0], data=expected), replace(outputs[1], data=full))
    if saved != Snapshot(wanted, 15):
        raise RuntimeError("a rejected V2 relocation altered the committed V6 image")
    return expected, full, trace


def check_native_ivko_v2(configuration, scratch, console, clang, timeout, evidence, *, efi=None):
    scratch.mkdir()
    if efi is None:
        _, boot = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = boot.lookup("/notes/BOOTX64.EFI").data
    assembler, linker = build_tools(scratch / "tools", clang, timeout)
    tool = scratch / "tools/bundler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_kernel_bundler.py"),
                    str(tool), "--clang", clang], check=True, timeout=timeout)
    artifacts, trace = guest_chain(configuration, scratch / "chain", console, assembler, linker,
                                   tool.read_bytes(), timeout)
    head, target, serial, bundle, image = artifacts
    padded, full, preflight = relocation_bounds(
        configuration, scratch / "bounds", console, linker, decode_ivko(head), (target, serial), timeout)
    boot = boot_kernel(configuration, scratch / "boot", efi, image, timeout, success=SUCCESS, failure=FAILURE)
    seam_boot = boot_kernel(configuration, scratch / "seam", efi, padded, timeout, success=SUCCESS, failure=FAILURE)
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        for name, data in {
            "head.ivko": head, "target.ivko": target, "serial.ivko": serial, "probe.ivkb": bundle,
            "kernel.bin": image, "seam.bin": padded, "full.bin": full, "trace.txt": trace + preflight + boot + seam_boot,
            "seed.raw": (scratch / "chain/source.raw").read_bytes(),
            "export.raw": (scratch / "chain/export.raw").read_bytes(),
        }.items():
            (evidence / f"native-ivko-v2-{name}").write_bytes(data)
    print("PASS guest IVKO v2 links signed differences, page seam and RIP LEA, rejects invalid fixups, and boots",
          flush=True)
