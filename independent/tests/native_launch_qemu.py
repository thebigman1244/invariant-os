"""Guest-build the original launch catalog and boot both volume policies."""

from dataclasses import replace
from struct import Struct, unpack_from
import subprocess
import sys

from build import assemble, assemble_kernel
from directory_volume import Snapshot as DirectorySnapshot
from directory_volume import create_volume as create_directory_volume
from directory_volume import recover_volume
from disk import write_disk
from mkkernelpack import kernel_source_pack
from native_assembler_qemu import exit_status
from native_ivkb_qemu import verify_serial
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, build_tools, file, run, v6_session, verify_unit
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from volume_v6 import Snapshot

from language.assembler import assemble_raw
from language.compiler import compile_source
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
    ("process", "kernel-launch-process.asm"),
    ("init", "kernel-launch-init.asm"),
)
ARCHIVES = ("pair", "trio", "quad", "modules")
SERVICE_NAMES = ("init", "receiver", "sender", "fault_service")
IVX_INPUTS = ("status", "overflow")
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


def probe_pack(deny, success):
    files = decode_include_pack(kernel_source_pack(full_serial=True, empty_ivx=True))
    files.update({
        "/kernel/launch.inc": (ROOT / "kernel/launch.inc").read_bytes(),
        "/kernel/launch-admit.inc": (ROOT / "kernel/launch-admit.inc").read_bytes(),
        "/kernel/launch-probe-profile.inc": profile_source(deny),
        "/messages/catalog-passing.bin": success + b"\r\n\0",
        "/messages/catalog-failing.bin": PROBE_FAILURE + b"\r\n\0",
    })
    process = (ROOT / "kernel/process.inc").read_bytes()
    declarations = [line for line in process.splitlines()
                    if line.startswith((b".equ PROCESS_GATE,", b".equ PROCESS_CALL_", b".equ PROCESS_BAD_"))]
    files["/kernel/process-guest-profile.inc"] = b"\n".join((b".equ INVARIANT_TEST, 0", *declarations)) + b"\n"
    files["/kernel/process-guest.inc"] = (ROOT / "kernel/process-guest.inc").read_bytes()
    return encode_include_pack(files)


def init_pack(deny):
    return encode_include_pack({
        "/kernel/launch-probe-profile.inc": profile_source(deny),
        "/userland/init.inc": (ROOT / "userland/init.inc").read_bytes(),
    })


def verify_generated_inputs(seed, artifacts):
    expected = decode_include_pack(seed)
    for name, pack_name in zip(IVX_INPUTS, ("first.pack", "complete.pack"), strict=True):
        filename = f"{name}.ivx"
        slot = f"/{filename}"
        if expected[slot]:
            raise RuntimeError(f"the source pack seeded a compiled {filename}")
        payload = artifacts[filename]
        source = (ROOT / "userland" / f"{name}.iv").read_text(encoding="utf-8")
        if payload != compile_source(source):
            raise RuntimeError(f"the guest compiler did not reproduce {filename}")
        expected[slot] = payload
        if artifacts[pack_name] != encode_include_pack(expected):
            raise RuntimeError(f"native pack publication changed data outside {slot}")


def verify_catalog(bootstrap, bootstrap_symbols, head, archive, linked, spans):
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
        wanted = spans[first] if first in spans else bootstrap[bootstrap_start:bootstrap_end]
        CATALOG_RECORD.pack_into(expected, slot * CATALOG_RECORD.size, symbols[first], len(wanted), role, mode)
        if symbols[last] - symbols[first] != len(wanted) or linked[symbols[first]:symbols[last]] != wanted:
            raise RuntimeError(f"the guest catalog changed the executable bytes for {first}")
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


def program_spans(process_raw, service_raw, pack):
    process, services = decode_ivko(process_raw), decode_ivko(service_raw)
    process_exports, service_exports = dict(process.exports), dict(services.exports)
    if any(module.version != 2 or module.entry is not None or module.relocations or module.imports
           for module in (process, services)):
        raise RuntimeError("the guest catalog programs must be independent entryless V2 payloads")
    identity = process_exports["process_guest_id"]
    actual = process.code[:process_exports["process_guest_end"]]
    oracle = assemble_raw(
        '.raw\n.entry uefi_entry\nuefi_entry:\n'
        '.include "kernel/process-guest-profile.inc"\n.include "kernel/process-guest.inc"\n',
        include_pack=pack,
    )
    if (process_exports["process_guest_start"] != 0 or identity + 4 != len(actual)
            or actual != oracle or actual[identity:] != bytes(4)):
        raise RuntimeError("the guest process probe changed its code or identity word")
    spans = {"process_guest_start": actual}
    offset = 0
    for name in SERVICE_NAMES:
        start, end = (service_exports[f"{name}_{edge}"] for edge in ("start", "end"))
        if start != offset or not start < end <= len(services.code):
            raise RuntimeError(f"invalid guest span for {name}")
        spans[f"{name}_start"] = services.code[start:end]
        offset = end
    if offset != len(services.code):
        raise RuntimeError("the guest service module has bytes outside the catalog spans")
    return spans, identity


