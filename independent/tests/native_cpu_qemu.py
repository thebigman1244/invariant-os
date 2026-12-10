"""Exercise guest-produced CPU setup, vectors, and fault handling in QEMU."""

from dataclasses import replace
import re
import shutil
from struct import Struct, unpack_from
import subprocess
import sys

from build import assemble_kernel
from directory_volume import recover_volume
from disk import write_disk
from language.include_pack import encode_include_pack
from language.kernel_linker import Kind, Relocation, decode_ivko, encode_bundle, link_ivko
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from native_launch_qemu import coff_symbols
from native_privileged_qemu import MEMBERS, build_privileged_tools, install_export, scoped_sources
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from volume_v6 import Snapshot

VECTOR_OK = b"INV CPU vectors: normalized frames for 3, 32, 128, 255 and GP passed"
VECTOR_FAIL = b"INV CPU vectors: interrupt frame check failed"
MEMORY_OK = b"INV CPU probe: original memory and CPU setup passed"
FAULT_FAIL = b"INV CPU probe: unexpected fault path"
PANIC = b"INV panic: halted (CLI/HLT)"
INSTALL = "/notes/INSTALL.BIN"
TABLE = "/notes/vectors.ivko"
RETURN_ORDER = ("vectors", "setup", "serial")
FAULT_ORDER = ("vectors", "cpu", "frameheap", "paging", "display")


def constants():
    data = (ROOT / "kernel/cpu-layout.inc").read_bytes()

    def value(name):
        result, = re.findall(rb"^\.equ " + name + rb", (0x[0-9a-f]+|[0-9]+)(?: +#.*)?$", data, re.M)
        return int(result, 0)

    return value(b"CPU_VECTOR_STRIDE"), value(b"CPU_ERROR_CODE_MASK")


def source_wrapper(exports, imports, includes):
    return ("\n".join((
        ".kobject2", *(f".global {name}" for name in exports),
        *(f".extern {name}" for name in imports), *(f'.include "{path}"' for path in includes),
    )) + "\n").encode("ascii")


def cpu_sources():
    memory = scoped_sources()
    abi = ("boot/abi.inc",)
    layout = "kernel/cpu-layout.inc"
    setup = "kernel/cpu-setup.inc"
    fault = "kernel/cpu-fault.inc"
    cpu = abi + (layout, setup)
    cpu_exports = ("cpu_init", "cpu_install_irq", "cpu_write_gate")
    head = abi + (layout, "boot/serial.inc", "kernel/print-newline.inc")
    return {
        **{name: memory[name] for name in ("memory.pack", "paging.pack", "display.pack",
                                         "paging.asm", "display.asm", "serial.asm")},
        "head.pack": encode_include_pack({path: (ROOT / path).read_bytes() for path in head}),
        "cpu.pack": encode_include_pack({path: (ROOT / path).read_bytes() for path in cpu + (fault,)}),
        "frameheap.asm": source_wrapper(
            MEMBERS["frames"][0] + MEMBERS["heap"][0], ("vm_zero_frame",),
            abi + ("kernel/frames.inc", "kernel/heap.inc"),
        ),
        "setup.asm": source_wrapper(cpu_exports, ("cpu_vector_table",), cpu),
        "cpu.asm": source_wrapper(cpu_exports + ("cpu_unhandled_vector", "cpu_report_fault"),
                                  ("cpu_vector_table", "process_fault", "print_newline",
                                   "serial_string", "serial_hex64"), cpu + (fault,)),
        "return.asm": (ROOT / "language/examples/kernel-vector-probe.asm").read_bytes(),
        "fault.asm": (ROOT / "language/examples/kernel-fault-probe.asm").read_bytes(),
    }


def push_value(data, cursor):
    opcode = data[cursor]
    if opcode == 0x6a:
        return unpack_from("<b", data, cursor + 1)[0], cursor + 2
    if opcode == 0x68:
        return unpack_from("<i", data, cursor + 1)[0], cursor + 5
    raise RuntimeError(f"expected push immediate, found {opcode:02x}")


