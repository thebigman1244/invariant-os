"""Guest-build the original launch catalog and boot both volume policies."""

from dataclasses import replace
from struct import Struct, unpack_from
import subprocess
import sys

from build import assemble_kernel
from directory_volume import recover_volume
from disk import write_disk
from mkkernelpack import kernel_source_pack
from native_ivkb_qemu import verify_serial
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, build_tools, file, run, v6_session, verify_unit
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from volume_v6 import Snapshot

from language.include_pack import decode_include_pack, encode_include_pack
from language.kernel_linker import Kind, decode_bundle, decode_ivko, encode_bundle, link_ivko


CATALOG_RECORD = Struct("<4I")
CATALOG_SLOTS = 18
CATALOG_BYTES = CATALOG_SLOTS * CATALOG_RECORD.size
CATALOG_PROGRAMS = (
    ("process_guest_start", "process_guest_end", 0, 0),
    ("native_bad_entry", "native_bad_entry_end", 0, 1),
    ("native_status", "native_status_end", 0, 1),
    ("native_overflow", "native_overflow_end", 0, 1),
    ("init_start", "init_end", 1, 0),
    ("receiver_start", "receiver_end", 2, 0),
    ("sender_start", "sender_end", 3, 0),
    ("fault_service_start", "fault_service_end", 0, 0),
)
SOURCE_FILES = (
    ("head", "kernel-launch-probe.asm"),
    ("unit", "kernel-launch-unit.asm"),
    ("validator", "kernel-unit.asm"),
    ("serial", "kernel-serial-unit.asm"),
    ("support", "kernel-launch-support.asm"),
)
COFF_SYMBOL = Struct("<8sIhHBB")
PROBE_FAILURE = b"INV launch IVKO v2: admission probe failed"


def coff_symbols(raw):
    """Read bootstrap section offsets without relying on an external symbol dumper."""
    start, count = unpack_from("<2I", raw, 8)
    strings = start + count * COFF_SYMBOL.size
    symbols = {}
    index = 0
    while index < count:
        name, value, section, _, _, auxiliary = COFF_SYMBOL.unpack_from(raw, start + index * COFF_SYMBOL.size)
        if name.startswith(bytes(4)):
            start_of_name = strings + unpack_from("<I", name, 4)[0]
            name = raw[start_of_name:raw.index(0, start_of_name)]
        else:
            name = name.rstrip(bytes(1))
        if section > 0:
            symbols[name.decode("ascii")] = value
        index += 1 + auxiliary
    return symbols


def profile_source(deny):
    lines = []
    for line in (ROOT / "kernel/entry.s").read_bytes().splitlines():
        if line.startswith((b".equ IMAGE_", b".equ TASK_ROLE_", b".equ LAUNCH_")):
            lines.append(line)
    for path, names in (
        ("boot/abi.inc", ("PAGE_SIZE", "IMAGE_MAGIC", "IMAGE_VERSION")),
        ("kernel/process.inc", ("PROCESS_BAD_ARGUMENT",)),
        ("kernel/native.inc", ("NATIVE_HEADER",)),
    ):
        source = (ROOT / path).read_bytes().splitlines()
        for name in names:
            prefix = f".equ {name},".encode("ascii")
            declaration, = [line for line in source if line.startswith(prefix)]
            lines.append(declaration)
    lines.extend((b".equ INVARIANT_CONSOLE, 0", b".equ INVARIANT_DESKTOP, 0", b".equ INVARIANT_TEST, 0",
                  f".equ INVARIANT_DENY_VOLUME_EXEC, {int(deny)}".encode("ascii")))
    return b"\n".join(lines) + b"\n"


def probe_pack(bootstrap, positions, deny, success):
    files = decode_include_pack(kernel_source_pack(full_serial=True))
    files.update({
        "/kernel/launch.inc": (ROOT / "kernel/launch.inc").read_bytes(),
        "/kernel/launch-probe-profile.inc": profile_source(deny),
        "/messages/catalog-passing.bin": success + b"\r\n\0",
        "/messages/catalog-failing.bin": PROBE_FAILURE + b"\r\n\0",
    })
    # These raw user programs are only inspected by launch_admit. Their
    # exact bytes come from the corresponding Clang bootstrap .text spans.
    for first, last, _, ivx in CATALOG_PROGRAMS:
        if not ivx:
            files[f"/catalog/{first}.bin"] = bootstrap[positions[first]:positions[last]]
    return encode_include_pack(files)


def verify_catalog(bootstrap, bootstrap_symbols, head, archive, linked):
    guest_modules = (decode_ivko(head), *decode_bundle(archive))
    symbols = {}
    base = 0
    for module in guest_modules:
        symbols.update((name, base + offset) for name, offset in module.exports)
        base += len(module.code)
    reference = bootstrap_symbols["launch_catalog"]
    compiled = tuple(CATALOG_RECORD.iter_unpack(bootstrap[reference:reference + CATALOG_BYTES]))
    if len(compiled) != CATALOG_SLOTS or any(any(slot) for slot in (compiled[0], *compiled[9:])):
        raise RuntimeError("bootstrap catalog has unexpected active slots")
    expected = bytearray(CATALOG_BYTES)
    for slot, (first, last, role, mode) in enumerate(CATALOG_PROGRAMS, 1):
        bootstrap_start = bootstrap_symbols[first]
        bootstrap_end = bootstrap_symbols[last]
        length = bootstrap_end - bootstrap_start
        if compiled[slot] != (bootstrap_start - bootstrap_symbols["image_start"], length, role, mode):
            raise RuntimeError(f"bootstrap catalog disagrees with symbols or roles at {first}")
        CATALOG_RECORD.pack_into(expected, slot * CATALOG_RECORD.size, symbols[first], length, role, mode)
        if (symbols[last] - symbols[first] != length
                or linked[symbols[first]:symbols[last]] != bootstrap[bootstrap_start:bootstrap_end]):
            raise RuntimeError(f"the guest catalog changed the actual executable bytes for {first}")
    catalog = symbols["launch_catalog"]
    if catalog % 16 or linked[catalog:catalog + CATALOG_BYTES] != expected:
        raise RuntimeError("the guest-linked launch catalog differs from the independent 288-byte reference")


