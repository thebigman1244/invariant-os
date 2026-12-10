"""Link and cold-boot memory and framebuffer routines wholly inside the guest."""

from dataclasses import replace
from struct import unpack_from
import subprocess
import sys

import shutil
from directory_volume import Snapshot as InstallSnapshot
from directory_volume import create_volume, recover_volume
from disk import installed_gpt_geometry, open_regular_image, read_installed_volume, write_disk
from install_media import PAYLOAD_HEADER, encode_install_payload
from native_install_qemu import COMPLETE
from language.include_pack import encode_include_pack
from language.kernel_linker import KernelObject, Kind, decode_bundle, decode_ivko, encode_bundle, encode_ivko, link_ivko
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from run_qemu import ROOT
from volume_v6 import Snapshot

IDLE = b"INV kernel: idle (CLI/HLT)"
FAIL = b"INV memory IVKO: bootstrap check failed"
INSTALL = "/notes/INSTALL.BIN"
KERNEL = "/notes/kernel.bin"
ARCHIVES = ("pair", "three", "four", "five")
MEMBERS = {
    "frames": (("frame_init", "frame_alloc", "frame_free", "frame_owned", "frame_self_test"), (), ("kernel/frames.inc",)),
    "paging": (("vm_init", "vm_zero_frame", "vm_set_page", "vm_create_user",
                "vm_create_user_code_pages", "vm_destroy_user"),
               ("frame_alloc", "frame_free"), ("kernel/paging.inc",)),
    "heap": (("heap_init", "heap_alloc", "heap_selftest"), ("vm_zero_frame",), ("kernel/heap.inc",)),
    "display": (("vm_map_framebuffer", "framebuffer_draw", "framebuffer_boot_draw"),
                ("vm_zero_frame", "frame_free", "serial_string"),
                ("kernel/vm-constants.inc", "kernel/mmio.inc", "kernel/framebuffer.inc", "kernel/framebuffer_boot.inc")),
    "serial": (("serial_init", "serial_byte", "serial_string", "serial_hex64"), (), ("boot/serial.inc",)),
}


def wrapper(name):
    exports, imports, sources = MEMBERS[name]
    lines = (".kobject2", *(f".global {name}" for name in exports),
             *(f".extern {name}" for name in imports), '.include "boot/abi.inc"',
             *(f'.include "{name}"' for name in sources))
    return ("\n".join(lines) + "\n").encode("ascii")


def scoped_sources():
    paths = {"boot/abi.inc", *(path for _, _, includes in MEMBERS.values() for path in includes)}
    paths.remove("kernel/vm-constants.inc")
    sources = {path: (ROOT / path).read_bytes() for path in paths}
    shared = (
        ("kernel/vm-constants.inc", "kernel/paging.inc", (b"VM_LIMIT", b"VM_PD", b"VM_ROOT", b"MMIO_PML4_SLOT")),
        ("kernel/framebuffer-layout.inc", "kernel/framebuffer_boot.inc", (b"FB_VIRTUAL_ADDRESS",)),
    )
    for label, path, names in shared:
        lines = sources[path].splitlines(keepends=True)
        declarations = []
        for name in names:
            declaration, = (line for line in lines if line.startswith(b".equ " + name + b","))
            declarations.append(declaration)
        sources[label] = b"".join(declarations)
    groups = {
        "memory": ("kernel/vm-constants.inc", "kernel/framebuffer-layout.inc", "kernel/frames.inc", "kernel/heap.inc"),
        "paging": ("kernel/paging.inc",),
        "display": (*MEMBERS["display"][2], *MEMBERS["serial"][2]),
    }
    packs = {f"{name}.pack": encode_include_pack({path: sources[path] for path in ("boot/abi.inc", *paths)})
             for name, paths in groups.items()}
    return {
        **packs,
        "head.asm": (ROOT / "language/examples/kernel-memory-probe.asm").read_bytes(),
        **{f"{name}.asm": wrapper(name) for name in MEMBERS},
    }


def build_privileged_tools(scratch, clang, timeout):
    scratch.mkdir()
    built = {}
    for tool, name, options in (
        ("assembler", "assembler", ["--kernel"]),
        ("kernel_bundler", "bundler", []),
        ("kernel_linker", "linker", []),
        ("disk", "native-disk", []),
    ):
        output = scratch / f"{name}.ivx"
        subprocess.run([sys.executable, ROOT / "tools" / f"build_native_{tool}.py",
                        output, "--clang", clang, *options], check=True, timeout=timeout)
        built[output.name] = output.read_bytes()
    return built