def verify_slots(data, start, stride, mask, target, *, generated):
    for vector in range(256):
        cursor = start + vector * stride
        end = cursor + stride
        if vector >= 32 or not (mask >> vector & 1):
            error, cursor = push_value(data, cursor)
            if error:
                raise RuntimeError(f"vector {vector} has a nonzero synthetic error")
        actual, cursor = push_value(data, cursor)
        if actual != vector:
            raise RuntimeError(f"vector {vector} pushes the incorrect identifier")
        if data[cursor] == 0xe9:
            dest = cursor + 5 + unpack_from("<i", data, cursor + 1)[0]
            cursor += 5
        elif data[cursor] == 0xeb and not generated:
            dest = cursor + 2 + unpack_from("<b", data, cursor + 1)[0]
            cursor += 2
        else:
            raise RuntimeError(f"vector {vector} does not jump to the common entry")
        if dest != target or cursor > end or (generated and data[cursor:end] != b"\x90" * (end - cursor)):
            raise RuntimeError(f"vector {vector} has an invalid branch or slot boundary")


def bundle_steps(label, order):
    previous = "/notes/vectors.ivko"
    for count, member in enumerate(order[1:], 2):
        destination = f"/notes/{label}-{count}.ivkb"
        yield run("bundler", previous, destination, f"/notes/{member}.ivko")
        previous = destination


def guest_chain(configuration, scratch, console, tools, efi, timeout):
    stride, mask = constants()
    manifest = Struct("<4sIII").pack(b"IVCV", 1, stride, mask)
    sources = {**tools, **cpu_sources(), "BOOTX64.EFI": efi,
               "vectors.ivc": manifest, "bad-vectors.ivc": manifest + b"\0"}
    inputs = (NOTE_DIRECTORY, *(file(index, name, data) for index, (name, data) in enumerate(sources.items(), 3)))
    packs = {"return": "head", "fault": "head", "cpu": "cpu", "setup": "cpu",
             "frameheap": "memory", "paging": "paging", "display": "display", "serial": "display"}
    orders = {"return": RETURN_ORDER, "fault": FAULT_ORDER}
    archive_names = tuple(f"{label}-{count}.ivkb" for label, order in orders.items()
                          for count in range(2, len(order) + 1))
    names = ("vectors.ivko", *(f"{name}.ivko" for name in packs), *archive_names,
             "return.bin", "fault.bin", "INSTALL.BIN")
    targets = tuple(file(index, name, PRIOR, parent=2) for index, name in enumerate(names, len(sources) + 3))
    saved, trace = v6_session(configuration, scratch, console, inputs + targets, [
        run("vector-table", "bad-vectors.ivc", TABLE, status=1),
        run("vector-table", "vectors.ivc", TABLE),
        *(run("assembler", f"{name}.asm", f"/notes/{name}.ivko", f"{pack}.pack")
          for name, pack in packs.items()),
        *(step for label, order in orders.items() for step in bundle_steps(label, order)),
        *(run("linker", f"/notes/{label}.ivko", f"/notes/{label}.bin", f"/notes/{label}-{len(order)}.ivkb")
          for label, order in orders.items()),
        run("native-disk", "BOOTX64.EFI", INSTALL, "/notes/fault.bin"),
    ], len(targets) + 1, timeout)
    artifacts = {name: saved.lookup(f"/notes/{name}").data for name in names}
    expected = inputs + tuple(replace(target, data=artifacts[target.name]) for target in targets)
    if saved != Snapshot(expected, targets[-1].object_id + 1):
        raise RuntimeError("the guest CPU workflow changed unrelated files")
    for label, order in orders.items():
        members = tuple(artifacts[f"{name}.ivko"] for name in order)
        for count in range(2, len(order) + 1):
            archive = artifacts[f"{label}-{count}.ivkb"]
            if archive != encode_bundle(members[:count]):
                raise RuntimeError("the guest CPU archive differs from the hosted encoder")
        head = artifacts[f"{label}.ivko"]
        final_archive = artifacts[f"{label}-{len(order)}.ivkb"]
        if len(decode_ivko(head).code) % stride or artifacts[f"{label}.bin"] != link_ivko(head, final_archive):
            raise RuntimeError("the guest CPU image is misaligned or differs from the hosted linker")
    table = decode_ivko(artifacts["vectors.ivko"])
    bridge = 256 * stride
    if (table.version != 2 or len(table.code) != bridge + 5 or table.exports != (("cpu_vector_table", 0), ("cpu_vector_timer", 32 * stride),
                                 ("cpu_vector_syscall", 128 * stride))
            or table.imports != ("cpu_unhandled_vector",)
            or table.relocations != (Relocation(bridge + 1, Kind.JMP32, "cpu_unhandled_vector"),)):
        raise RuntimeError("the guest CPU vector table has the wrong ABI")
    verify_slots(table.code, 0, stride, mask, bridge, generated=True)

    cpu = decode_ivko(artifacts["cpu.ivko"])
    branches = {(fixup.kind, fixup.lhs) for fixup in cpu.relocations if fixup.kind in (Kind.JMP32, Kind.JCC32)}
    if branches != {(Kind.JMP32, "print_newline"), (Kind.JCC32, "process_fault")}:
        raise RuntimeError("the original CPU handler did not preserve its external branches")
    return artifacts, trace


