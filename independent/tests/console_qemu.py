"""Exercise the native console through bytes sent over the emulated UART."""

import json
import os
import signal
import sys
import re
import shutil
import socket
from queue import Empty, Queue
import subprocess
from threading import Thread
from time import monotonic, sleep

import directory_volume
from build import build
from language.assembler import assemble_source
from language.compiler import compile_source
from generations import (
    MAX_GENERATION, SLOT_SIZE, SLOT_STARTS, create_volume, replace_volume, slot_footer,
)
from mkvolume import SECTOR, volume_image
from run_qemu import ROOT, command, export_generation

PROMPT = b"invariant> "


def copy_output(stream, chunks):
    for block in iter(stream.read1, b""):
        chunks.put(block)
    chunks.put(None)


def serial_commands(process, chunks, transcript, timeout):
    def read_until(marker, start):
        deadline = monotonic() + timeout
        while marker not in transcript[start:]:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise RuntimeError(f"serial console did not produce {marker!r}")
            try:
                block = chunks.get(timeout=remaining)
            except Empty as error:
                raise RuntimeError(f"serial console did not produce {marker!r}") from error
            if block is None:
                raise RuntimeError("QEMU closed the serial console")
            transcript.extend(block)
            if len(transcript) > 256 * 1024:
                raise RuntimeError("serial console exceeded the test transcript limit")
        return transcript[start:]

    def enter(line, marker=PROMPT, expected=()):
        start = len(transcript)
        process.stdin.write(line)
        process.stdin.flush()
        output = read_until(marker, start)
        for phrase in expected:
            if phrase not in output:
                raise RuntimeError(f"serial console command {line!r} did not report {phrase!r}")

    return read_until, enter


def qmp_call(monitor, command_name, arguments=None):
    request = {"execute": command_name, "id": command_name}
    if arguments is not None:
        request["arguments"] = arguments
    monitor.write(json.dumps(request).encode() + b"\n")
    monitor.flush()
    for line in monitor:
        reply = json.loads(line)
        if reply.get("id") == command_name:
            if "return" not in reply:
                raise RuntimeError(f"QMP {command_name} failed: {reply}")
            return
    raise RuntimeError("QMP closed while the console was active")


def capture_frame(monitor, screenshot):
    qmp_call(monitor, "screendump", {"filename": str(screenshot.resolve())})
    raster = screenshot.read_bytes()
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\n", raster)
    if not header:
        raise RuntimeError("displayed console did not return a binary RGB frame")
    width, height = (int(value) for value in header.groups())
    pixels = raster[header.end():]
    if len(pixels) != width * height * 3:
        raise RuntimeError("displayed console returned an incomplete RGB frame")
    return width, height, pixels