def verify_call_targets(head, bundle, image):
    base = 0
    placed = []
    definitions = {}
    for module in (decode_ivko(head), *decode_bundle(bundle)):
        if module.version != 2:
            raise RuntimeError("the privileged probe must contain V2 objects")
        placed.append((base, module))
        definitions.update((name, base + offset) for name, offset in module.exports)
        base += len(module.code)
    count = 0
    for base, module in placed:
        for fixup in module.relocations:
            field = base + fixup.offset
            displacement, = unpack_from("<i", image, field)
            if fixup.kind != Kind.CALL32 or field + 4 + displacement != definitions[fixup.lhs]:
                raise RuntimeError(f"incorrect native link to {fixup.lhs}")
            count += 1
    if count != 37:
        raise RuntimeError("the privileged path did not resolve all 37 calls")


def guest_chain(configuration, scratch, console, tools, efi, timeout):
    sources = {
        **tools, **scoped_sources(), "BOOTX64.EFI": efi,
        "bad-kernel.bin": b"IVK1" + bytes(13),
        "at-cap.asm": b".kobject2\n.zero 16355\nret\n",
        "past-cap.asm": b".kobject2\n.zero 16356\nret\n",
    }
    inputs = (NOTE_DIRECTORY, *(file(index, name, data) for index, (name, data) in enumerate(sources.items(), 3)))
    modules = ("head", *MEMBERS)
    names = (*(f"{name}.ivko" for name in modules), *(f"{name}.ivkb" for name in ARCHIVES),
             "kernel.bin", "INSTALL.BIN", "maximum.ivko")
    targets = tuple(file(index, name, PRIOR, parent=2)
                    for index, name in enumerate(names, 3 + len(sources)))
    packs = {"display": "display.pack", "serial": "display.pack", "paging": "paging.pack"}
    saved, trace = v6_session(configuration, scratch, console, inputs + targets, [
        *(run("assembler", f"{name}.asm", f"/notes/{name}.ivko", packs.get(name, "memory.pack"))
          for name in modules),
        run("bundler", "/notes/frames.ivko", "/notes/pair.ivkb", "/notes/paging.ivko"),
        *(run("bundler", f"/notes/{previous}.ivkb", f"/notes/{next_pack}.ivkb", f"/notes/{name}.ivko")
          for previous, next_pack, name in zip(ARCHIVES[:-1], ARCHIVES[1:], tuple(MEMBERS)[2:], strict=True)),
        run("linker", "/notes/head.ivko", KERNEL, "/notes/five.ivkb"),
        run("native-disk", "BOOTX64.EFI", INSTALL, KERNEL),
        run("native-disk", "BOOTX64.EFI", INSTALL, "bad-kernel.bin", status=1),
        run("assembler", "at-cap.asm", "/notes/maximum.ivko"),
        run("assembler", "past-cap.asm", "/notes/maximum.ivko", status=1),
    ], 14, timeout)
    artifacts = {name: saved.lookup(f"/notes/{name}").data for name in names}
    expected = inputs + tuple(replace(target, data=artifacts[target.name]) for target in targets)
    ordered = tuple(artifacts[f"{name}.ivko"] for name in MEMBERS)
    head, bundle, image = (artifacts[name] for name in ("head.ivko", "five.ivkb", "kernel.bin"))
    if (saved != Snapshot(expected, targets[-1].object_id + 1)
            or any(artifacts[f"{name}.ivkb"] != encode_bundle(ordered[:count])
                   for count, name in enumerate(ARCHIVES, 2))
            or image != link_ivko(head, bundle)):
        raise RuntimeError("the privileged guest workflow changed unrelated files or differs from the hosted linker")
    maximum = encode_ivko(KernelObject(bytes(16355) + b"\xc3"))
    if len(maximum) != 16384 or artifacts["maximum.ivko"] != maximum:
        raise RuntimeError("the assembler did not publish the exact 16 KiB object")
    verify_call_targets(head, bundle, image)
    return artifacts, trace