def verify_original_slots(scratch, clang):
    scratch.mkdir()
    bootstrap = assemble_kernel(clang, scratch)
    symbols = coff_symbols((scratch / "entry.obj").read_bytes())
    start = symbols["cpu_vector_table"]
    stride, mask = constants()
    handler = symbols["cpu_unhandled_vector"]
    if (handler - start != 256 * stride or symbols["cpu_vector_timer"] - start != 32 * stride
            or symbols["cpu_vector_syscall"] - start != 128 * stride):
        raise RuntimeError("the original kernel vector slots differ from the guest layout")
    verify_slots(bootstrap, start, stride, mask, handler, generated=False)


def boot_return(configuration, scratch, efi, image, timeout):
    scratch.mkdir()
    disk = scratch / "probe.raw"
    write_disk(disk, efi, image, exclusive=True)
    result = subprocess.run(command(configuration, disk, scratch, no_vga=True, export_volume=True),
                            input=b"", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode != EXPORT_EXIT_STATUS or VECTOR_OK not in result.stdout or VECTOR_FAIL in result.stdout:
        raise RuntimeError(f"normalized interrupt boot failed: {result.stdout!r}")
    return result.stdout


def boot_fault(configuration, scratch, disk, timeout, run_guest, *, installed=False):
    trace, _, halted = run_guest(configuration, disk, scratch, 256, PANIC, timeout, no_vga=True,
                                 installed_disk=installed, data_readonly=installed)
    fault = rb"INV panic: vector=0x000000000000000[eE] error=0x0000000000000000[^\r\n]*cr2=0x0000000000000000"
    if not halted or MEMORY_OK not in trace or not re.search(fault, trace) or FAULT_FAIL in trace:
        raise RuntimeError(f"original CPU fault handler did not report and halt: {trace!r}")
    return trace


def build_cpu_tools(scratch, clang, timeout):
    tools = build_privileged_tools(scratch, clang, timeout)
    generator = scratch / "vector-table.ivx"
    subprocess.run([sys.executable, ROOT / "tools/build_native_vector_table.py",
                    generator, "--clang", clang], check=True, timeout=timeout)
    tools[generator.name] = generator.read_bytes()
    return tools


def check_native_cpu(configuration, scratch, console, clang, timeout, evidence, *, run_guest, efi=None):
    scratch.mkdir()
    if efi is None:
        _, checkpoint = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = checkpoint.lookup("/notes/BOOTX64.EFI").data
    tools = build_cpu_tools(scratch / "tools", clang, timeout)
    verify_original_slots(scratch / "host", clang)

    chain = scratch / "chain"
    artifacts, trace = guest_chain(configuration, chain, console, tools, efi, timeout)
    return_trace = boot_return(configuration, scratch / "return", efi, artifacts["return.bin"], timeout)
    fault_disk = scratch / "fault.raw"
    write_disk(fault_disk, efi, artifacts["fault.bin"], exclusive=True)
    fault_trace = boot_fault(configuration, scratch / "fault", fault_disk, timeout, run_guest)
    installed, install_trace = install_export(configuration, scratch, chain / "export.raw", efi,
                                              {**artifacts, "kernel.bin": artifacts["fault.bin"]}, clang, timeout)
    original = installed.read_bytes()
    cold_trace = boot_fault(configuration, scratch / "cold", installed, timeout, run_guest, installed=True)
    if installed.read_bytes() != original:
        raise RuntimeError("the cold fault probe changed the read-only installed image")
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        files = {**artifacts, "trace.txt": trace + return_trace + fault_trace + install_trace + cold_trace,
                 "vector-table.ivx": tools["vector-table.ivx"],
                 "seed.raw": (chain / "source.raw").read_bytes(),
                 "export.raw": (chain / "export.raw").read_bytes()}
        for name, contents in files.items():
            (evidence / f"native-cpu-{name}").write_bytes(contents)
        shutil.copyfile(installed, evidence / "native-cpu-installed.raw")
    print("PASS V6 builds original CPU code, generates all 256 vectors, and installs the combined image", flush=True)
