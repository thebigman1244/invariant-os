"""Build and boot a multi-module IVK1 probe on a native V6 volume."""

from dataclasses import replace
from struct import pack_into, unpack_from
import subprocess
import sys

from directory_volume import recover_volume
from mkkernelpack import kernel_source_pack
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, boot_kernel, build_tools, file, run, v6_session, verify_unit
from run_qemu import ROOT
from volume_v6 import Snapshot

from language.assembler import assemble_raw
from language.include_pack import decode_include_pack
from language.kernel_linker import BUNDLE_HEADER, BUNDLE_RECORD, decode_bundle, decode_ivko, encode_bundle, link_ivko
from language.objectfile import ObjectModule, encode_object


HEAD = "/notes/head.ivko"
UNIT = "/notes/native.ivko"
SERIAL = "/notes/serial.ivko"
SUPPORT = "/notes/support.ivko"
PAIR = "/notes/pair.ivkb"
BUNDLE = "/notes/modules.ivkb"
IMAGE = "/notes/kernel.bin"
FULL = "/notes/full.bin"
HEX_OUTPUT = b"0123456789abcdef"


def kernel_object(module):
    return b"IVKO" + encode_object(module)[4:]


def verify_serial(raw, pack):
    module = decode_ivko(raw)
    source = ROOT / "boot/serial.inc"
    if decode_include_pack(pack)["/boot/serial.inc"] != source.read_bytes():
        raise RuntimeError("the pack changed the original boot serial source")
    names = ("serial_init", "serial_byte", "serial_string", "serial_hex64")
    offsets = "".join(f".long {name} - uefi_entry\n" for name in names)
    oracle = assemble_raw('.raw\n.entry uefi_entry\nuefi_entry:\n.include "boot/serial.inc"\n' + offsets,
                          include_pack=pack)
    code, directory = oracle[:-16], oracle[-16:]
    if (module.entry is not None or module.imports or module.relocations or module.code != code
            or module.exports != tuple(zip(names, unpack_from("<4I", directory)))):
        raise RuntimeError("guest serial object differs from the original boot serial module")


def verify_links(head, bundle, image):
    modules = (decode_ivko(head), *decode_bundle(bundle))
    symbols = {}
    placement = []
    base = 0
    for module in modules:
        placement.append((base, module))
        symbols.update((name, base + offset) for name, offset in module.exports)
        base += len(module.code)
    counts = 0
    for base, module in placement:
        for offset, name in module.relocations:
            place = base + offset
            displacement, = unpack_from("<i", image, place)
            if place + 4 + displacement != symbols[name]:
                raise RuntimeError(f"wrong IVK1 call target for {name}")
            counts += 1
    if counts != 12 or len(modules) != 4:
        raise RuntimeError("the IVK1 boot probe did not exercise all four guest objects")


def check_guest_chain(configuration, scratch, console, assembler, linker, bundler, pack, timeout):
    sources = (
        ("head.asm", "kernel-serial-link-probe.asm", HEAD),
        ("unit.asm", "kernel-unit.asm", UNIT),
        ("serial.asm", "kernel-serial-unit.asm", SERIAL),
        ("support.asm", "kernel-link-probe-support.asm", SUPPORT),
    )
    inputs = (
        NOTE_DIRECTORY,
        file(3, "assembler.ivx", assembler),
        file(4, "linker.ivx", linker),
        file(5, "bundler.ivx", bundler),
        file(6, "kernel.pack", pack),
        *(file(index, name, (ROOT / "language/examples" / source).read_bytes())
          for index, (name, source, _) in enumerate(sources, 7)),
    )
    paths = (HEAD, UNIT, SERIAL, SUPPORT, PAIR, BUNDLE, IMAGE)
    targets = tuple(file(index, path.rsplit("/", 1)[1], PRIOR, parent=2)
                    for index, path in enumerate(paths, 11))
    saved, trace = v6_session(configuration, scratch, console, inputs + targets, [
        run("assembler", "serial.asm", SERIAL, status=1),
        *(run("assembler", name, destination, "kernel.pack") for name, _, destination in sources),
        run("bundler", UNIT, PAIR, SERIAL),
        run("bundler", PAIR, BUNDLE, SUPPORT),
        run("linker", HEAD, IMAGE, BUNDLE),
    ], 8, timeout)
    artifacts = tuple(saved.lookup(path).data for path in paths)
    head, unit, serial, support, pair, bundle, image = artifacts
    wanted = inputs + tuple(replace(entry, data=data) for entry, data in zip(targets, artifacts))
    if (saved != Snapshot(wanted, 18) or pair != encode_bundle((unit, serial))
            or bundle != encode_bundle((unit, serial, support)) or image != link_ivko(head, bundle)):
        raise RuntimeError("the guest multi-module chain diverged from the hosted IVKB and IVK1")
    verify_links(head, bundle, image)
    return artifacts, trace


