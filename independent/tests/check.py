"""Check deterministic builds and boot the production loader in QEMU."""

import argparse
import concurrent.futures
from hashlib import sha256
import json
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from uuid import UUID
from zlib import crc32
from threading import Thread
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from atomic_output_qemu import check_atomic_output
from build import ROOT, assemble_kernel, build
from console_qemu import check_console, check_denied_volume_launch, check_export
from desktop_qemu import check_desktop
from editor_large_qemu import check_large_editor
from editor_v5_qemu import check_editor_v5
from expanded_volume_qemu import check_expanded_volume
from functions_qemu import check_functions_console
from input_qemu import check_input
from installed_qemu import check_installed_disk
from language_data_qemu import check_language_data
from large_volume_qemu import check_large_volume
from linker_qemu import check_linked_console
from local_large_volume_qemu import check_local_large_volume
from locals_qemu import check_locals_console
from loops_qemu import check_loops_console
from native_active_includes_qemu import check_native_active_includes
from native_alignment_qemu import check_native_alignment
from native_raw_loader_qemu import check_native_raw_loader
from native_alu_qemu import check_native_alu
from native_assembler_qemu import check_native_assembler
from native_assembler_v2_qemu import check_native_assembler_v2
from native_assembler_v5_qemu import check_native_assembler_v5
from native_boot_macro_qemu import check_native_boot_macro
from native_boot_qemu import check_native_boot
from native_compiler_qemu import check_native_compiler
from native_conditionals_qemu import check_native_conditionals
from native_constants_qemu import check_native_constants
from native_data_directives_qemu import check_native_data_directives
from native_functions_qemu import check_native_functions
from native_incbin_qemu import check_native_incbin
from native_include_pack_qemu import check_native_include_pack
from native_include_qemu import check_native_include
from native_indexed_qemu import check_native_indexed
from native_install_qemu import check_native_install
from native_install_payload_qemu import check_native_install_payload
from native_ivkb_qemu import check_native_ivkb
from native_ivko_qemu import check_native_ivko
from native_ivko_v2_qemu import check_native_ivko_v2
from native_launch_qemu import check_native_launch
from native_cpu_qemu import check_native_cpu
from native_process_qemu import check_native_process
from native_scheduled_qemu import check_native_scheduled
from native_privileged_qemu import check_native_privileged
from native_disk_v6_qemu import check_native_disk_v6
from native_compiler_v6_qemu import check_native_compiler_v6
from native_pack_ivx_slot_qemu import check_native_pack_ivx_slot
from native_linker_qemu import check_native_linker
from native_local_labels_qemu import check_native_local_labels
from native_logic_qemu import check_native_logic
from native_memory_alu_qemu import check_native_memory_alu
from native_memory_qemu import check_native_memory
from native_narrow_memory_qemu import check_native_narrow_memory
from native_narrow_register_qemu import check_native_narrow_register
from native_rip_immediate_qemu import check_native_rip_immediate
from native_rip_qemu import check_native_rip
from native_shift_extend_qemu import check_native_shift_extend
from native_strings_qemu import check_native_strings
from output_qemu import check_output
from directory_qemu import check_directory_volumes
from surface_input_qemu import check_surface_input
from surface_qemu import check_surfaces
from ethernet_qemu import check_arp_echo, check_ethernet, check_ipv4_echo, check_udp, check_udp_task
from typed_export_qemu import check_typed_export
from task_data_qemu import check_task_data
from task_data_v2_qemu import check_task_data_v2
from wide_volume_qemu import check_wide_volume
from v5_output_qemu import check_v5_output
from v6_detached_qemu import check_detached_v6
from v6_publication_qemu import check_v6_publication
from disk import write_disk
from mkvolume import volume_image
from generations import SLOT_SIZE, SLOT_STARTS, create_volume, replace_volume, replacement_writes, slot_footer
from language.compiler import compile_source
from run_qemu import add_options, command, qemu_configuration

IDLE = b"INV kernel: idle (CLI/HLT)"
PANIC = b"INV panic: halted (CLI/HLT)"
KERNEL = b"Invariant OS 0.2.0 development | original kernel | boot services exited"
LOADER = b"INV loader: UEFI x86-64 entry"
FORMAT_ERROR = b"INV loader error: invalid KERNEL.BIN header or bounds 0x8000000000000001"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def checksum(path):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_gpt(path):
    sector_bytes = 512
    disk_sectors = path.stat().st_size // sector_bytes
    backup_lba = disk_sectors - 1
    esp_type = UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b").bytes_le
    tables = []
    with path.open("rb") as disk:
        mbr = disk.read(sector_bytes)
        require(mbr[450] == 0xEE and mbr[510:] == b"\x55\xaa", "invalid protective MBR")
        for current, alternate in ((1, backup_lba), (backup_lba, 1)):
            disk.seek(current * sector_bytes)
            header = bytearray(disk.read(sector_bytes))
            require(header[:8] == b"EFI PART", f"GPT header missing at LBA {current}")
            size, digest = struct.unpack_from("<II", header, 12)
            require(92 <= size <= sector_bytes, "invalid GPT header size")
            struct.pack_into("<I", header, 16, 0)
            require(crc32(header[:size]) == digest, f"GPT header CRC mismatch at LBA {current}")
            location, other = struct.unpack_from("<QQ", header, 24)
            require((location, other) == (current, alternate), "invalid GPT header linkage")
            table_lba, entries, entry_bytes, digest = struct.unpack_from("<QIII", header, 72)
            length = entries * entry_bytes
            require(entries >= 1 and entry_bytes >= 128 and
                    table_lba * sector_bytes + length <= path.stat().st_size,
                    "invalid GPT table extent")
            disk.seek(table_lba * sector_bytes)
            table = disk.read(length)
            require(crc32(table) == digest, f"GPT table CRC mismatch at LBA {table_lba}")
            require(table[:16] == esp_type, "first partition is not an EFI System Partition")
            tables.append(table)
        require(tables[0] == tables[1], "primary and backup GPT tables disagree")
    print("PASS protective MBR and both GPT header/table CRCs", flush=True)