def replace_include(source, original, replacement):
    directive = f'.include "{original}"'
    if source.count(directive) != 1:
        raise RuntimeError(f"expected one include of {original}")
    return source.replace(directive, f'.include "{replacement.resolve()}"')


def boot_services(configuration, scratch, clang, efi, timeout, deny, spans, identity, run_guest, verify_output):
    scratch.mkdir()
    process = scratch / "process.bin"
    process.write_bytes(spans["process_guest_start"])
    process_definition = scratch / "process-guest.inc"
    process_definition.write_text(
        f'process_guest_start:\n    .incbin "{process}", 0, {identity}\n'
        f'process_guest_id:\n    .incbin "{process}", {identity}, 4\nprocess_guest_end:\n'
    )
    wrapper = scratch / "process.inc"
    wrapper.write_text(replace_include((ROOT / "kernel/process.inc").read_text(),
                                       "kernel/process-guest.inc", process_definition))

    assembly = []
    for name in SERVICE_NAMES:
        payload = scratch / f"{name}.bin"
        payload.write_bytes(spans[f"{name}_start"])
        assembly.extend((f"{name}_start:", f'    .incbin "{payload}"', f"{name}_end:"))
    services = scratch / "init.inc"
    services.write_text("\n".join(assembly) + "\n")
    entry = scratch / "guest-services.s"
    source = replace_include((ROOT / "kernel/entry.s").read_text(), "kernel/process.inc", wrapper)
    entry.write_text(replace_include(source, "userland/init.inc", services))
    kernel = assemble(entry, clang, scratch.parent, deny_volume_exec=deny)
    positions = coff_symbols((scratch.parent / "guest-services.obj").read_bytes())
    for start, raw in spans.items():
        end = start.removesuffix("_start") + "_end"
        if kernel[positions[start]:positions[end]] != raw:
            raise RuntimeError(f"runtime image did not retain the exact guest span for {start}")
    if positions["process_guest_id"] - positions["process_guest_start"] != identity:
        raise RuntimeError("runtime process identity does not point to the guest word")

    disk = scratch / "services.raw"
    write_disk(disk, efi, kernel, exclusive=True)
    startup = compile_source((ROOT / "userland/volume-status.iv").read_text())
    volume = create_directory_volume(DirectorySnapshot((file(2, "service.ivx", startup),), 3))
    output, _, halted = run_guest(configuration, disk, scratch / "boot", 256, b"INV kernel: idle (CLI/HLT)",
                                  timeout, data_fixture=volume, data_readonly=True, no_vga=True)
    if not halted or (b"INV launch: volume executable denied by build policy" in output) != deny:
        raise RuntimeError("the real scheduler did not complete the expected volume policy profile")
    verify_output(output, True, volume_program=not deny)
    return output


