"""Build and run the original scheduler and early CPL3 paths in QEMU."""

from dataclasses import replace
import re
import shutil
from struct import Struct
import subprocess

from directory_volume import recover_volume
from disk import write_disk
from language.include_pack import encode_include_pack
from language.kernel_linker import Kind, decode_ivko, encode_bundle, link_ivko
from native_cpu_qemu import build_cpu_tools, bundle_steps, constants, source_wrapper
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from native_privileged_qemu import INSTALL, install_guest_payload
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from volume_v6 import Snapshot

PASS = b"INV process probe: scheduler, CPL3 paths, gate restore and frame reclamation passed"
FAIL = b"INV process probe: bootstrap check failed"
TIMEOUT = b"INV process: terminated at PIT tick budget"
PROCESS_FAULT = b"INV process: terminated on vector="
FAULTS = {4: (5, 0x100000), 6: (0x15, 0x40002ff8)}
PROFILES = (0, 4, 6, 8)
INSTALL_MODE = 4
MODULES = ("vectors", "cpu", "memory", "runtime")
SOURCES = ("head", *MODULES[1:])
ABI = ("boot/abi.inc",)
CPU_LAYOUT = ("kernel/cpu-layout.inc",)
PROFILE = "kernel/process-probe-profile.inc"
INVALID = {
    "bad-port.asm": b".kobject2\nout 256, al\n",
    "bad-offset.asm": b".kobject2\n.extern address\nmov eax, offset address\n",
    "bad-layout.asm": b".kobject2\n.set span, end - start\nstart: ret\nend:\n",
}


def declarations(path, names):
    lines = (ROOT / path).read_bytes().splitlines(keepends=True)
    values = []
    for name in names.split():
        line, = (line for line in lines if line.startswith(f".equ {name},".encode("ascii")))
        values.append(line)
    return b"".join(values)


def source_pack(paths, extra=None):
    return encode_include_pack({**{path: (ROOT / path).read_bytes() for path in paths}, **(extra or {})})


def process_sources():
    head_profile = (
        declarations("kernel/entry.s", "IMAGE_VOLUME_IVX IMAGE_PROCESS_PROBE IMAGE_DESKTOP TASK_ROLE_NONE "
                     "LAUNCH_MALFORMED LAUNCH_DENIED")
        + declarations("kernel/process.inc", "PROCESS_BAD_ARGUMENT")
        + b".equ INVARIANT_DENY_VOLUME_EXEC, 1\n"
    )
    process_profile = (
        declarations("kernel/frames.inc", "FRAME_MIN_ADDRESS FRAME_LIMIT")
        + declarations("kernel/paging.inc", "VM_PD VM_ROOT VM_USER_CODE VM_USER_STACK_TOP")
        + declarations("kernel/scheduler.inc", "TIMER_VECTOR")
        + declarations("kernel/task-layout.inc", "TASKS_BASE TASKS_ACTIVE")
        + declarations("kernel/entry.s", "IMAGE_PROCESS_PROBE")
    )
    cpu = ABI + CPU_LAYOUT + ("kernel/cpu-setup.inc", "kernel/cpu-fault.inc")
    memory = ABI + ("kernel/frames.inc", "kernel/paging.inc")
    runtime = ABI + CPU_LAYOUT + ("kernel/scheduler.inc", "kernel/ipc-runtime.inc")
    process = ABI + CPU_LAYOUT + (PROFILE, "kernel/process.inc")
    process_wrapper = source_wrapper(
        ("process_smoke", "process_guest_start", "process_guest_end", "process_fault"),
        ("cpu_vector_syscall", "cpu_install_irq", "cpu_write_gate", "launch_admit",
         "vm_zero_frame", "vm_create_user", "vm_destroy_user", "frame_free",
         "ipc_send", "ipc_receive", "task_fault", "serial_string", "cpu_report_fault"), process,
    ).removeprefix(b".kobject2\n").replace(f'.include "{PROFILE}"\n'.encode("ascii"), process_profile)
    return {
        "head.asm": (ROOT / "language/examples/kernel-process-probe.asm").read_bytes(),
        "head.pack": source_pack(ABI + CPU_LAYOUT + ("kernel/launch-admit.inc", "kernel/print-newline.inc",
                                                    "boot/serial.inc"), {PROFILE: head_profile}),
        "cpu.asm": source_wrapper(("cpu_init", "cpu_install_irq", "cpu_write_gate", "cpu_report_fault",
                                   "cpu_unhandled_vector"),
                                  ("cpu_vector_table", "process_fault", "serial_string", "serial_hex64",
                                   "print_newline"), cpu),
        "cpu.pack": source_pack(cpu),
        "memory.asm": source_wrapper(("frame_init", "frame_owned", "frame_free", "vm_init", "vm_zero_frame",
                                      "vm_create_user", "vm_destroy_user"), (), memory),
        "memory.pack": source_pack(memory),
        "runtime.asm": source_wrapper(("scheduler_run", "ipc_reset", "ipc_send", "ipc_receive"),
                                      ("vm_zero_frame", "frame_free", "cpu_install_irq", "serial_string",
                                       "serial_hex64", "print_newline"), runtime),
        "runtime.pack": source_pack(runtime + ("kernel/scheduler-pic.inc",)),
        **{f"process{mode}.asm": f".kobject2\n.equ INVARIANT_TEST, {mode}\n".encode("ascii") + process_wrapper
           for mode in PROFILES},
        "process.pack": source_pack(ABI + CPU_LAYOUT + ("kernel/process.inc", "kernel/process-guest.inc",
                                                     "kernel/process-gates.inc", "kernel/process-fault.inc",
                                                     "kernel/process-fault-message.inc")),
    }