def check_bundle_bounds(configuration, scratch, console, linker, bundler, head, members, bundle, timeout):
    dummy = ObjectModule(b"\x90", None, (), (), ())
    small = kernel_object(dummy)
    padding = 65536 - len(encode_bundle((*members, small, small)))
    full_member = kernel_object(replace(dummy, code=dummy.code + bytes(padding)))
    full = encode_bundle((*members, small, full_member))
    if len(full) != 65536:
        raise RuntimeError("invalid exact-size IVKB test fixture")
    support = decode_ivko(members[-1])
    duplicate = replace(support, exports=(*support.exports, ("serial_init", 0)))
    first, = unpack_from("<I", bundle, BUNDLE_HEADER.size)

    def patch(offset, value):
        invalid = bytearray(bundle)
        pack_into("<I", invalid, offset, value)
        return bytes(invalid)

    invalid = {
        "overlap.ivkb": patch(BUNDLE_HEADER.size + BUNDLE_RECORD.size, first),
        "count.ivkb": patch(8, 6),
        "entry.ivkb": patch(first + 12, 0),
        "dupe.ivkb": encode_bundle((*members[:-1], kernel_object(duplicate))),
        "trail.ivkb": bundle + b"\0",
    }
    inputs = (
        NOTE_DIRECTORY,
        file(3, "linker.ivx", linker),
        file(4, "head.ivko", head),
        file(5, "bundler.ivx", bundler),
        file(6, "three.ivkb", bundle),
        file(7, "small.ivko", small),
        file(8, "full.ivko", full_member),
        *(file(index, name, raw) for index, (name, raw) in enumerate(invalid.items(), 9)),
    )
    interim, archive = "/notes/four.ivkb", "/notes/full.ivkb"
    outputs = (
        file(14, "four.ivkb", PRIOR, parent=2),
        file(15, "full.ivkb", PRIOR, parent=2),
        file(16, "full.bin", PRIOR, parent=2),
    )
    saved, trace = v6_session(configuration, scratch, console, inputs + outputs, [
        run("bundler", "three.ivkb", interim, "small.ivko"),
        run("bundler", interim, archive, "full.ivko"),
        run("bundler", "overlap.ivkb", archive, "small.ivko", status=1),
        run("bundler", archive, interim, "small.ivko", status=1),
        (b"run bundler.ivx /notes/four.ivkb /notes/four.ivkb small.ivko", b"Cannot run file"),
        run("linker", "head.ivko", FULL, archive),
        *(run("linker", "head.ivko", FULL, name, status=1) for name in invalid),
    ], 4, timeout)
    expected = (encode_bundle((*members, small)), full, link_ivko(head, full))
    wanted = inputs + tuple(replace(entry, data=data) for entry, data in zip(outputs, expected))
    if saved != Snapshot(wanted, 17):
        raise RuntimeError("rejected IVKB changed committed output or the full archive diverged")
    return trace


def check_native_ivkb(configuration, scratch, console, clang, timeout, evidence, *, efi=None):
    scratch.mkdir()
    if efi is None:
        _, prior = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = prior.lookup("/notes/BOOTX64.EFI").data
    assembler, linker = build_tools(scratch / "tools", clang, timeout)
    bundler = scratch / "tools/bundler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_kernel_bundler.py"),
                    str(bundler), "--clang", clang], check=True, timeout=timeout)
    bundler_image = bundler.read_bytes()
    pack = kernel_source_pack(full_serial=True)
    artifacts, chain_trace = check_guest_chain(
        configuration, scratch / "chain", console, assembler, linker, bundler_image, pack, timeout,
    )
    head, unit, serial, support, _, bundle, image = artifacts
    verify_unit(unit, pack)
    verify_serial(serial, pack)
    bounds_trace = check_bundle_bounds(
        configuration, scratch / "bounds", console, linker, bundler_image, head, (unit, serial, support), bundle, timeout,
    )
    boot = boot_kernel(configuration, scratch / "boot", efi, image, timeout)
    if HEX_OUTPUT + b"\r\n" not in boot:
        raise RuntimeError("the guest-linked IVK1 did not print through the original serial formatter")
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        for name, data in {
            "pack": pack, "head.ivko": head, "native.ivko": unit, "serial.ivko": serial, "support.ivko": support,
            "modules.ivkb": bundle, "kernel.bin": image, "bundler.ivx": bundler_image,
            "trace.txt": chain_trace + bounds_trace + boot,
            "seed.raw": (scratch / "chain/source.raw").read_bytes(),
            "export.raw": (scratch / "chain/export.raw").read_bytes(),
        }.items():
            (evidence / f"native-ivkb-{name}").write_bytes(data)
    print("PASS V6 packs and links four guest kernel objects, rejects malformed bundles, and boots original serial and validator", flush=True)