def check_profile(configuration, scratch, console, clang, timeout, evidence, efi, tools, *,
                  deny, run_guest, verify_output):
    scratch.mkdir()
    assembler, linker, bundler, compiler, packer = tools
    profile = "deny" if deny else "allow"
    success = f"INV launch IVKO v2: source-built catalog and {profile} profile passed".encode("ascii")
    bootstrap = assemble_kernel(clang, scratch, deny_volume_exec=deny)
    symbols = coff_symbols((scratch / "entry.obj").read_bytes())
    pack = probe_pack(deny, success)
    services = init_pack(deny)
    inputs = (
        NOTE_DIRECTORY, file(3, "assembler.ivx", assembler), file(4, "bundler.ivx", bundler),
        file(5, "linker.ivx", linker), file(6, "kernel.pack", pack), file(7, "init.pack", services),
        *(file(index, f"{name}.asm", (ROOT / "language/examples" / source).read_bytes())
          for index, (name, source) in enumerate(SOURCE_FILES, 8)),
        file(14, "compiler.ivx", compiler), file(15, "pack-slot.ivx", packer),
        *(file(index, f"{name}.iv", (ROOT / "userland" / f"{name}.iv").read_bytes())
          for index, name in enumerate(IVX_INPUTS, 16)),
        # A corrupt reserved header must be rejected after path and payload checks.
        file(18, "bad.pack", pack[:10] + b"\x01" + pack[11:]),
    )
    names = ("status.ivx", "overflow.ivx", "first.pack", "complete.pack",
             *(f"{name}.ivko" for name, _ in SOURCE_FILES),
             *(f"{name}.ivkb" for name in ARCHIVES), "kernel.bin")
    outputs = tuple(file(index, name, PRIOR, parent=2) for index, name in enumerate(names, 19))
    chain = scratch / "chain"
    saved, trace = v6_session(configuration, chain, console, inputs + outputs, [
        run("pack-slot", "kernel.pack", "/notes/first.pack", "/notes/status.ivx", status=1),
        run("compiler", "status.iv", "/notes/status.ivx"),
        (b"run /notes/status.ivx", exit_status(42)),
        run("compiler", "overflow.iv", "/notes/overflow.ivx"),
        (b"run /notes/overflow.ivx", exit_status(255)),
        run("pack-slot", "bad.pack", "/notes/first.pack", "/notes/status.ivx", status=1),
        run("pack-slot", "kernel.pack", "/notes/first.pack", "/notes/status.ivx"),
        run("pack-slot", "/notes/first.pack", "/notes/complete.pack", "/notes/overflow.ivx"),
        run("pack-slot", "/notes/complete.pack", "/notes/first.pack", "/notes/status.ivx", status=1),
        *(run("assembler", f"{name}.asm", f"/notes/{name}.ivko",
               "init.pack" if name == "init" else "/notes/complete.pack") for name, _ in SOURCE_FILES),
        run("bundler", "/notes/unit.ivko", "/notes/pair.ivkb", "/notes/validator.ivko"),
        *(run("bundler", f"/notes/{left}.ivkb", f"/notes/{right}.ivkb", f"/notes/{member}.ivko")
          for left, right, member in zip(ARCHIVES[:-1], ARCHIVES[1:], ("serial", "process", "init"), strict=True)),
        run("linker", "/notes/head.ivko", "/notes/kernel.bin", "/notes/modules.ivkb"),
    ], 16, timeout)
    artifacts = {name: saved.lookup(f"/notes/{name}").data for name in names}
    head, unit, validator, serial, process, init, archive, image = (
        artifacts[name] for name in ("head.ivko", "unit.ivko", "validator.ivko", "serial.ivko",
                                     "process.ivko", "init.ivko", "modules.ivkb", "kernel.bin"))
    members = (unit, validator, serial, process, init)
    expected = inputs + tuple(replace(entry, data=artifacts[entry.name]) for entry in outputs)
    if (saved != Snapshot(expected, outputs[-1].object_id + 1)
            or any(artifacts[f"{name}.ivkb"] != encode_bundle(members[:count])
                   for count, name in enumerate(ARCHIVES, 2))
            or image != link_ivko(head, archive)):
        raise RuntimeError("the V6 native launch chain changed unrelated data or differs from the hosted linker")
    launch = decode_ivko(unit)
    counts = tuple(sum(fixup.kind == kind for fixup in launch.relocations)
                   for kind in (Kind.CALL32, Kind.DIFF32, Kind.LEA32))
    if launch.version != 2 or len(launch.relocations) != 18 or counts != (1, 16, 1):
        raise RuntimeError("the original catalog did not assemble as the expected 18 typed relocations")
    verify_generated_inputs(pack, artifacts)
    complete = artifacts["complete.pack"]
    verify_unit(validator, complete)
    verify_serial(serial, complete)
    spans, identity = program_spans(process, init, complete)
    verify_catalog(bootstrap, symbols, head, archive, image, spans)
    runtime_trace = boot_services(configuration, scratch / "services", clang, efi, timeout, deny,
                                  spans, identity, run_guest, verify_output)
    boot_trace = boot_probe(configuration, scratch / "boot", efi, image, timeout, success)
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        files = dict(artifacts)
        files.update({"pack": pack, "init.pack": services, "trace.txt": trace + boot_trace,
                      "services.txt": runtime_trace,
                      "seed.raw": (chain / "source.raw").read_bytes(), "export.raw": (chain / "export.raw").read_bytes()})
        for name, data in files.items():
            (evidence / f"native-launch-{profile}-{name}").write_bytes(data)


def check_native_launch(configuration, scratch, console, clang, timeout, evidence, *,
                        run_guest, verify_output, efi=None):
    scratch.mkdir()
    if efi is None:
        _, prior = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = prior.lookup("/notes/BOOTX64.EFI").data
    assembler, linker = build_tools(scratch / "tools", clang, timeout)
    additional_tools = []
    for name in ("kernel_bundler", "compiler", "pack_ivx_slot"):
        output = scratch / "tools" / f"{name}.ivx"
        subprocess.run([sys.executable, ROOT / "tools" / f"build_native_{name}.py", output, "--clang", clang],
                       check=True, timeout=timeout)
        additional_tools.append(output.read_bytes())
    tools = (assembler, linker, *additional_tools)
    for deny in (False, True):
        check_profile(configuration, scratch / ("deny" if deny else "allow"), console, clang, timeout, evidence,
                      efi, tools, deny=deny, run_guest=run_guest, verify_output=verify_output)
    print("PASS V6 compiles and packs both IVX inputs, links every launch payload, and runs the original process and init services", flush=True)