def collect_qmp(stream, messages):
    for line in stream:
        messages.put(json.loads(line))
    messages.put(None)


def qmp_response(messages, predicate):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        try:
            response = messages.get(timeout=max(0, deadline - monotonic()))
        except Empty:
            break
        require(response is not None, "QEMU closed its monitor")
        if predicate(response):
            return response
    raise RuntimeError("timed out waiting for QEMU monitor")


def qmp_execute(process, messages, name, arguments=None):
    request = {"execute": name, "id": name}
    if arguments:
        request["arguments"] = arguments
    process.stdin.write(json.dumps(request) + "\n")
    process.stdin.flush()
    response = qmp_response(messages, lambda event: event.get("id") == name)
    require("return" in response, f"QEMU monitor error: {response}")
    return response["return"]


def connect_qmp(process, messages):
    qmp_response(messages, lambda event: "QMP" in event)
    qmp_execute(process, messages, "qmp_capabilities")


def observe_idle(process, messages, *, connected=False):
    if not connected:
        connect_qmp(process, messages)
    deadline = monotonic() + 5
    while monotonic() < deadline:
        dump = qmp_execute(process, messages, "human-monitor-command",
                           {"command-line": "info registers"})
        flags = re.search(r"\b(?:E|R)FL=([0-9a-fA-F]+)", dump)
        rip = re.search(r"\bRIP=([0-9a-fA-F]+)", dump)
        if flags and rip and re.search(r"\bHLT=1\b", dump) and not int(flags[1], 16) & 0x200:
            return f"QEMU CPU 0: HLT=1 IF=0 RIP=0x{rip[1]}"
        sleep(0.05)
    raise RuntimeError("CPU did not halt with interrupts disabled")


def inject_keyboard(process, messages):
    for key_group in (("a",), ("shift", "a"), ("1",), ("backspace",), ("ret",)):
        keys = [{"type": "qcode", "data": key} for key in key_group]
        qmp_execute(process, messages, "send-key", {"keys": keys, "hold-time": 20})
        sleep(0.07)


def inject_mouse(process, messages):
    qmp_execute(process, messages, "send-key",
                {"keys": [{"type": "qcode", "data": "a"}], "hold-time": 20})
    for dx, dy, down in ((-17, 23, True), (9, -12, False)):
        events = [
            {"type": "rel", "data": {"axis": "x", "value": dx}},
            {"type": "rel", "data": {"axis": "y", "value": dy}},
            {"type": "btn", "data": {"button": "left", "down": down}},
        ]
        qmp_execute(process, messages, "input-send-event", {"events": events})
        sleep(0.07)


def run_guest(configuration, image, scratch, memory, marker, timeout, *,
              data_fixture=None, data_readonly=False, capture_display=False,
              no_vga=False, keyboard_input=False, mouse_input=False, installed_disk=False):
    scratch.mkdir()
    serial = scratch / "serial.log"
    stderr = scratch / "qemu-error.log"
    args = command(configuration, image, scratch, memory, f"file:{serial}",
                   data_fixture=data_fixture, data_readonly=data_readonly, no_vga=no_vga, installed_disk=installed_disk)
    args += ["-qmp", "stdio"]
    with stderr.open("w", encoding="utf-8") as error_stream:
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=error_stream, text=True, encoding="utf-8") as process:
            messages = Queue()
            reader = Thread(target=collect_qmp, args=(process.stdout, messages), daemon=True)
            reader.start()
            start = monotonic()
            input_sent = False
            try:
                while monotonic() - start < timeout:
                    output = serial.read_bytes() if serial.is_file() else b""
                    if not input_sent:
                        if keyboard_input and b"INV input: waiting for QEMU keyboard" in output:
                            connect_qmp(process, messages)
                            inject_keyboard(process, messages)
                            input_sent = True
                        elif mouse_input and b"INV input: waiting for QEMU mouse" in output:
                            connect_qmp(process, messages)
                            inject_mouse(process, messages)
                            input_sent = True
                    if marker + b"\r\n" in output:
                        elapsed = monotonic() - start
                        halted = observe_idle(process, messages, connected=input_sent) if marker in (IDLE, PANIC) else None
                        if capture_display:
                            screenshot = scratch / "display.ppm"
                            qmp_execute(process, messages, "screendump", {"filename": str(screenshot.resolve())})
                        return output, elapsed, halted
                    require(process.poll() is None, f"QEMU exited with {process.returncode}")
                    sleep(0.05)
                raise RuntimeError(f"startup marker not seen within {timeout:g}s")
            except RuntimeError as error:
                trace = serial.read_bytes().decode("ascii", errors="replace") if serial.exists() else ""
                raise RuntimeError(f"{scratch.name}: {error}\n{trace}\n{stderr.read_text()}") from error
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                reader.join(timeout=5)