def guest_chain(configuration, scratch, console, tools, efi, timeout):
    stride, mask = constants()
    inputs = {"vector-table.ivx": tools["vector-table.ivx"], "assembler.ivx": tools["assembler.ivx"],
              "bundler.ivx": tools["bundler.ivx"], "linker.ivx": tools["linker.ivx"],
              "native-disk.ivx": tools["native-disk.ivx"], "BOOTX64.EFI": efi,
              "vectors.ivc": Struct("<4sIII").pack(b"IVCV", 1, stride, mask), **process_sources(), **INVALID}
    entries = (NOTE_DIRECTORY, *(file(index, name, data)
                                 for index, (name, data) in enumerate(inputs.items(), 3)))
    names = (*(f"{name}.ivko" for name in (*SOURCES, "vectors")),
             *(f"process{mode}.ivko" for mode in PROFILES),
             *(f"core-{index}.ivkb" for index in range(2, len(MODULES) + 1)),
             *(f"process{mode}.{extension}" for mode in PROFILES for extension in ("ivkb", "bin")),
             "INSTALL.BIN")
    targets = tuple(file(index, name, PRIOR, parent=2) for index, name in enumerate(names, len(inputs) + 3))
    saved, trace = v6_session(configuration, scratch, console, entries + targets, [
        run("vector-table", "vectors.ivc", "/notes/vectors.ivko"),
        *(run("assembler", f"{name}.asm", f"/notes/{name}.ivko", f"{name}.pack") for name in SOURCES),
        *(run("assembler", f"process{mode}.asm", f"/notes/process{mode}.ivko", "process.pack")
          for mode in PROFILES),
        *(run("assembler", name, "/notes/runtime.ivko", status=1) for name in INVALID),
        *bundle_steps("core", MODULES),
        *(step for mode in PROFILES for step in (
            run("bundler", f"/notes/core-{len(MODULES)}.ivkb", f"/notes/process{mode}.ivkb",
                f"/notes/process{mode}.ivko"),
            run("linker", "/notes/head.ivko", f"/notes/process{mode}.bin", f"/notes/process{mode}.ivkb"),
        )),
        run("native-disk", "BOOTX64.EFI", INSTALL, f"/notes/process{INSTALL_MODE}.bin"),
    ], len(targets) + 1, timeout)
    artifacts = {name: saved.lookup(f"/notes/{name}").data for name in names}
    expected = entries + tuple(replace(target, data=artifacts[target.name]) for target in targets)
    if saved != Snapshot(expected, targets[-1].object_id + 1):
        raise RuntimeError("the process build changed unrelated guest files")
    modules = tuple(artifacts[f"{name}.ivko"] for name in MODULES)
    head = artifacts["head.ivko"]
    if len(decode_ivko(head).code) % stride:
        raise RuntimeError("the linked process vector table is misaligned")
    for mode in PROFILES:
        stem = f"process{mode}"
        process = artifacts[f"{stem}.ivko"]
        archive = artifacts[f"{stem}.ivkb"]
        if archive != encode_bundle((*modules, process)) or artifacts[f"{stem}.bin"] != link_ivko(head, archive):
            raise RuntimeError(f"{stem} differs from the hosted bundle or link")
        branches = {(rel.kind, rel.lhs) for rel in decode_ivko(process).relocations}
        if not {(Kind.LEA32, "cpu_vector_syscall"), (Kind.JCC32, "task_fault"),
                (Kind.CALL32, "launch_admit"), (Kind.CALL32, "cpu_report_fault")} <= branches:
            raise RuntimeError(f"{stem} lacks the original process boundaries")
    return artifacts, trace