def boot_probe(configuration, scratch, efi, image, timeout, success):
    scratch.mkdir()
    disk = scratch / "probe.raw"
    write_disk(disk, efi, image, exclusive=True)
    result = subprocess.run(command(configuration, disk, scratch, no_vga=True, export_volume=True),
                            input=b"", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    trace = result.stdout
    (scratch / "serial.txt").write_bytes(trace)
    if (result.returncode != EXPORT_EXIT_STATUS or PROBE_FAILURE in trace
            or b"INV loader: KERNEL.BIN validated" not in trace or success not in trace):
        raise RuntimeError(f"original launch_admit probe failed ({result.returncode}): {trace!r}")
    return trace


def check_profile(configuration, scratch, console, clang, timeout, evidence, efi, tools, *, deny):
    scratch.mkdir()
    assembler, linker, bundler = tools
    profile = "deny" if deny else "allow"
    success = f"INV launch IVKO v2: exact catalog and {profile} profile passed".encode("ascii")
    bootstrap = assemble_kernel(clang, scratch, deny_volume_exec=deny)
    symbols = coff_symbols((scratch / "entry.obj").read_bytes())
    pack = probe_pack(bootstrap, symbols, deny, success)
    inputs = (
        NOTE_DIRECTORY, file(3, "assembler.ivx", assembler), file(4, "bundler.ivx", bundler),
        file(5, "linker.ivx", linker), file(6, "kernel.pack", pack),
        *(file(index, f"{name}.asm", (ROOT / "language/examples" / source).read_bytes())
          for index, (name, source) in enumerate(SOURCE_FILES, 7)),
    )
    names = tuple(f"{name}.ivko" for name, _ in SOURCE_FILES)
    names += ("pair.ivkb", "trio.ivkb", "modules.ivkb", "kernel.bin")
    outputs = tuple(file(index, name, PRIOR, parent=2) for index, name in enumerate(names, 12))
    chain = scratch / "chain"
    saved, trace = v6_session(configuration, chain, console, inputs + outputs, [
        *(run("assembler", f"{name}.asm", f"/notes/{name}.ivko", "kernel.pack") for name, _ in SOURCE_FILES),
        run("bundler", "/notes/unit.ivko", "/notes/pair.ivkb", "/notes/validator.ivko"),
        run("bundler", "/notes/pair.ivkb", "/notes/trio.ivkb", "/notes/serial.ivko"),
        run("bundler", "/notes/trio.ivkb", "/notes/modules.ivkb", "/notes/support.ivko"),
        run("linker", "/notes/head.ivko", "/notes/kernel.bin", "/notes/modules.ivkb"),
    ], 10, timeout)
    artifacts = tuple(saved.lookup(f"/notes/{name}").data for name in names)
    head, unit, validator, serial, support, pair, trio, archive, image = artifacts
    members = (unit, validator, serial, support)
    expected = inputs + tuple(replace(entry, data=data) for entry, data in zip(outputs, artifacts, strict=True))
    if (saved != Snapshot(expected, outputs[-1].object_id + 1)
            or pair != encode_bundle(members[:2]) or trio != encode_bundle(members[:3])
            or archive != encode_bundle(members) or image != link_ivko(head, archive)):
        raise RuntimeError("the V6 native launch chain changed unrelated data or differs from the hosted linker")
    launch = decode_ivko(unit)
    counts = tuple(sum(fixup.kind == kind for fixup in launch.relocations) for kind in Kind)
    if launch.version != 2 or counts != (1, 16, 1):
        raise RuntimeError("the original catalog did not assemble as the expected 18 typed relocations")
    verify_unit(validator, pack)
    verify_serial(serial, pack)
    verify_catalog(bootstrap, symbols, head, archive, image)
    boot_trace = boot_probe(configuration, scratch / "boot", efi, image, timeout, success)
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        files = dict(zip(names, artifacts, strict=True))
        files.update({"pack": pack, "trace.txt": trace + boot_trace,
                      "seed.raw": (chain / "source.raw").read_bytes(), "export.raw": (chain / "export.raw").read_bytes()})
        for name, data in files.items():
            (evidence / f"native-launch-{profile}-{name}").write_bytes(data)


def check_native_launch(configuration, scratch, console, clang, timeout, evidence, *, efi=None):
    scratch.mkdir()
    if efi is None:
        _, prior = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = prior.lookup("/notes/BOOTX64.EFI").data
    assembler, linker = build_tools(scratch / "tools", clang, timeout)
    bundler = scratch / "tools/bundler.ivx"
    subprocess.run([sys.executable, ROOT / "tools/build_native_kernel_bundler.py", bundler, "--clang", clang],
                   check=True, timeout=timeout)
    tools = (assembler, linker, bundler.read_bytes())
    for deny in (False, True):
        check_profile(configuration, scratch / ("deny" if deny else "allow"), console, clang, timeout, evidence,
                      efi, tools, deny=deny)
    print("PASS native V2 builds and boots the original launch catalog under both volume policies", flush=True)