def boot_probe(configuration, scratch, disk, timeout, run_guest, verify_calibration, *,
               graphics=False, installed=False):
    trace, _, halted = run_guest(
        configuration, disk, scratch, 512 if graphics else 256, IDLE, timeout,
        data_readonly=installed, no_vga=not graphics, capture_display=graphics, installed_disk=installed,
    )
    expected = (
        b"INV loader: KERNEL.BIN validated",
        b"original frame allocator passed",
        b"original paging installed RX, NX, WP and guards",
        b"private RX/RW/NX user pages and rollback passed",
        b"original heap passed",
        b"original GOP mapping and rendering passed" if graphics else b"clean no-GOP fallback passed",
        IDLE,
    )
    previous = 0
    for marker in expected:
        location = trace.find(marker, previous)
        if location < 0:
            raise RuntimeError(f"the privileged boot did not reach {marker!r}")
        previous = location + len(marker)
    if not halted or FAIL in trace:
        raise RuntimeError("the privileged probe did not finish at confirmed idle")
    if graphics:
        verify_calibration(scratch / "display.ppm")
    return trace


def install_guest_payload(configuration, scratch, export, efi, image, payload, clang, timeout):
    empty = create_volume(InstallSnapshot((), 2, version=5))
    reference = scratch / "reference.raw"
    write_disk(reference, efi, image, volume=empty, exclusive=True)
    if payload != encode_install_payload(reference):
        raise RuntimeError("the guest installer payload differs from the exact GPT reference")
    qemu, firmware, variables = configuration
    installed = scratch / "installed.raw"
    before = export.read_bytes()
    result = subprocess.run([
        sys.executable, ROOT / "tools/native_install.py", "--payload-volume", export, INSTALL,
        installed, "--clang", clang, "--timeout", str(timeout), "--qemu", qemu,
        "--firmware-code", firmware, "--firmware-vars", variables,
    ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout + 10)
    if result.returncode or COMPLETE not in result.stdout:
        raise RuntimeError(f"native installation of the V6 payload failed: {result.stdout!r}")
    if (export.read_bytes() != before or installed.read_bytes() != reference.read_bytes()
            or read_installed_volume(installed) != empty):
        raise RuntimeError("native installation changed the input or diverged from the exact GPT reference")
    with open_regular_image(installed) as disk:
        if installed_gpt_geometry(disk) != (2, len(empty)):
            raise RuntimeError("native installation did not reproduce the expected GPT")
    return installed, result.stdout


def install_export(configuration, scratch, export, efi, artifacts, clang, timeout):
    image = artifacts["kernel.bin"]
    payload = artifacts["INSTALL.BIN"]
    _, _, records, _, _ = PAYLOAD_HEADER.unpack_from(payload)
    if not 4096 < len(image) <= 8192 or len(payload) <= 16384 or records <= 31:
        raise RuntimeError("the guest did not reproduce the larger native installer payload")
    return install_guest_payload(configuration, scratch, export, efi, image, payload, clang, timeout)


def check_native_privileged(configuration, scratch, console, clang, timeout, evidence, *,
                            run_guest, verify_calibration, efi=None):
    scratch.mkdir()
    if efi is None:
        _, checkpoint = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = checkpoint.lookup("/notes/BOOTX64.EFI").data
    tools = build_privileged_tools(scratch / "tools", clang, timeout)
    chain = scratch / "chain"
    artifacts, trace = guest_chain(configuration, chain, console, tools, efi, timeout)
    disk = scratch / "probe.raw"
    write_disk(disk, efi, artifacts["kernel.bin"], exclusive=True)
    gop = scratch / "gop"
    gop_trace = boot_probe(configuration, gop, disk, timeout, run_guest, verify_calibration, graphics=True)
    headless_trace = boot_probe(configuration, scratch / "no-gop", disk, timeout, run_guest, verify_calibration)

    installed, install_trace = install_export(configuration, scratch, chain / "export.raw",
                                              efi, artifacts, clang, timeout)
    installed_bytes = installed.read_bytes()
    installed_trace = boot_probe(configuration, scratch / "cold", installed, timeout, run_guest,
                                 verify_calibration, installed=True)
    if installed_bytes != installed.read_bytes():
        raise RuntimeError("cold boot changed the read-only installed image")
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        files = {
            **artifacts, "trace.txt": trace + gop_trace + headless_trace + install_trace + installed_trace,
            "seed.raw": (chain / "source.raw").read_bytes(),
            "export.raw": (chain / "export.raw").read_bytes(),
            "assembler.ivx": tools["assembler.ivx"],
            "native-disk.ivx": tools["native-disk.ivx"],
        }
        for name, contents in files.items():
            (evidence / f"native-privileged-{name}").write_bytes(contents)
        shutil.copyfile(gop / "display.ppm", evidence / "native-privileged-display.ppm")
        shutil.copyfile(installed, evidence / "native-privileged-installed.raw")
    print("PASS V6 builds, links and installs the privileged memory and framebuffer probe, including cold boot",
          flush=True)