def verify_calibration(screenshot):
    raster = screenshot.read_bytes()
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\n", raster)
    require(header is not None, "QEMU did not produce a binary RGB screenshot")
    width, height = (int(value) for value in header.groups())
    pixels = raster[header.end():]
    require(width >= 12 and height >= 8 and len(pixels) == width * height * 3,
            "invalid QEMU screenshot dimensions")
    columns = (width // 6, width // 2, 5 * width // 6)
    for y, colors in (
        (height // 8, (b"\xff\x00\x00", b"\x00\xff\x00", b"\x00\x00\xff")),
        (7 * height // 8, (b"\xff\xff\xff", b"\x80\x80\x80", b"\x00\x00\x00")),
    ):
        for x, expected in zip(columns, colors):
            offset = (y * width + x) * 3
            require(pixels[offset:offset + 3] == expected,
                    f"framebuffer sample at {x},{y} differed from the expected calibration color")
    return f"{width}x{height}"


def verify_output(output, success, *, volume_program=False, faulting_volume_program=False):
    require(LOADER in output, "independent firmware entry marker missing")
    if not success:
        require(KERNEL not in output and IDLE not in output,
                "invalid kernel unexpectedly reached original kernel code")
        return None
    validated = b"INV loader: KERNEL.BIN validated"
    require(validated in output and KERNEL in output and
            output.index(LOADER) < output.index(validated) < output.index(KERNEL) < output.index(IDLE),
            "incorrect boot stage order")
    require(re.search(rb"INV kernel: firmware revision 0x[0-9a-f]{16}", output),
            "firmware revision missing")
    for stage in (b"GDT/TSS/IDT ready", b"allocatable frames", b"owned paging", b"heap allocation checked",
                  b"PIT preempted two kernel threads", b"two CPL3 images used private pages and syscalls",
                  b"CPL3 capability FIFO transfer and denials checked",
                  b"compiled IVX1 tasks returned 42 and overflow status 255", b"allocator frames in use"):
        require(b"INV kernel: " + stage in output, f"kernel stage missing: {stage.decode()}")
    ticks = re.search(rb"PIT preempted two kernel threads; ticks 0x([0-9a-f]{16})", output)
    require(ticks and int(ticks[1], 16) >= 9, "insufficient hardware timer interrupts")
    require(re.search(rb"INV kernel: CPU vendor [ -~]{12}\r\n", output),
            "CPUID vendor missing")
    task_counts = {}
    require(b"INV kernel: init supervised eight service cycles" in output,
            "native init failed to supervise its service cycles")
    for label in (b"context switches", b"PIT task switches", b"IPC blocks", b"IPC wakes",
                  b"launched", b"reaped", b"idle PIT ticks"):
        match = re.search(rb"INV sched: " + label + rb" 0x([0-9a-f]{16})\r\n", output)
        require(match, f"scheduler counter missing: {label.decode()}")
        task_counts[label] = int(match[1], 16)
    expected_tasks = 26 if volume_program else 25
    require(task_counts[b"launched"] == task_counts[b"reaped"] == expected_tasks,
            f"scheduler did not create and reap the expected tasks: {task_counts}")
    require(task_counts[b"IPC blocks"] == task_counts[b"IPC wakes"] == 8,
            f"blocking IPC did not wake the expected receiver every cycle: {task_counts}")
    require(task_counts[b"PIT task switches"] >= 1 and task_counts[b"context switches"] >= 24,
            f"the timer did not switch active tasks: {task_counts}")
    require(task_counts[b"idle PIT ticks"] >= 3, "kernel did not idle and wake for timer sleep")
    expected_faults = 9 if faulting_volume_program else 8
    require(output.count(b"INV process: terminated on vector=0x0000000000000006") == expected_faults,
            "init did not supervise all eight faulting services")
    counts = []
    for label in (b"memory descriptors", b"conventional 4 KiB pages"):
        match = re.search(rb"INV kernel: " + label + rb" 0x([0-9a-f]{16})\r\n", output)
        require(match and int(match[1], 16) > 0, f"missing or zero {label.decode()}")
        counts.append(int(match[1], 16))
    return counts[1]


def check_guests(configuration, scratch, first, clang, timeout, evidence, jobs):
    loader = (first / "BOOTX64.EFI").read_bytes()
    kernel = (first / "KERNEL.BIN").read_bytes()
    bad_entry = bytearray(kernel)
    struct.pack_into("<I", bad_entry, 12, len(kernel))
    fixtures = [
        ("missing-kernel", None, b"INV loader error: open KERNEL.BIN 0x800000000000000e"),
        ("truncated-header", kernel[:12], FORMAT_ERROR),
        ("bad-entry", bytes(bad_entry), FORMAT_ERROR),
        ("oversized-kernel", kernel.ljust(65537, b"\x00"), FORMAT_ERROR),
    ]
    image = first / "invariant-os.img"
    cases = [("boot-256", image, 256, IDLE), ("boot-512", image, 512, IDLE)]
    cases.append(("framebuffer-calibration", image, 256, IDLE))
    cases.append(("boot-no-vga", image, 256, IDLE))
    keyboard_image = scratch / "keyboard-input.img"
    write_disk(keyboard_image, loader, assemble_kernel(clang, scratch, test_mode=22))
    cases.append(("keyboard-input", keyboard_image, 256, IDLE))
    mouse_image = scratch / "mouse-input.img"
    write_disk(mouse_image, loader, assemble_kernel(clang, scratch, test_mode=24))
    cases.append(("mouse-input", mouse_image, 256, IDLE))
    for name, payload, marker in fixtures:
        fixture = scratch / f"{name}.img"
        write_disk(fixture, loader, payload)
        cases.append((name, fixture, 256, marker))

    faults = {
        "undefined-instruction": (1, 6, 0, None),
        "null-page": (2, 14, 0, 0),
        "read-only-kernel": (3, 14, 3, None),
        "user-supervisor-read": (4, 14, 5, 0x100000),
        "user-framebuffer-read": (23, 14, 5, 0xffff800000000000),
        "double-fault-ist": (5, 8, 0, None),
        "user-execute-stack": (6, 14, 0x15, 0x40002ff8),
    }
    for name, (mode, _, _, _) in faults.items():
        fixture = scratch / f"{name}.img"
        fault_kernel = assemble_kernel(clang, scratch, test_mode=mode)
        write_disk(fixture, loader, fault_kernel)
        cases.append((name, fixture, 256, IDLE if name.startswith("user-") else PANIC))

    launch_catalog = scratch / "launch-catalog.img"
    write_disk(launch_catalog, loader, assemble_kernel(clang, scratch, test_mode=32))
    cases.append(("launch-catalog", launch_catalog, 256, IDLE))
    user_data = scratch / "user-data.img"
    write_disk(user_data, loader, assemble_kernel(clang, scratch, test_mode=33))
    cases.append(("user-data", user_data, 256, IDLE))

    synthetic = scratch / "allocator-synthetic.img"
    payload = assemble_kernel(clang, scratch, test_mode=7)
    write_disk(synthetic, loader, payload)
    cases.append(("allocator-synthetic", synthetic, 256, IDLE))

    timeout_image = scratch / "user-timeout.img"
    timeout_kernel = assemble_kernel(clang, scratch, test_mode=8)
    write_disk(timeout_image, loader, timeout_kernel)
    cases.append(("user-timeout", timeout_image, 256, IDLE))

    volumes = {
        "volume-read": (12, b"INV kernel: mounted and read an Invariant volume"),
        "volume-directory-crc": (13, b"INV kernel: rejected bad volume directory CRC"),
        "volume-file-crc": (14, b"INV kernel: rejected bad volume file CRC"),
        "volume-init-capability": (15, b"INV kernel: init verified its read-only file handle"),
    }
    for name, mode in (("virtio-block", 10), ("virtio-absent", 11),
                       *((name, config[0]) for name, config in volumes.items())):
        fixture = scratch / f"{name}.img"
        write_disk(fixture, loader, assemble_kernel(clang, scratch, test_mode=mode))
        cases.append((name, fixture, 256, IDLE))

    sector0 = b"B" * 512
    sector1 = bytes((i ^ 0x5a) & 255 for i in range(512))
    tail = b"G" * (13 * 512)
    blank = sector0 + sector1 + b"\0" * 512 + tail

    valid_program = compile_source((ROOT / "userland" / "volume-status.iv").read_text(encoding="utf-8"))
    invalid_program = bytearray(valid_program)
    struct.pack_into("<I", invalid_program, 12, len(invalid_program))
    # A real IVX1 image whose only instruction is UD2.
    fault_program = struct.pack("<4sIII", b"IVX1", 1, 18, 16) + b"\x0f\x0b"
    volume_programs = {"volume-exec": valid_program, "volume-exec-invalid": bytes(invalid_program),
                       "volume-exec-fault": fault_program}
    volumes.update({
        "volume-exec": (0, b"INV sched: volume executable exit 0x0000000000000049"),
        "volume-exec-invalid": (0, b"INV kernel: rejected invalid volume executable"),
        "volume-exec-fault": (0, b"INV sched: volume executable exit 0x0000000000000106"),
    })
    cases.extend((name, image, 256, IDLE) for name in volume_programs)

    commands = [{"service.ivx": compile_source(f"task status {{ {status} to_status exit }}")}
                for status in (73, 74, 75)]
    first_generation = create_volume(commands[0])
    second_generation = replace_volume(first_generation, commands[1])
    (payload_offset, payload), (footer_offset, footer) = replacement_writes(second_generation, commands[2])
    torn_payload = bytearray(second_generation)
    torn_payload[payload_offset:payload_offset + 1024] = payload[:1024]
    torn_footer = bytearray(second_generation)
    torn_footer[payload_offset:payload_offset + SLOT_SIZE] = payload
    torn_footer[footer_offset:footer_offset + 32] = footer[:32]
    invalid_volume = bytearray(replace_volume(second_generation, commands[2]))
    invalid_volume[payload_offset] ^= 1
    invalid_volume[footer_offset:footer_offset + 512] = slot_footer(
        3, invalid_volume[payload_offset:payload_offset + SLOT_SIZE])
    duplicate_generation = bytearray(second_generation)
    duplicate_payload = second_generation[SLOT_STARTS[0]:SLOT_STARTS[0] + SLOT_SIZE]
    duplicate_footer = SLOT_STARTS[0] + SLOT_SIZE
    duplicate_generation[duplicate_footer:duplicate_footer + 512] = slot_footer(2, duplicate_payload)
    generated_volumes = {
        "generation-latest": (second_generation, 74),
        "generation-torn-payload": (bytes(torn_payload), 74),
        "generation-torn-footer": (bytes(torn_footer), 74),
        "generation-invalid-inner": (bytes(invalid_volume), 74),
        "generation-duplicate": (bytes(duplicate_generation), None),
        "generation-replaced": (replace_volume(second_generation, commands[2]), 75),
    }
    cases.extend((name, image, 256, IDLE) for name in generated_volumes)
    write_fixture = scratch / "generation-write.img"
    write_disk(write_fixture, loader, assemble_kernel(clang, scratch, test_mode=16))
    cases.append(("generation-write", write_fixture, 256, IDLE))
    updated_program = compile_source((ROOT / "userland" / "status.iv").read_text(encoding="utf-8"))

    initial_file = b"Original contents.\n"
    replacement_file = b"One durable user replacement.\n"
    guarded_file = b"Unchanged by a user transaction.\n"
    user_write_volume = create_volume({"hello.txt": initial_file, "other.txt": guarded_file})
    expected_user_volume = replace_volume(
        user_write_volume, {"hello.txt": replacement_file, "other.txt": guarded_file})
    old_format_volume = volume_image({"hello.txt": replacement_file, "other.txt": guarded_file})
    user_write_fixture = scratch / "volume-user-write.img"
    user_readonly_fixture = scratch / "volume-user-readonly.img"
    write_disk(user_write_fixture, loader, assemble_kernel(clang, scratch, test_mode=17))
    write_disk(user_readonly_fixture, loader, assemble_kernel(clang, scratch, test_mode=18))
    cases.extend((
        ("volume-user-write", user_write_fixture, 256, IDLE),
        ("volume-user-readonly", user_readonly_fixture, 256, IDLE),
        ("volume-user-v1", user_readonly_fixture, 256, IDLE),
    ))
    user_write_marker = b"INV kernel: init replaced a file through a writable handle"
    user_readonly_marker = b"INV kernel: init read persisted bytes and was denied a write grant"

    initial_create_volume = create_volume({"hello.txt": initial_file})
    created_state = b"State created by native init.\n"
    expected_created_volume = replace_volume(
        initial_create_volume, {"hello.txt": initial_file, "state.txt": created_state})
    full_root_volume = create_volume({"hello.txt": initial_file,
                                     **{f"entry{i}": b"Occupied.\n" for i in range(7)}})
    create_fixture = scratch / "volume-user-create.img"
    create_readonly_fixture = scratch / "volume-create-readonly.img"
    create_full_fixture = scratch / "volume-create-full.img"
    for fixture, mode in ((create_fixture, 19), (create_readonly_fixture, 20), (create_full_fixture, 21)):
        write_disk(fixture, loader, assemble_kernel(clang, scratch, test_mode=mode))
    cases.extend((
        ("volume-user-create", create_fixture, 256, IDLE),
        ("volume-create-readonly", create_readonly_fixture, 256, IDLE),
        ("volume-create-full", create_full_fixture, 256, IDLE),
    ))
    creation_marker = b"INV kernel: init created a durable state file"
    creation_readonly_marker = b"INV kernel: init read persisted state and was denied creation"
    creation_full_marker = b"INV kernel: init was denied creation in a full root directory"

    root_volume = volume_image({"hello.txt": b"Invariant read from a persistent volume.\n",
                                "readme.txt": b"Native volume format 1.\n"})

    def check_case(case):
        name, image, memory, marker = case
        data_fixture = blank if name == "virtio-block" else None
        if name == "generation-write":
            data_fixture = second_generation
        elif name == "volume-user-write":
            data_fixture = user_write_volume
        elif name == "volume-user-readonly":
            data_fixture = expected_user_volume
        elif name == "volume-user-v1":
            data_fixture = old_format_volume
        elif name == "volume-user-create":
            data_fixture = initial_create_volume
        elif name == "volume-create-readonly":
            data_fixture = expected_created_volume
        elif name == "volume-create-full":
            data_fixture = full_root_volume
        elif name in generated_volumes:
            data_fixture = generated_volumes[name][0]
        elif name in volume_programs:
            data_fixture = volume_image({"service.ivx": volume_programs[name]})
        elif name in volumes:
            data_fixture = bytearray(root_volume)
            if name == "volume-directory-crc":
                data_fixture[512] ^= 0x80
            if name == "volume-file-crc":
                data_fixture[1024] ^= 0x80
            data_fixture = bytes(data_fixture)
        output, elapsed, idle = run_guest(configuration, image, scratch / name, memory, marker,
                                          timeout, data_fixture=data_fixture,
                                          data_readonly=(name in volumes or name in generated_volumes or
                                                         name in ("volume-user-readonly", "volume-create-readonly")),
                                          capture_display=name == "framebuffer-calibration", no_vga=name == "boot-no-vga",
                                          keyboard_input=name == "keyboard-input",
                                          mouse_input=name == "mouse-input")
        if name == "keyboard-input":
            require(b"INV input: init verified native keyboard events" in output,
                    "native init did not receive the injected keyboard sequence")
        if name == "mouse-input":
            require(b"INV input: init verified native mouse and keyboard events" in output,
                    "native init did not receive the injected mouse and keyboard events")
        if name == "boot-no-vga":
            require(b"INV kernel: GOP framebuffer calibration drawn" not in output,
                    "headless firmware unexpectedly admitted a framebuffer")
        if name == "framebuffer-calibration":
            require(b"INV kernel: GOP framebuffer calibration drawn" in output,
                    "kernel did not draw to the GOP framebuffer")
            screenshot = scratch / name / "display.ppm"
            dimensions = verify_calibration(screenshot)
            if evidence:
                shutil.copyfile(screenshot, evidence / "framebuffer-calibration.ppm")
            print(f"PASS QMP framebuffer pixels ({dimensions})", flush=True)
        if name == "generation-write":
            require(b"INV kernel: flushed replacement volume generation" in output,
                    "guest did not complete its durable volume replacement")
            persisted = (scratch / name / "data.raw").read_bytes()
            require(persisted == replace_volume(second_generation, {"service.ivx": updated_program}),
                    "guest transaction differs from the expected committed image")
            reboot_out, _, reboot_idle = run_guest(
                configuration, first / "invariant-os.img", scratch / "generation-reboot", memory,
                IDLE, timeout, data_fixture=persisted, data_readonly=True)
            require(b"INV sched: volume executable exit 0x000000000000002a\r\n" in reboot_out,
                    "a fresh guest did not load the persisted replacement file")
            verify_output(reboot_out, True, volume_program=True)
            if evidence:
                serial_lines = [line.decode("ascii") for line in reboot_out.splitlines()
                                if line.startswith((b"INV ", b"Invariant OS "))]
                serial_lines.append(reboot_idle)
                (evidence / "generation-reboot.txt").write_text(
                    "\n".join(serial_lines) + "\n", encoding="utf-8")
        if name == "volume-user-write":
            require(user_write_marker in output, "init's user-mode write checks did not complete")
            persisted = (scratch / name / "data.raw").read_bytes()
            require(persisted == expected_user_volume,
                    "user transaction differed from the expected volume image")
            reboot_out, _, reboot_idle = run_guest(
                configuration, user_readonly_fixture, scratch / "volume-user-reboot", memory,
                IDLE, timeout, data_fixture=persisted, data_readonly=True)
            require(user_readonly_marker in reboot_out,
                    "init could not read the persisted replacement after reboot")
            verify_output(reboot_out, True)
            if evidence:
                serial_lines = [line.decode("ascii") for line in reboot_out.splitlines()
                                if line.startswith((b"INV ", b"Invariant OS "))]
                serial_lines.append(reboot_idle)
                (evidence / "volume-user-reboot.txt").write_text(
                    "\n".join(serial_lines) + "\n", encoding="utf-8")
        if name in ("volume-user-readonly", "volume-user-v1"):
            require(user_readonly_marker in output, "init did not enforce the read-only policy")
            require((scratch / name / "data.raw").read_bytes() == data_fixture,
                    f"{name} unexpectedly changed the secondary disk")
        if name == "volume-user-create":
            require(creation_marker in output, "init's user-mode creation checks did not complete")
            persisted = (scratch / name / "data.raw").read_bytes()
            require(persisted == expected_created_volume,
                    "user-created state file differed from the expected volume image")
            reboot_out, _, reboot_idle = run_guest(
                configuration, create_readonly_fixture, scratch / "volume-create-reboot", memory,
                IDLE, timeout, data_fixture=persisted, data_readonly=True)
            require(creation_readonly_marker in reboot_out,
                    "init could not read the created state file after reboot")
            verify_output(reboot_out, True)
            if evidence:
                serial_lines = [line.decode("ascii") for line in reboot_out.splitlines()
                                if line.startswith((b"INV ", b"Invariant OS "))]
                serial_lines.append(reboot_idle)
                (evidence / "volume-create-reboot.txt").write_text(
                    "\n".join(serial_lines) + "\n", encoding="utf-8")
        if name in ("volume-create-readonly", "volume-create-full"):
            expected_marker = (creation_readonly_marker if name == "volume-create-readonly"
                               else creation_full_marker)
            require(expected_marker in output, f"{name} did not verify the creation denial")
            require((scratch / name / "data.raw").read_bytes() == data_fixture,
                    f"{name} unexpectedly changed the secondary disk")
        if name in generated_volumes:
            status = generated_volumes[name][1]
            prefix = b"INV sched: volume executable exit"
            if status is None:
                require(prefix not in output, f"{name} unexpectedly launched a disk program")
            else:
                expected = prefix + f" 0x{status:016x}\r\n".encode()
                require(expected in output, f"{name} did not launch the selected generation")
            require((scratch / name / "data.raw").read_bytes() == data_fixture,
                    f"{name} changed a read-only volume")
        if name in volumes:
            require(volumes[name][1] in output, f"{name} did not exercise the expected volume path")
            require((scratch / name / "data.raw").read_bytes() == data_fixture,
                    f"{name} changed a read-only volume")
        if name == "virtio-block":
            require(b"INV kernel: virtio block I/O and flush checked" in output,
                    "virtio-block self-test did not run")
            sector2 = bytes((i ^ 0xa5) & 255 for i in range(512))
            require((scratch / name / "data.raw").read_bytes() == sector0 + sector1 + sector2 + tail,
                    "virtio-block write did not persist to exactly LBA2")
        if name == "virtio-absent":
            require(b"INV kernel: absent virtio block device handled" in output,
                    "absent virtio-block self-test did not run")
        if name in faults:
            _, vector, error, address = faults[name]
            prefix = "INV panic: vector" if marker == PANIC else "INV process: terminated on vector"
            report = f"{prefix}=0x{vector:016x} error=0x{error:016x} rip=0x".encode()
            require(report in output and KERNEL in output and (IDLE in output) == (marker == IDLE),
                    f"{name}: unexpected exception report\n{output!r}")
            if address is not None:
                require(f"cr2=0x{address:016x}".encode() in output,
                        f"{name}: incorrect fault address")
        pages = None
        if marker != PANIC:
            pages = verify_output(output, marker == IDLE,
                                  volume_program=(name in ("volume-exec", "volume-exec-fault", "generation-write") or
                                                  (name in generated_volumes and
                                                   generated_volumes[name][1] is not None)),
                                  faulting_volume_program=name == "volume-exec-fault")
            if name == "user-timeout":
                require(b"INV process: terminated at PIT tick budget" in output,
                        "non-yielding user task was not stopped by a timer interrupt")
            if name == "launch-catalog":
                require(b"INV launch: exact images and catalog roles checked" in output,
                        "the kernel did not verify catalog admission")
            if name == "user-data":
                require(b"INV task: prepared publication and grants checked" in output,
                        "the kernel did not exercise prepared task publication")
                require(b"INV task: private NX data pages checked" in output,
                        "the kernel did not exercise frame ownership and usercopy")
            if name == "allocator-synthetic":
                require(b"INV kernel: synthetic frame allocator edge tests passed" in output,
                        "synthetic allocator cases did not run")
        # OVMF emits VT escapes and timestamps on some hosts. Preserve all
        # Invariant stage lines and the independently sampled halt state.
        lines = [line.decode("ascii") for line in output.splitlines()
                 if line.startswith((b"INV ", b"Invariant OS "))]
        if idle:
            lines.append(idle)
        transcript = "\n".join(lines) + "\n"
        if evidence:
            (evidence / f"{name}.txt").write_text(transcript, encoding="utf-8")
        print(f"PASS {name} ({elapsed:.2f}s from QEMU launch to serial marker)", flush=True)
        if idle:
            print(transcript, end="", flush=True)
        return pages

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(check_case, cases))
    require(results[1] > results[0], "conventional memory did not increase with guest RAM")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--build-only", action="store_true")
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None:
        parser.error(f"assembly tool not found: {args.clang}")
    if args.jobs < 1 or args.timeout <= 0:
        parser.error("jobs and timeout must be positive")
    if args.evidence_dir:
        args.evidence_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="invariant-check-") as temp:
        scratch = Path(temp)
        first, second = scratch / "first", scratch / "second"
        build(first, clang)
        build(second, clang)
        for name in ("BOOTX64.EFI", "KERNEL.BIN", "invariant-os.img"):
            digest = checksum(first / name)
            require(digest == checksum(second / name), f"{name} was not reproducible")
            print(f"PASS deterministic {name} sha256={digest}", flush=True)
        verify_gpt(first / "invariant-os.img")
        if not args.build_only:
            configuration = qemu_configuration(args)
            check_guests(configuration, scratch, first, clang, args.timeout, args.evidence_dir, args.jobs)
            check_console(configuration, scratch / "console", clang, args.timeout, args.evidence_dir)
            check_console(configuration, scratch / "headless-console", clang, args.timeout, args.evidence_dir,
                          no_vga=True)
            check_denied_volume_launch(configuration, scratch / "volume-launch-denied", clang,
                                       args.timeout, args.evidence_dir)
            loader = (first / "BOOTX64.EFI").read_bytes()
            check_ethernet(configuration, scratch / "ethernet", loader, clang,
                           args.timeout, args.evidence_dir)
            check_ipv4_echo(configuration, scratch / "ipv4-echo", loader, clang,
                            args.timeout, args.evidence_dir)
            check_arp_echo(configuration, scratch / "arp-echo", loader, clang,
                           args.timeout, args.evidence_dir)
            check_udp(configuration, scratch / "ipv4-udp", loader, clang,
                      args.timeout, args.evidence_dir)
            check_udp_task(configuration, scratch / "ipv4-udp-task", loader, clang,
                           args.timeout, args.evidence_dir)
            console_image = scratch / "console" / "boot" / "invariant-os.img"
            check_linked_console(configuration, scratch / "linked-ivx1", clang, args.timeout,
                                 args.evidence_dir, image=console_image)
            check_locals_console(configuration, scratch / "native-typed-locals", clang, args.timeout,
                                 args.evidence_dir, image=console_image)
            check_functions_console(configuration, scratch / "native-typed-functions", clang, args.timeout,
                                    args.evidence_dir, image=console_image)
            check_loops_console(configuration, scratch / "native-typed-loops", clang, args.timeout,
                                args.evidence_dir, image=console_image)
            check_language_data(configuration, scratch / "native-language-data", clang, args.timeout,
                                args.evidence_dir, image=console_image)
            check_input(configuration, scratch / "native-language-input", console_image,
                        args.timeout, args.evidence_dir)
            check_output(configuration, scratch / "native-language-output", console_image,
                         args.timeout, args.evidence_dir)
            check_native_assembler(configuration, scratch / "native-assembler", console_image,
                                   clang, args.timeout, args.evidence_dir)
            check_native_assembler_v2(configuration, scratch / "native-assembler-ivx2", console_image,
                                      clang, args.timeout, args.evidence_dir)
            check_native_assembler_v5(configuration, scratch / "native-assembler-v5", console_image,
                                      clang, args.timeout, args.evidence_dir)
            check_native_data_directives(configuration, scratch / "native-data-directives", console_image,
                                         clang, args.timeout, args.evidence_dir)
            check_native_strings(configuration, scratch / "native-strings", console_image,
                                 clang, args.timeout, args.evidence_dir)
            check_native_include(configuration, scratch / "native-include", console_image,
                                 clang, args.timeout, args.evidence_dir)
            check_native_include_pack(configuration, scratch / "native-include-pack", console_image,
                                      clang, args.timeout, args.evidence_dir)
            check_native_active_includes(configuration, scratch / "native-active-includes", console_image,
                                         clang, args.timeout, args.evidence_dir)
            check_native_conditionals(configuration, scratch / "native-conditionals", console_image,
                                      clang, args.timeout, args.evidence_dir)
            check_native_logic(configuration, scratch / "native-logic", console_image,
                               clang, args.timeout, args.evidence_dir)
            check_native_boot_macro(configuration, scratch / "native-boot-macro", console_image,
                                    clang, args.timeout, args.evidence_dir)
            check_native_alignment(configuration, scratch / "native-alignment", console_image,
                                   clang, args.timeout, args.evidence_dir)
            check_native_raw_loader(configuration, scratch / "native-raw-loader", clang,
                                    args.timeout, args.evidence_dir)
            check_native_boot(configuration, scratch / "native-boot", console_image, clang,
                              args.timeout, args.evidence_dir)
            check_native_incbin(configuration, scratch / "native-incbin", console_image, clang,
                                args.timeout, args.evidence_dir)
            check_native_install_payload(configuration, scratch / "native-install-payload",
                                         console_image, clang, args.timeout, args.evidence_dir)
            check_detached_v6(configuration, scratch / "detached-v6",
                              console_image, clang, args.timeout, args.evidence_dir)
            check_v6_publication(configuration, scratch / "v6-publication",
                                 console_image, clang, args.timeout, args.evidence_dir)
            check_native_ivko(configuration, scratch / "native-ivko", console_image, clang,
                              args.timeout, args.evidence_dir)
            check_native_ivkb(configuration, scratch / "native-ivkb", console_image, clang,
                              args.timeout, args.evidence_dir)
            check_native_ivko_v2(configuration, scratch / "native-ivko-v2", console_image, clang,
                                 args.timeout, args.evidence_dir)
            check_native_launch(configuration, scratch / "native-launch", console_image, clang,
                                args.timeout, args.evidence_dir, run_guest=run_guest, verify_output=verify_output)
            check_native_compiler_v6(configuration, scratch / "native-compiler-v6", console_image, clang,
                                    args.timeout, args.evidence_dir)
            check_native_pack_ivx_slot(configuration, scratch / "native-pack-ivx-slot", console_image, clang,
                                      args.timeout, args.evidence_dir)
            check_native_privileged(configuration, scratch / "native-privileged", console_image, clang,
                                    args.timeout, args.evidence_dir, run_guest=run_guest,
                                    verify_calibration=verify_calibration)
            check_native_cpu(configuration, scratch / "native-cpu", console_image, clang,
                             args.timeout, args.evidence_dir, run_guest=run_guest)
            check_native_process(configuration, scratch / "native-process", console_image, clang,
                                 args.timeout, args.evidence_dir)
            check_native_scheduled(configuration, scratch / "native-scheduled", console_image, clang,
                                   args.timeout, args.evidence_dir)
            check_native_disk_v6(configuration, scratch / "native-disk-v6", console_image, clang,
                                 args.timeout, args.evidence_dir)
            check_native_linker(configuration, scratch / "native-linker", console_image,
                                clang, args.timeout, args.evidence_dir)
            check_native_memory(configuration, scratch / "native-memory", console_image,
                                clang, args.timeout, args.evidence_dir)
            check_native_indexed(configuration, scratch / "native-indexed", console_image,
                                 clang, args.timeout, args.evidence_dir)
            check_native_rip(configuration, scratch / "native-rip", console_image,
                             clang, args.timeout, args.evidence_dir)
            check_native_rip_immediate(configuration, scratch / "native-rip-immediate", console_image,
                                       clang, args.timeout, args.evidence_dir)
            check_native_local_labels(configuration, scratch / "native-local-labels", console_image,
                                      clang, args.timeout, args.evidence_dir)
            check_native_shift_extend(configuration, scratch / "native-shift-extend", console_image,
                                      clang, args.timeout, args.evidence_dir)
            check_native_constants(configuration, scratch / "native-constants", console_image,
                                   clang, args.timeout, args.evidence_dir)
            check_native_alu(configuration, scratch / "native-alu", console_image,
                             clang, args.timeout, args.evidence_dir)
            check_native_memory_alu(configuration, scratch / "native-memory-alu", console_image,
                                    clang, args.timeout, args.evidence_dir)
            check_native_narrow_memory(configuration, scratch / "native-narrow-memory", console_image,
                                       clang, args.timeout, args.evidence_dir)
            check_native_narrow_register(configuration, scratch / "native-narrow-register", console_image,
                                         clang, args.timeout, args.evidence_dir)
            check_native_compiler(configuration, scratch / "native-compiler", console_image,
                                  clang, args.timeout, args.evidence_dir)
            check_native_functions(configuration, scratch / "native-compiler-functions", console_image,
                                   clang, args.timeout, args.evidence_dir)
            check_export(configuration, scratch / "console-export", console_image,
                         args.timeout, args.evidence_dir)
            check_directory_volumes(configuration, scratch / "typed-volume", console_image,
                                    args.timeout, args.evidence_dir)
            check_large_volume(configuration, scratch / "large-volume", console_image, clang,
                               args.timeout, args.evidence_dir)
            check_large_editor(configuration, scratch / "large-editor", console_image, clang,
                               args.timeout, args.evidence_dir)
            check_editor_v5(configuration, scratch / "editor-v5", clang, args.timeout, args.evidence_dir)
            check_task_data(configuration, scratch / "task-data", console_image,
                            args.timeout, args.evidence_dir)
            check_task_data_v2(configuration, scratch / "task-data-v2", console_image,
                               clang, args.timeout, args.evidence_dir)
            check_typed_export(configuration, scratch / "typed-export", console_image,
                               args.timeout, args.evidence_dir)
            check_installed_disk(configuration, scratch / "installed-disk", clang,
                                 args.timeout, args.evidence_dir)
            check_native_install(configuration, scratch / "native-install", clang,
                                 args.timeout, args.evidence_dir)
            check_surfaces(configuration, scratch / "owned-surfaces", clang,
                           args.timeout, args.evidence_dir)
            check_surface_input(configuration, scratch / "surface-input", clang,
                                args.timeout, args.evidence_dir)
            check_expanded_volume(configuration, scratch / "expanded-volume", console_image, clang,
                                  args.timeout, args.evidence_dir)
            check_wide_volume(configuration, scratch / "wide-volume", console_image, clang,
                              args.timeout, args.evidence_dir)
            check_local_large_volume(configuration, scratch / "v5-volume", console_image, clang,
                                     args.timeout, args.evidence_dir)
            check_v5_output(configuration, scratch / "v5-output", console_image, clang,
                            args.timeout, args.evidence_dir)
            check_atomic_output(configuration, scratch / "atomic-output", console_image, clang,
                                args.timeout, args.evidence_dir,
                                deny_image=scratch / "volume-launch-denied" / "boot" / "invariant-os.img")
            check_desktop(configuration, scratch / "desktop", clang, args.timeout, args.evidence_dir)


if __name__ == "__main__":
    main()
