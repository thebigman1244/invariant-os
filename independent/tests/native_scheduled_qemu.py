"""Build, install, and boot the original scheduled-task kernel units in QEMU."""

from dataclasses import replace
import shutil
from struct import Struct
import subprocess

from directory_volume import recover_volume
from disk import write_disk
from language.kernel_linker import Kind, decode_ivko, encode_bundle, link_ivko
from native_cpu_qemu import build_cpu_tools, bundle_steps, constants, source_wrapper
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from native_privileged_qemu import INSTALL, install_guest_payload
from native_process_qemu import declarations, source_pack
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from volume_v6 import Snapshot

MODULES = ("vectors", "memory", "registry", "control", "irq")
ASSEMBLED = ("head", *MODULES[1:], "registry-desktop")
PROFILE = "kernel/scheduled-probe-profile.inc"
ABI = "boot/abi.inc"
CPU_LAYOUT = "kernel/cpu-layout.inc"
LAYOUT = "kernel/task-layout.inc"
PROCESS = "kernel/process.inc"
PAGING = "kernel/paging.inc"
SCHEDULER = "kernel/scheduler.inc"
IPC = "kernel/ipc-runtime.inc"
ENTRY = "kernel/entry.s"
FLAGS = b"".join(f".equ INVARIANT_{name}, 0\n".encode("ascii")
                 for name in ("DESKTOP", "TEST", "CONSOLE", "SURFACE_INPUT", "SURFACES"))


def head_sources():
    profile = (
        FLAGS + b".equ INVARIANT_DENY_VOLUME_EXEC, 1\n"
        + declarations(ENTRY, "IMAGE_VOLUME_IVX IMAGE_SCHEDULE_INIT IMAGE_RECEIVER IMAGE_SENDER "
                       "IMAGE_FAULT_SERVICE IMAGE_DESKTOP TASK_ROLE_NONE TASK_ROLE_INIT "
                       "TASK_ROLE_RECEIVER TASK_ROLE_SENDER LAUNCH_DENIED LAUNCH_MALFORMED")
        + declarations(PROCESS, "PROCESS_USER_DATA PROCESS_USER_CODE PROCESS_SELECTOR_MASK PROCESS_GATE "
                       "PROCESS_BAD_ARGUMENT PROCESS_CALL_EXIT PROCESS_CALL_SEND PROCESS_CALL_RECEIVE")
        + declarations(SCHEDULER, "TIMER_VECTOR PIT_DIVISOR")
        + declarations(PAGING, "VM_USER_CODE_MAX_PAGES VM_USER_DATA_MAX_PAGES")
        + declarations(LAYOUT, "TASKS_BASE TASKS_ACTIVE TASKS_FAILURE TASKS_LAUNCHES TASKS_REAPS "
                       "TASKS_IPC_BLOCKS TASKS_IPC_WAKES TASKS_TIMER_SWITCHES TASKS_IDLE_TICKS "
                       "TASK_PID TASK_STATE TASK_CODE TASK_USER_STACK TASK_KERNEL_STACK TASK_USER_DATA "
                       "TASK_FRAME_END TASK_EXIT_STATUS TASK_WAIT_PID TASK_TICKS_LEFT TASK_PREEMPTIONS "
                       "TASK_WAKE_TICK TASK_NET_GRANT TASK_ROLE TASK_TERMINATED TASK_BLOCKED_JOIN "
                       "TASK_PREPARED TASK_BLOCKED_IPC")
    )
    paths = ("kernel/launch-admit.inc",
             IPC, "kernel/process-gates.inc", "kernel/scheduler-pic.inc")
    return {
        "head.asm": (ROOT / "language/examples/kernel-scheduled-probe.asm").read_bytes(),
        "head.pack": source_pack(paths, {
            PROFILE: profile,
            ABI: declarations(ABI, "PAGE_SIZE IMAGE_MAGIC IMAGE_VERSION HANDOFF_MAGIC CTX_MAGIC CTX_MAP "
                              "CTX_MAP_SIZE CTX_DESCRIPTOR_SIZE CTX_WORKSPACE"),
            CPU_LAYOUT: declarations(CPU_LAYOUT, "CPU_GDT CPU_IDT"),
        }),
    }