def boot_process(configuration, scratch, efi, image, mode, timeout):
    scratch.mkdir()
    disk = scratch / "probe.raw"
    write_disk(disk, efi, image, exclusive=True)
    return check_process_boot(configuration, scratch, disk, mode, timeout)


def check_process_boot(configuration, scratch, disk, mode, timeout, *, installed=False):
    args = command(configuration, disk, scratch, no_vga=True, export_volume=not installed,
                   installed_disk=installed, data_readonly=installed)
    result = subprocess.run(args, input=b"", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    trace = result.stdout
    if result.returncode != EXPORT_EXIT_STATUS or PASS not in trace or FAIL in trace or b"INV panic:" in trace:
        raise RuntimeError(f"original guest process profile {mode} failed: {trace!r}")
    pit = b"INV kernel: PIT preempted two kernel threads; ticks 0x0000000000000009"
    if pit not in trace:
        raise RuntimeError(f"guest scheduler did not preempt both kernel workers in profile {mode}: {trace!r}")
    if (TIMEOUT in trace) != (mode == 8) or (PROCESS_FAULT in trace) != (mode in FAULTS):
        raise RuntimeError(f"wrong termination path in profile {mode}: {trace!r}")
    if mode in FAULTS:
        error, address = FAULTS[mode]
        report = (PROCESS_FAULT + f"0x{14:016x} error=0x{error:016x} rip=0x".encode("ascii")
                  + rb"[0-9a-f]{16}" + f" cr2=0x{address:016x}".encode("ascii"))
        if not re.search(report, trace):
            raise RuntimeError(f"unexpected process fault frame in profile {mode}: {trace!r}")
    return trace


def check_native_process(configuration, scratch, console, clang, timeout, evidence, *, efi=None):
    scratch.mkdir()
    if efi is None:
        _, snapshot = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = snapshot.lookup("/notes/BOOTX64.EFI").data
    tools = build_cpu_tools(scratch / "tools", clang, timeout)
    chain = scratch / "chain"
    artifacts, trace = guest_chain(configuration, chain, console, tools, efi, timeout)
    boots = {f"profile{mode}.txt": boot_process(configuration, scratch / f"profile{mode}", efi,
                                               artifacts[f"process{mode}.bin"], mode, timeout)
             for mode in PROFILES}
    image = artifacts[f"process{INSTALL_MODE}.bin"]
    if len(image) <= 8192:
        raise RuntimeError("the original process probe no longer exercises widened native packaging")
    installed, install_trace = install_guest_payload(
        configuration, scratch, chain / "export.raw", efi, image, artifacts["INSTALL.BIN"], clang, timeout,
    )
    before = installed.read_bytes()
    cold = scratch / "cold"
    cold.mkdir()
    cold_trace = check_process_boot(configuration, cold, installed, INSTALL_MODE, timeout, installed=True)
    direct_trace = boots[f"profile{INSTALL_MODE}.txt"]
    direct_faults = [line for line in direct_trace.splitlines() if PROCESS_FAULT in line]
    installed_faults = [line for line in cold_trace.splitlines() if PROCESS_FAULT in line]
    if installed.read_bytes() != before or installed_faults != direct_faults:
        raise RuntimeError("cold boot changed the installed disk or the original CPL3 fault report")

    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        for name, data in {**artifacts, **boots, "trace.txt": trace, "install.txt": install_trace,
                           "cold.txt": cold_trace,
                           "seed.raw": (chain / "source.raw").read_bytes(),
                           "export.raw": (chain / "export.raw").read_bytes()}.items():
            (evidence / f"native-process-{name}").write_bytes(data)
        shutil.copyfile(installed, evidence / "native-process-installed.raw")
    print("PASS V6 builds the original scheduler and CPL3 paths, contains faults and timeouts, reclaims frames, "
          "and installs and cold-boots the process fault image", flush=True)