def check_console_pointer(monitor, scratch, evidence):
    screenshot = scratch / "pointer.ppm"

    def sample(name):
        width, height, pixels = capture_frame(monitor, screenshot)
        if evidence:
            shutil.copyfile(screenshot, evidence / f"native-pointer-{name}.ppm")
        return width, height, pixels

    def key(name):
        qmp_call(monitor, "send-key", {"keys": [{"type": "qcode", "data": name}], "hold-time": 20})
        sleep(0.09)

    def move(dx, dy):
        while dx or dy:
            step_x = max(-90, min(90, dx))
            step_y = max(-90, min(90, dy))
            events = [{"type": "rel", "data": {"axis": axis, "value": value}}
                      for axis, value in (("x", step_x), ("y", step_y)) if value]
            qmp_call(monitor, "input-send-event", {"events": events})
            dx -= step_x
            dy -= step_y
            sleep(0.04)

    def check_overlay(reference, rendered, x, y, minimum_changes):
        if len(rendered) != len(reference):
            raise RuntimeError("console resolution changed during pointer test")
        changes = 0
        overlay_colors = (b"\xf5\xf5\xf5", b"\0\0\0")
        for row in range(height):
            start = row * width * 3
            end = start + width * 3
            if y <= row < y + 16:
                first = start + x * 3
                last = min(end, first + 12 * 3)
                for pixel in range(first, last, 3):
                    if reference[pixel:pixel + 3] != rendered[pixel:pixel + 3]:
                        if rendered[pixel:pixel + 3] not in overlay_colors:
                            raise RuntimeError("pointer composited an unexpected color")
                        changes += 1
                if reference[start:first] == rendered[start:first] and reference[last:end] == rendered[last:end]:
                    continue
            elif reference[start:end] == rendered[start:end]:
                continue
            raise RuntimeError("QEMU pointer left changed pixels outside the current sprite")
        tip = (y * width + x) * 3
        if changes < minimum_changes or rendered[tip:tip + 3] != overlay_colors[0]:
            raise RuntimeError(f"pointer tip or arrow missing at ({x}, {y})")

    width, height, untouched = sample("before")
    key("v")
    typed = sample("keyboard-reference")[2]
    if typed == untouched:
        raise RuntimeError("PS/2 keyboard did not draw the reference character")
    key("backspace")
    if capture_frame(monitor, screenshot)[2] != untouched:
        raise RuntimeError("the reference character was not erased")

    move(-(width // 2 + 90), -(height // 2 + 90))
    check_overlay(untouched, sample("top-left")[2], 0, 0, 70)
    # The first input cell follows eleven 12-pixel characters in the prompt.
    input_x, input_y = 16 + 11 * 12, 16
    move(input_x, input_y)
    check_overlay(untouched, sample("over-input")[2], input_x, input_y, 70)
    key("v")
    check_overlay(typed, sample("over-typed-glyph")[2], input_x, input_y, 70)

    move(width - input_x + 90, height - input_y + 90)
    check_overlay(typed, sample("bottom-right")[2], width - 1, height - 1, 1)
    key("backspace")
    check_overlay(untouched, sample("restored")[2], width - 1, height - 1, 1)
    print("PASS QMP console pointer movement, corner clipping, keyboard and pixel restoration", flush=True)


def capture_console(monitor, scratch, evidence):
    screenshot = scratch / "console.ppm"
    width, height, pixels = capture_frame(monitor, screenshot)
    if pixels[:3] != b"\x15\x1d\x24":
        raise RuntimeError("console background was not displayed")
    foreground = b"\xe4\xed\xf1"
    # The first two cells hold the 'in' in the opening prompt.
    prompt_i = (4, 0, 12, 4, 4, 4, 14)
    # Row 13 begins immediately after cat prints a file with a bare LF.
    for line, column, expected in ((0, 0, prompt_i), (0, 1, (0, 0, 22, 25, 17, 17, 17)),
                                   (13, 0, prompt_i)):
        glyph = []
        for row in range(7):
            start = ((16 + line * 18 + row * 2) * width + 16 + column * 12) * 3
            glyph.append(sum(1 << (4 - pixel) for pixel in range(5)
                             if pixels[start + pixel * 6:start + pixel * 6 + 3] == foreground))
        if tuple(glyph) != expected:
            raise RuntimeError(f"console prompt glyph at {line},{column} did not render correctly")
    lit = sum(pixels[i:i + 3] == foreground for i in range(0, len(pixels), 3))
    if lit < 300:
        raise RuntimeError("console did not render enough foreground text pixels")
    if evidence:
        shutil.copyfile(screenshot, evidence / "native-graphical-console.ppm")
    print(f"PASS QMP graphical console pixels ({width}x{height}, {lit} glyph pixels)", flush=True)


def builtin_authority_probe():
    # Terminal output, keyboard, VFS creation, and service spawn all require authority.
    return assemble_source("""
        .entry start
        start:
            mov rbx, -13
            mov edi, 65
            mov eax, 20
            int 0x80
            cmp rax, rbx
            jne fail
            mov eax, 19
            int 0x80
            cmp rax, rbx
            jne fail
            mov eax, 18
            int 0x80
            cmp rax, rbx
            jne fail
            mov edi, 1
            mov eax, 4
            int 0x80
            cmp rax, rbx
            jne fail
            jmp exit
        fail:
            mov edi, 2
        exit:
            mov eax, 1
            int 0x80
            ud2
    """)


def check_console(configuration, scratch, clang, timeout, evidence, *, no_vga=False):
    scratch.mkdir()
    build(scratch / "boot", clang, console=True)
    args = command(configuration, scratch / "boot" / "invariant-os.img", scratch,
                   data_fixture=volume_image({
                       "app.ivx": compile_source(
                           "task status { 7 9 lt if { 10 9 lt if { 9223372036854775807 1 add } "
                           "else { 73 } } else { 1 } to_status exit }"),
                       "assembled.ivx": assemble_source(
                           (ROOT / "language" / "examples" / "status.asm").read_text(encoding="utf-8")),
                       "hello.txt": b"Hello from an Invariant volume.\n",
                       "readme.txt": b"The kernel opened this persistent file.\n",
                       "terminal.ivx": builtin_authority_probe(),
                   }), data_readonly=True, no_vga=no_vga)
    transcript = bytearray()
    with socket.socket() as listener, (scratch / "qemu-error.log").open("wb") as errors:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(timeout)
        args.extend(["-qmp", f"tcp:127.0.0.1:{listener.getsockname()[1]},server=off"])
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=errors) as process:
            chunks = Queue()
            reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
            reader.start()

            read_until, enter = serial_commands(process, chunks, transcript, timeout)

            try:
                read_until(PROMPT, 0)
                connection, _ = listener.accept()
                with connection, connection.makefile("rwb") as monitor:
                    connection.settimeout(timeout)
                    if "QMP" not in json.loads(monitor.readline()):
                        raise RuntimeError("missing QMP startup greeting")
                    qmp_call(monitor, "qmp_capabilities")
                    if not no_vga:
                        check_console_pointer(monitor, scratch, evidence)
                    enter(b"help\r", expected=(b"help", b"version", b"ls", b"cat", b"run", b"exit"))
                    enter(b"verx\x08sion\n", expected=(b"Invariant OS 0.2.0",))
                    start = len(transcript)
                    for key in ("l", "s", "ret"):
                        qmp_call(monitor, "send-key",
                                 {"keys": [{"type": "qcode", "data": key}], "hold-time": 20})
                        sleep(0.07)
                    output = read_until(PROMPT, start)
                    if b"hello.txt" not in output or b"readme.txt" not in output:
                        raise RuntimeError("graphical keyboard did not reach the console's ls command")
                    enter(b"cat readme.txt\r", expected=(b"The kernel opened this persistent file.",))
                    enter(b"cat missing.txt\r", expected=(b"Cannot open",))
                    enter(b"run app.ivx\r", expected=(b"Exit status 0x0049",))
                    enter(b"run readme.txt\r", expected=(b"Cannot run file",))
                    enter(b"x" * 1057 + b"\r", expected=(b"Input too long",))
                    enter(b"bogus\r", expected=(b"Unknown command",))
                    if not no_vga:
                        capture_console(monitor, scratch, evidence)
                    enter(b"run assembled.ivx\r", expected=(b"Exit status 0x0049",))
                    enter(b"edit hello.txt\r", marker=b"edit> ", expected=(b"Text editor (read-only)",))
                    start = len(transcript)
                    for key in ("p", "ret"):
                        qmp_call(monitor, "send-key",
                                 {"keys": [{"type": "qcode", "data": key}], "hold-time": 20})
                        sleep(0.07)
                    output = read_until(b"edit> ", start)
                    if b"1  Hello from an Invariant volume." not in output:
                        raise RuntimeError("PS/2 input did not reach the foreground editor")
                    enter(b"q\r", expected=(b"Canceled",))
                    enter(b"edit terminal.ivx\r", expected=(b"Not an ASCII text file",))
                    enter(b"run terminal.ivx\r", expected=(b"Exit status 0x0001",))
                    enter(b"fsinfo\r", expected=(b"V1 volume (read-only)",))
                    enter(b"write hello.txt no\r", expected=(b"Write denied",))
                enter(b"exit\r", marker=b"INV kernel: idle (CLI/HLT)",
                      expected=(b"INV console: closed",))
            except RuntimeError as error:
                raise RuntimeError(f"{error}\n{transcript.decode('ascii', errors='replace')}") from error
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                reader.join(timeout=5)
    name = "native-headless-console" if no_vga else "native-serial-console"
    if evidence:
        (evidence / f"{name}.txt").write_bytes(transcript)
    print(f"PASS {name} (interactive commands and VFS reads)", flush=True)



def check_denied_volume_launch(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    build(scratch / "boot", clang, console=True, deny_volume_exec=True)
    executable = compile_source("task status { 73 to_status exit }")
    fixture = volume_image({"service.ivx": executable, "application.ivx": executable,
                            "hello.txt": b"Readable with volume execution disabled.\n"})
    args = command(configuration, scratch / "boot" / "invariant-os.img", scratch,
                   data_fixture=fixture, data_readonly=True, no_vga=True)
    transcript = bytearray()
    denied = b"INV launch: volume executable denied by build policy"
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as process:
        chunks = Queue()
        reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
        reader.start()
        read_until, enter = serial_commands(process, chunks, transcript, timeout)
        try:
            boot = read_until(PROMPT, 0)
            if denied not in boot or b"INV sched: volume executable exit" in boot:
                raise RuntimeError("the startup volume executable did not fail closed")
            enter(b"run application.ivx\r", expected=(denied, b"Cannot run file"))
            enter(b"cat hello.txt\r", expected=(b"Readable with volume execution disabled.",))
            enter(b"edit hello.txt\r", marker=b"edit> ", expected=(b"Text editor (read-only)",))
            enter(b"p\r", marker=b"edit> ", expected=(b"1  Readable with volume execution disabled.",))
            enter(b"q\r", expected=(b"Canceled",))
            enter(b"exit\r", marker=b"INV kernel: idle (CLI/HLT)", expected=(b"INV console: closed",))
            if transcript.count(denied) != 2 or b"Exit status 0x0049" in transcript:
                raise RuntimeError("denied launches ran or left the expected policy path")
        except RuntimeError as error:
            raise RuntimeError(f"{error}\n{transcript.decode('ascii', errors='replace')}") from error
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            reader.join(timeout=5)
    if evidence:
        (evidence / "native-volume-launch-denied.txt").write_bytes(transcript)
    print("PASS kernel volume launch denial at startup and console with built-in editor intact", flush=True)


def check_export(configuration, scratch, image, timeout, evidence):
    scratch.mkdir()
    source = scratch / "source.raw"
    original = create_volume({"hello.txt": b"original", "readme.txt": b"protected"})
    source.write_bytes(original)
    destination = scratch / "export.raw"
    interrupted = scratch / "interrupted.raw"
    qemu, firmware_code, firmware_vars = configuration
    launcher = [sys.executable, str(ROOT / "tools" / "run_qemu.py"), "--image", str(image),
                "--qemu", str(qemu), "--firmware-code", str(firmware_code),
                "--firmware-vars", str(firmware_vars)]

    def session(volume, commands, *, export=None, generation=5, interrupt=False):
        args = launcher + ["--volume", str(volume)]
        if export is not None:
            args.extend(["--export-volume", str(export)])
        transcript = bytearray()
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, start_new_session=True) as process:
            chunks = Queue()
            reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
            reader.start()
            read_until, enter = serial_commands(process, chunks, transcript, timeout)
            try:
                read_until(PROMPT, 0)
                for line, expected, *markers in commands:
                    enter(line + b"\r", marker=markers[0] if markers else PROMPT,
                          expected=(expected,))
                if interrupt:
                    os.killpg(process.pid, signal.SIGINT)
                    process.wait(timeout=timeout)
                elif export is not None:
                    enter(b"exit\r", marker=f"Exported generation {generation}".encode(),
                          expected=(b"INV console: closed", b"INV kernel: idle"))
                    if process.wait(timeout=timeout) != 0:
                        raise RuntimeError("launcher reported a failed export")
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(f"{error}\n{transcript.decode('ascii', errors='replace')}") from error
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                reader.join(timeout=5)
        return bytes(transcript)

    export_log = session(source, [
        (b"fsinfo", b"Generation volume (writable)"),
        (b"write readme.txt denied", b"Write denied"),
        (b"write missing.txt denied", b"File not found"),
        (b"write hello.txt changed", b"Saved"),
        (b"create  with spaces  ", b"Saved"),
        (b"create duplicate", b"state.txt already exists"),
        (b"write state.txt persistent state", b"Saved"),
        (b"edit state.txt", b"Text editor", b"edit> "),
        (b"p", b"1  persistent state", b"edit> "),
        (b"u", b"Nothing to undo", b"edit> "),
        (b"d 1", b"edit> ", b"edit> "),
        (b"w", b"Cannot save an empty file", b"edit> "),
        (b"u", b"Undone", b"edit> "),
        (b"p", b"1  persistent state", b"edit> "),
        (b"u", b"Nothing to undo", b"edit> "),
        (b"r 1 discarded revision", b"edit> ", b"edit> "),
        (b"r 2 missing", b"No such line", b"edit> "),
        (b"u", b"Undone", b"edit> "),
        (b"p", b"1  persistent state", b"edit> "),
        (b"a discarded line", b"edit> ", b"edit> "),
        (b"u", b"Undone", b"edit> "),
        (b"r 1 revised state", b"edit> ", b"edit> "),
        (b"a new line", b"edit> ", b"edit> "),
        (b"p", b"1  revised state\r\n2  new line", b"edit> "),
        (b"w", b"Saved"),
    ], export=destination)
    if source.read_bytes() != original or export_generation(destination.read_bytes()) != 5:
        raise RuntimeError("export did not preserve its source and all four committed writes")
    reboot_log = session(destination, [
        (b"fsinfo", b"Generation volume (read-only)"),
        (b"cat hello.txt", b"changed"),
        (b"cat state.txt", b"revised state\nnew line"),
        (b"edit state.txt", b"Text editor (read-only)", b"edit> "),
        (b"a denied", b"Read-only file", b"edit> "),
        (b"u", b"Read-only file", b"edit> "),
        (b"q", b"Canceled"),
        (b"cat readme.txt", b"protected"),
        (b"write state.txt denied", b"Write denied"),
    ])
    session(source, [(b"create interrupted", b"Saved")], export=interrupted, interrupt=True)
    if interrupted.exists() or source.read_bytes() != original:
        raise RuntimeError("interrupted QEMU session published or changed a volume")
    collision = subprocess.run(launcher + ["--volume", str(source), "--export-volume", str(destination)],
                               capture_output=True, timeout=timeout)
    if collision.returncode == 0 or b"destination already exists" not in collision.stderr:
        raise RuntimeError("launcher accepted an existing export destination")
    if evidence:
        (evidence / "console-volume-export.txt").write_bytes(export_log + reboot_log)
        shutil.copyfile(destination, evidence / "console-volume-export.raw")
    print("PASS console editing and undo, volume export, cold reboot, read-only mode, interruption and collision", flush=True)

    copy_source = scratch / "copy-source.raw"
    copy_destination = scratch / "copy-export.raw"
    witness = b"Native cold copy witness\n"
    blob = (witness + bytes(range(256)) * 2)[:512]
    copy_files = {"archive.bin": blob, "other.bin": b"collision must preserve the original copy"}
    copy_volume = create_volume(copy_files)
    copy_source.write_bytes(copy_volume)
    readonly_log = session(copy_source, [(b"cp archive.bin state.txt", b"Copy denied")])
    copy_log = session(copy_source, [
        (b"cp archive.bin", b"Usage: cp <source> <destination>"),
        (b"cp missing.bin state.txt", b"Cannot open file"),
        (b"cp archive.bin hello.txt", b"Copy destination must be state.txt"),
        (b"cp   archive.bin   state.txt  ", b"Copied"),
        (b"cp other.bin state.txt", b"state.txt already exists"),
    ], export=copy_destination, generation=2)
    expected = replace_volume(copy_volume, {**copy_files, "state.txt": blob})
    if copy_source.read_bytes() != copy_volume or copy_destination.read_bytes() != expected:
        raise RuntimeError("cp changed its source, lost binary bytes, or committed an overwrite")
    cold_copy_log = session(copy_destination, [
        (b"cat state.txt", witness.strip()),
        (b"cat other.bin", b"collision must preserve the original copy"),
    ])
    if evidence:
        (evidence / "console-binary-copy.txt").write_bytes(readonly_log + copy_log + cold_copy_log)
        shutil.copyfile(copy_destination, evidence / "console-binary-copy.raw")
    print("PASS console cp exact binary copy, denial, collision and cold reboot", flush=True)

    mutation_source = scratch / "mutation-source.raw"
    mutation_destination = scratch / "mutation-export.raw"
    mutation_volume = create_volume({
        "hello.txt": b"protected boot data",
        "state-backup.txt": b"existing destination",
        "state.txt": b"keep these exact bytes\n",
    })
    mutation_source.write_bytes(mutation_volume)
    readonly_mutation_log = session(mutation_source, [
        (b"rm state.txt", b"Write denied"),
    ])
    mutation_log = session(mutation_source, [
        (b"rm", b"Usage: rm <path>"),
        (b"mv state.txt", b"Usage: mv <source> <destination>"),
        (b"rm hello.txt", b"Write denied"),
        (b"mv hello.txt state.txt", b"Write denied"),
        (b"mv state.txt ../state.txt", b"Write denied"),
        (b"mv state.txt state-backup.txt", b"Destination already exists"),
        (b"cat state-backup.txt", b"existing destination"),
        (b"rm state-backup.txt", b"Removed"),
        (b"mv state.txt state-backup.txt", b"Renamed"),
        (b"rm state.txt", b"File not found"),
        (b"create staged", b"Saved"),
        (b"rm state.txt", b"Removed"),
    ], export=mutation_destination, generation=5)
    if mutation_source.read_bytes() != mutation_volume:
        raise RuntimeError("namespace mutations changed the original image")
    cold_mutation_log = session(mutation_destination, [
        (b"cat state.txt", b"Cannot open file"),
        (b"cat state-backup.txt", b"keep these exact bytes"),
        (b"cat hello.txt", b"protected boot data"),
    ])
    if evidence:
        (evidence / "console-namespace-mutations.txt").write_bytes(
            readonly_mutation_log + mutation_log + cold_mutation_log)
        shutil.copyfile(mutation_destination, evidence / "console-namespace-mutations.raw")
    print("PASS console rename and remove, protected names, collisions and cold reboot", flush=True)

    typed_source = scratch / "typed-mkdir-source.raw"
    typed_destination = scratch / "typed-mkdir-export.raw"
    typed_volume = directory_volume.create_volume(directory_volume.Snapshot((
        directory_volume.Entry(2, 1, directory_volume.EntryType.FILE,
                               "state.txt", b"unchanged typed file"),
        directory_volume.Entry(3, 1, directory_volume.EntryType.DIRECTORY, "existing"),
    ), 4))
    typed_source.write_bytes(typed_volume)
    mkdir_log = session(typed_source, [
        (b"fsinfo", b"Typed volume (directory creation and scoped file writes enabled)"),
        (b"mkdir /", b"Invalid directory path"),
        (b"mkdir /state.txt", b"Destination already exists"),
        (b"mkdir /existing", b"Destination already exists"),
        (b"mkdir /notes", b"Directory created"),
        (b"mkdir /notes", b"Destination already exists"),
        (b"mkdir /notes//nested", b"Invalid directory path"),
        (b"ls /", b"notes/"),
        (b"write state.txt denied", b"Write denied"),
    ], export=typed_destination, generation=2)
    exported = typed_destination.read_bytes()
    committed, snapshot = directory_volume.recover_volume(exported)
    directory = snapshot.lookup("/notes")
    if (typed_source.read_bytes() != typed_volume or exported[:12 * SECTOR] != typed_volume[:12 * SECTOR]
            or committed.generation != 2 or snapshot.next_object_id != 5
            or directory.kind != directory_volume.EntryType.DIRECTORY
            or directory.object_id != 4 or directory.parent_id != 1):
        raise RuntimeError("mkdir did not preserve its source and prior committed generation")
    cold_mkdir_log = session(typed_destination, [
        (b"fsinfo", b"Typed volume (read-only)"),
        (b"ls /", b"notes/"),
        (b"cat /state.txt", b"unchanged typed file"),
        (b"mkdir /denied", b"Write denied"),
    ])
    if evidence:
        (evidence / "console-typed-mkdir.txt").write_bytes(mkdir_log + cold_mkdir_log)
        shutil.copyfile(typed_destination, evidence / "console-typed-mkdir.raw")
    print("PASS typed mkdir, collisions, preserved prior snapshot, export and cold boot", flush=True)

    nested_destination = scratch / "typed-nested-export.raw"
    nested_log = session(typed_destination, [
        (b"mkdir /notes/projects", b"Directory created"),
        (b"mkdir /notes/projects", b"Destination already exists"),
        (b"mkdir /missing/child", b"File not found"),
        (b"mkdir /state.txt/child", b"Parent path is not a directory"),
        (b"ls /notes", b"projects/"),
    ], export=nested_destination, generation=3)
    nested_export = nested_destination.read_bytes()
    _, nested_snapshot = directory_volume.recover_volume(nested_export)
    notes = nested_snapshot.lookup("/notes")
    projects = nested_snapshot.lookup("/notes/projects")
    if (nested_export[12 * SECTOR:] != exported[12 * SECTOR:]
            or typed_destination.read_bytes() != exported
            or projects.parent_id != notes.object_id
            or projects.kind != directory_volume.EntryType.DIRECTORY):
        raise RuntimeError("nested mkdir did not preserve the prior snapshot or parent link")
    cold_nested_log = session(nested_destination, [
        (b"ls /notes", b"projects/"),
        (b"cat /state.txt", b"unchanged typed file"),
        (b"mkdir /notes/denied", b"Write denied"),
    ])
    aborted_nested = scratch / "typed-nested-interrupted.raw"
    session(typed_destination, [(b"mkdir /notes/aborted", b"Directory created")],
            export=aborted_nested, interrupt=True)
    if aborted_nested.exists() or typed_destination.read_bytes() != exported:
        raise RuntimeError("interrupted typed session changed or exported the source image")
    if evidence:
        (evidence / "console-typed-nested-mkdir.txt").write_bytes(nested_log + cold_nested_log)
        shutil.copyfile(nested_destination, evidence / "console-typed-nested-mkdir.raw")
    print("PASS nested typed mkdir parent scoping, persistence and read-only cold boot", flush=True)


    notes_destination = scratch / "typed-notes-export.raw"
    name = b"report-" + b"x" * 20 + b".txt"
    notes_path = b"/notes/" + name
    notes_log = session(typed_destination, [
        (b"touch /protected.txt", b"Write denied"),
        (b"touch /Notes/wrong-case", b"Write denied"),
        (b"touch /notes/nested/denied", b"Write denied"),
        (b"touch " + notes_path, b"File created"),
        (b"touch " + notes_path, b"Destination already exists"),
        (b"write /state.txt denied", b"Write denied"),
        (b"write " + notes_path + b" first", b"Saved"),
        (b"edit " + notes_path, b"Text editor", b"edit> "),
        (b"p", b"1  first", b"edit> "),
        (b"d 1", b"edit> ", b"edit> "),
        (b"w", b"Saved"),
        (b"edit " + notes_path, b"Text editor", b"edit> "),
        (b"p", b"Empty buffer", b"edit> "),
        (b"a final text", b"edit> ", b"edit> "),
        (b"w", b"Saved"),
    ], export=notes_destination, generation=6)
    notes_export = notes_destination.read_bytes()
    current_slot, notes_snapshot = directory_volume.recover_volume(notes_export)
    previous_offset = next(offset for offset in SLOT_STARTS if offset != current_slot.offset)
    empty_snapshot = directory_volume.decode_payload(notes_export[previous_offset:previous_offset + SLOT_SIZE])
    empty = empty_snapshot.lookup(notes_path.decode())
    saved = notes_snapshot.lookup(notes_path.decode())
    notes = notes_snapshot.lookup("/notes")
    if (typed_destination.read_bytes() != exported or saved.data != b"final text\n"
            or empty.data or saved.object_id != empty.object_id
            or saved.parent_id != notes.object_id
            or notes_snapshot.next_object_id != empty_snapshot.next_object_id
            or len(notes_snapshot.entries) != len(empty_snapshot.entries)):
        raise RuntimeError("notes write did not preserve its object ID, parent, or prior empty snapshot")
    cold_notes_log = session(notes_destination, [
        (b"cat " + notes_path, b"final text"),
        (b"write " + notes_path + b" denied", b"Write denied"),
        (b"touch /notes/denied", b"Write denied"),
        (b"edit " + notes_path, b"Text editor (read-only)", b"edit> "),
        (b"a denied", b"Read-only file", b"edit> "),
        (b"q", b"Canceled"),
    ])
    if evidence:
        (evidence / "console-typed-notes.txt").write_bytes(notes_log + cold_notes_log)
        shutil.copyfile(notes_destination, evidence / "console-typed-notes.raw")
    exhausted_source = scratch / "typed-notes-exhausted.raw"
    exhausted_destination = scratch / "typed-notes-exhausted-export.raw"
    exhausted = bytearray(notes_export)
    footer_offset = current_slot.offset + SLOT_SIZE
    exhausted[footer_offset:footer_offset + SECTOR] = slot_footer(
        MAX_GENERATION, notes_export[current_slot.offset:footer_offset])
    exhausted_source.write_bytes(exhausted)
    failure_log = session(exhausted_source, [
        (b"edit " + notes_path, b"Text editor", b"edit> "),
        (b"r 1 unsaved buffer", b"edit> ", b"edit> "),
        (b"w", b"Save failed. Buffer kept.", b"edit> "),
        (b"p", b"1  unsaved buffer", b"edit> "),
        (b"q", b"Canceled"),
    ], export=exhausted_destination, generation=MAX_GENERATION)
    if exhausted_destination.read_bytes() != exhausted:
        raise RuntimeError("a failed editor save altered the last committed generation")
    if evidence:
        (evidence / "console-typed-notes-failed-save.txt").write_bytes(failure_log)
    print("PASS scoped typed file creation, writes, empty and failed saves, export and cold boot",
          flush=True)

    renamed_destination = scratch / "typed-rename-export.raw"
    renamed_path = b"/notes/revised.txt"
    rename_log = session(notes_destination, [
        (b"mkdir /notes/projects", b"Directory created"),
        (b"rm /notes/projects", b"Expected a regular file"),
        (b"rm /state.txt", b"Write denied"),
        (b"mv " + notes_path + b" /notes/projects", b"Destination already exists"),
        (b"mv " + notes_path + b" /elsewhere.txt", b"Write denied"),
        (b"mv " + notes_path + b" " + renamed_path, b"Renamed"),
        (b"cat " + renamed_path, b"final text"),
        (b"cat " + notes_path, b"Cannot open file"),
    ], export=renamed_destination, generation=8)
    renamed_image = renamed_destination.read_bytes()
    renamed_slot, renamed_snapshot = directory_volume.recover_volume(renamed_image)
    renamed = renamed_snapshot.lookup(renamed_path.decode())
    if (notes_destination.read_bytes() != notes_export or renamed.object_id != saved.object_id
            or renamed.data != saved.data or renamed.parent_id != saved.parent_id):
        raise RuntimeError("typed rename altered the source, object identity, parent, or contents")
    removal_destination = scratch / "typed-removal-export.raw"
    removal_log = session(renamed_destination, [
        (b"rm " + renamed_path, b"Removed"),
        (b"rm " + renamed_path, b"File not found"),
        (b"ls /notes", b"projects/"),
    ], export=removal_destination, generation=9)
    removed_image = removal_destination.read_bytes()
    _, removed_snapshot = directory_volume.recover_volume(removed_image)
    if (renamed_destination.read_bytes() != renamed_image
            or removed_image[renamed_slot.offset:] != renamed_image[renamed_slot.offset:]
            or any(entry.object_id == renamed.object_id for entry in removed_snapshot.entries)
            or removed_snapshot.next_object_id != renamed_snapshot.next_object_id):
        raise RuntimeError("typed removal did not preserve its source, prior slot or ID high-water mark")
    cold_removal_log = session(removal_destination, [
        (b"cat " + renamed_path, b"Cannot open file"),
        (b"cat /state.txt", b"unchanged typed file"),
        (b"ls /notes", b"projects/"),
    ])
    if evidence:
        (evidence / "console-typed-rename-remove.txt").write_bytes(
            rename_log + removal_log + cold_removal_log)
        shutil.copyfile(removal_destination, evidence / "console-typed-rename-remove.raw")
    print("PASS typed file rename and removal, stable identity, and cold reboot", flush=True)

    typed_copy_source = scratch / "typed-copy-source.raw"
    typed_copy_destination = scratch / "typed-copy-export.raw"
    typed_copy_volume = directory_volume.create_volume(directory_volume.Snapshot((
        directory_volume.Entry(2, 1, directory_volume.EntryType.DIRECTORY, "notes"),
        directory_volume.Entry(3, 1, directory_volume.EntryType.FILE, "blob.bin", blob),
        directory_volume.Entry(4, 1, directory_volume.EntryType.FILE, "empty.txt"),
    ), 5))
    typed_copy_source.write_bytes(typed_copy_volume)
    typed_copy_log = session(typed_copy_source, [
        (b"cp /blob.bin /elsewhere", b"Write denied"),
        (b"cp /absent /notes/missing", b"Cannot open file"),
        (b"cp /blob.bin /notes/exact", b"Copied"),
        (b"cp /empty.txt /notes/zero", b"Copied"),
        (b"cp /empty.txt /notes/exact", b"Destination already exists"),
    ], export=typed_copy_destination, generation=3)
    copied_image = typed_copy_destination.read_bytes()
    _, copied_tree = directory_volume.recover_volume(copied_image)
    if (typed_copy_source.read_bytes() != typed_copy_volume
            or copied_tree.lookup("/notes/exact").data != blob
            or copied_tree.lookup("/blob.bin").data != blob
            or copied_tree.lookup("/notes/zero").data != b""
            or copied_tree.lookup("/notes/exact").object_id != 5
            or copied_tree.lookup("/notes/zero").object_id != 6
            or copied_tree.next_object_id != 7):
        raise RuntimeError("typed copy lost bytes, used the wrong identity, or changed the input")
    cold_typed_copy = session(typed_copy_destination, [
        (b"cat /notes/exact", witness.strip()),
        (b"ls /notes", b"zero"),
        (b"cp /empty.txt /notes/denied", b"Write denied"),
    ])
    if evidence:
        (evidence / "console-typed-copy.txt").write_bytes(typed_copy_log + cold_typed_copy)
        shutil.copyfile(typed_copy_destination, evidence / "console-typed-copy.raw")
    print("PASS exact and empty typed copy, scope, no overwrite and cold reboot", flush=True)

    grant_source = scratch / "typed-grant-source.raw"
    grant_destination = scratch / "typed-grant-export.raw"
    grant_reopened = scratch / "typed-grant-reopened.raw"
    grant_volume = directory_volume.create_volume(directory_volume.Snapshot((
        directory_volume.Entry(2, 1, directory_volume.EntryType.DIRECTORY, "notes"),
        directory_volume.Entry(3, 1, directory_volume.EntryType.DIRECTORY, "project"),
        directory_volume.Entry(4, 3, directory_volume.EntryType.DIRECTORY, "drafts"),
        directory_volume.Entry(5, 2, directory_volume.EntryType.FILE, "seed", b"source bytes"),
    ), 6))
    grant_source.write_bytes(grant_volume)
    grant_log = session(grant_source, [
        (b"fsinfo", b"Write scope: /notes"),
        (b"touch /project/drafts/draft.txt", b"Write denied"),
        (b"grant /project/drafts", b"Write scope: /project/drafts"),
        (b"write /notes/seed denied", b"Write denied"),
        (b"touch /project/drafts/draft.txt", b"File created"),
        (b"grant /notes/seed", b"Expected a directory"),
        (b"fsinfo", b"Write scope: /project/drafts"),
        (b"write /project/drafts/draft.txt first", b"Saved"),
        (b"edit /project/drafts/draft.txt", b"Text editor", b"edit> "),
        (b"a second", b"edit> ", b"edit> "),
        (b"w", b"Saved"),
        (b"cp /notes/seed /project/drafts/copied.txt", b"Copied"),
        (b"mv /project/drafts/draft.txt /notes/escape", b"Write denied"),
        (b"mv /project/drafts/draft.txt /project/drafts/final.txt", b"Renamed"),
        (b"rm /project/drafts/copied.txt", b"Removed"),
        (b"grant /notes", b"Write scope: /notes"),
        (b"write /project/drafts/final.txt denied", b"Write denied"),
        (b"write /notes/seed revised", b"Saved"),
    ], export=grant_destination, generation=8)
    granted_bytes = grant_destination.read_bytes()
    _, granted_tree = directory_volume.recover_volume(granted_bytes)
    final = granted_tree.lookup("/project/drafts/final.txt")
    if (grant_source.read_bytes() != grant_volume
            or final.data != b"first\nsecond\n" or final.object_id != 6
            or final.parent_id != 4
            or granted_tree.lookup("/notes/seed").data != b"revised"):
        raise RuntimeError("directory grant lost data, changed identity, or modified its input")
    cold_grant = session(grant_destination, [
        (b"cat /project/drafts/final.txt", b"first\nsecond"),
        (b"grant /project/drafts", b"Write denied"),
        (b"touch /project/drafts/denied", b"Write denied"),
    ])
    reopened_grant = session(grant_destination, [
        (b"fsinfo", b"Write scope: /notes"),
        (b"write /project/drafts/final.txt denied", b"Write denied"),
    ], export=grant_reopened, generation=8)
    if grant_reopened.read_bytes() != granted_bytes:
        raise RuntimeError("a prior session changed the new session's write grant")
    if evidence:
        (evidence / "console-typed-directory-grant.txt").write_bytes(
            grant_log + cold_grant + reopened_grant)
        shutil.copyfile(grant_destination, evidence / "console-typed-directory-grant.raw")
    print("PASS scoped directory selection, mutation isolation, export and reboot reset", flush=True)