def scheduled_sources():
    task_abi = (declarations(ABI, "PAGE_SIZE CTX_WORKSPACE")
                + declarations(PAGING, "VM_PD VM_ROOT VM_USER_CODE_MAX_PAGES VM_USER_DATA_MAX_PAGES"))
    registry_profile = (
        task_abi + declarations(PAGING, "VM_USER_CODE VM_USER_CODE_EXT VM_USER_STACK_TOP")
        + declarations(ENTRY, "IMAGE_VOLUME_IVX IMAGE_DESKTOP IMAGE_EDITOR TASK_ROLE_INIT")
        + declarations(IPC, "IPC_WOULD_BLOCK")
        + declarations(PROCESS, "PROCESS_USER_CODE PROCESS_USER_DATA PROCESS_BAD_ARGUMENT")
    )
    control_profile = (FLAGS + task_abi + declarations(CPU_LAYOUT, "CPU_TSS CPU_TSS_RSP0 CPU_IDT CPU_DATA_SELECTOR")
                       + declarations(PROCESS, "PROCESS_GATE") + declarations(SCHEDULER, "TIMER_VECTOR"))
    irq_profile = (
        FLAGS + task_abi
        + declarations(ENTRY, "TASK_ROLE_RECEIVER TASK_ROLE_SENDER")
        + declarations(IPC, "IPC_DENIED IPC_HANDLE IPC_RECEIVE_PID IPC_SEND_PID IPC_WOULD_BLOCK")
        + declarations(PROCESS, "PROCESS_BAD_ARGUMENT PROCESS_CALL_EXIT PROCESS_CALL_RECEIVE PROCESS_CALL_SEND "
                       "PROCESS_TIMEOUT")
    )
    memory = (ABI, "kernel/frames.inc", PAGING)
    registry = (PROFILE, CPU_LAYOUT, LAYOUT, "kernel/task-registry.inc", "kernel/cpu-setup.inc")
    control = (PROFILE, LAYOUT, "kernel/task-run.inc", "kernel/task-control.inc",
               "boot/serial.inc", "kernel/print-newline.inc")
    irq = (PROFILE, LAYOUT, "kernel/task-irq.inc", "kernel/cpu-fault.inc", "kernel/process-fault.inc",
           "kernel/process-fault-message.inc")
    registry_source = source_wrapper(
        ("tasks_prepare", "tasks_publish", "tasks_spawn", "tasks_find", "tasks_find_reserved", "tasks_collect",
         "tasks_release_resources", "cpu_init", "cpu_install_irq", "cpu_write_gate"),
        ("launch_admit", "cpu_vector_table", "vm_zero_frame", "vm_create_user_code_pages",
         "vm_destroy_user", "frame_free"), registry,
    ).removeprefix(b".kobject2\n")
    irq_source = source_wrapper(
        ("task_timer_interrupt", "task_syscall", "task_fault", "task_deadlock_message", "cpu_unhandled_vector"),
        ("tasks_wake_sleepers", "tasks_schedule", "task_service_dispatch", "tasks_restore", "ipc_send",
         "ipc_receive", "tasks_find", "serial_string", "serial_hex64", "print_newline",
         "tasks_release_resources", "vfs_release_owner", "tasks_collect"), irq,
    )
    return {
        **head_sources(),
        "memory.asm": source_wrapper(("frame_init", "frame_owned", "frame_free", "vm_init", "vm_zero_frame",
                                      "vm_create_user_code_pages", "vm_destroy_user"), (), memory),
        "memory.pack": source_pack(memory),
        "registry.asm": b".kobject2\n.equ INVARIANT_DESKTOP, 0\n.equ INVARIANT_TEST, 0\n" + registry_source,
        "registry-desktop.asm": b".kobject2\n.equ INVARIANT_DESKTOP, 1\n.equ INVARIANT_TEST, 0\n" + registry_source,
        "registry.pack": source_pack(registry[1:], {PROFILE: registry_profile}),
        "control.asm": source_wrapper(
            ("tasks_run", "tasks_schedule", "tasks_restore", "tasks_finish", "tasks_wake_sleepers",
             "serial_init", "serial_string", "serial_hex64", "print_newline"),
            ("ipc_reset", "tasks_prepare", "process_install_gate", "task_syscall", "cpu_write_gate",
             "task_timer_interrupt", "cpu_install_irq", "tasks_publish", "pic_timer_start",
             "task_deadlock_message", "process_restore_gate", "cpu_vector_timer", "vfs_release_owner",
             "tasks_release_resources"), control,
        ) + b'newline: .asciz "\\r\\n"\n',
        "control.pack": source_pack(control[1:], {PROFILE: control_profile}),
        # Early-process resume has no saved context in this scheduled-only fixture.
        "irq.asm": irq_source + b"process_resume_kernel: ud2\n",
        "irq.pack": source_pack(irq[1:] + ("kernel/task-save.inc",), {PROFILE: irq_profile}),
    }


def guest_chain(configuration, scratch, console, tools, efi, timeout):
    stride, mask = constants()
    inputs = {
        **tools, "BOOTX64.EFI": efi, "vectors.ivc": Struct("<4sIII").pack(b"IVCV", 1, stride, mask),
        **scheduled_sources(),
    }
    entries = (NOTE_DIRECTORY, *(file(index, name, data)
                                 for index, (name, data) in enumerate(inputs.items(), 3)))
    names = ("vectors.ivko", *(f"{name}.ivko" for name in ASSEMBLED),
             *(f"modules-{count}.ivkb" for count in range(2, len(MODULES) + 1)), "kernel.bin", "INSTALL.BIN")
    targets = tuple(file(index, name, PRIOR, parent=2) for index, name in enumerate(names, len(inputs) + 3))
    archive = f"modules-{len(MODULES)}.ivkb"
    saved, trace = v6_session(configuration, scratch, console, entries + targets, [
        run("vector-table", "vectors.ivc", "/notes/vectors.ivko"),
        *(run("assembler", f"{name}.asm", f"/notes/{name}.ivko", f"{name.split('-')[0]}.pack")
          for name in ASSEMBLED),
        *bundle_steps("modules", MODULES),
        run("linker", "/notes/head.ivko", "/notes/kernel.bin", f"/notes/{archive}"),
        run("native-disk", "BOOTX64.EFI", INSTALL, "/notes/kernel.bin"),
    ], len(targets) + 1, timeout)
    artifacts = {name: saved.lookup(f"/notes/{name}").data for name in names}
    expected = entries + tuple(replace(target, data=artifacts[target.name]) for target in targets)
    if saved != Snapshot(expected, targets[-1].object_id + 1):
        raise RuntimeError("guest scheduled-task build changed unrelated files")
    members = tuple(artifacts[f"{name}.ivko"] for name in MODULES)
    for count in range(2, len(MODULES) + 1):
        if artifacts[f"modules-{count}.ivkb"] != encode_bundle(members[:count]):
            raise RuntimeError("scheduled-task archive differs from the hosted encoder")
    head = artifacts["head.ivko"]
    if (len(decode_ivko(head).code) % stride
            or artifacts["kernel.bin"] != link_ivko(head, artifacts[archive])):
        raise RuntimeError("scheduled-task image is misaligned or differs from the hosted link")
    control = decode_ivko(artifacts["control.ivko"])
    irq = decode_ivko(artifacts["irq.ivko"])
    if not any(rel.kind == Kind.LEA32 and rel.lhs == "cpu_vector_timer" for rel in control.relocations):
        raise RuntimeError("scheduled control did not retain the timer restoration target")
    if not any(rel.kind == Kind.JMP32 and rel.lhs == "tasks_schedule" for rel in irq.relocations):
        raise RuntimeError("scheduled interrupts did not retain the scheduler transfer")
    if decode_ivko(artifacts["registry-desktop.ivko"]).code == decode_ivko(artifacts["registry.ivko"]).code:
        raise RuntimeError("desktop and headless registry variants unexpectedly match")
    return artifacts, trace


SUCCESS = b"INV scheduled probe: admission, PIT, IPC, fault isolation and frame cleanup passed"
FAILURE = b"INV scheduled probe: failure status 0x"
FAULT_COUNT = 6


def boot_scheduled(configuration, scratch, disk, timeout, *, installed=False):
    scratch.mkdir()
    args = command(configuration, disk, scratch, no_vga=True, export_volume=not installed,
                   installed_disk=installed, data_readonly=installed)
    result = subprocess.run(args, input=b"", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    trace = result.stdout
    if (result.returncode != EXPORT_EXIT_STATUS or SUCCESS not in trace
            or FAILURE in trace or b"INV panic:" in trace or b"INV tasks error:" in trace):
        raise RuntimeError(f"guest scheduled-task boot failed: {trace!r}")
    faults = [line for line in trace.splitlines() if b"INV process: terminated on vector=" in line]
    if len(faults) != FAULT_COUNT or any(b"vector=0x0000000000000006 error=0x0000000000000000" not in line
                                        for line in faults):
        raise RuntimeError(f"guest scheduler did not contain all expected user faults: {trace!r}")
    return trace


def check_native_scheduled(configuration, scratch, console, clang, timeout, evidence, *, efi=None):
    scratch.mkdir()
    if efi is None:
        _, snapshot = recover_volume((scratch.parent / "native-boot/chain/export.raw").read_bytes())
        efi = snapshot.lookup("/notes/BOOTX64.EFI").data
    tools = build_cpu_tools(scratch / "tools", clang, timeout)
    chain = scratch / "chain"
    artifacts, trace = guest_chain(configuration, chain, console, tools, efi, timeout)
    image = artifacts["kernel.bin"]
    disk = scratch / "probe.raw"
    write_disk(disk, efi, image, exclusive=True)
    direct = boot_scheduled(configuration, scratch / "direct", disk, timeout)
    installed, installation = install_guest_payload(configuration, scratch, chain / "export.raw", efi, image,
                                                    artifacts["INSTALL.BIN"], clang, timeout)
    before = installed.read_bytes()
    cold = boot_scheduled(configuration, scratch / "cold", installed, timeout, installed=True)
    if installed.read_bytes() != before:
        raise RuntimeError("read-only scheduled-task cold boot changed its installed disk")
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        files = {**artifacts, "trace.txt": trace, "direct.txt": direct, "install.txt": installation,
                 "cold.txt": cold, "seed.raw": (chain / "source.raw").read_bytes(),
                 "export.raw": (chain / "export.raw").read_bytes()}
        for name, data in files.items():
            (evidence / f"native-scheduled-{name}").write_bytes(data)
        shutil.copyfile(installed, evidence / "native-scheduled-installed.raw")
    print("PASS V6 builds and installs the original scheduled-task kernel, and cold-boots its ring-3 workload",
          flush=True)
