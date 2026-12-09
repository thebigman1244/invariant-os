"""Exercise the native console through bytes sent over the emulated UART."""

import json
import re
import shutil
import socket
from queue import Empty, Queue
import subprocess
from threading import Thread
from time import monotonic, sleep

from build import build
from language.compiler import compile_source
from mkvolume import volume_image
from run_qemu import command

PROMPT = b"invariant> "


def copy_output(stream, chunks):
    for block in iter(stream.read1, b""):
        chunks.put(block)
    chunks.put(None)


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


def capture_console(monitor, scratch, evidence):
    screenshot = scratch / "console.ppm"
    qmp_call(monitor, "screendump", {"filename": str(screenshot.resolve())})
    raster = screenshot.read_bytes()
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\n", raster)
    if not header:
        raise RuntimeError("displayed console did not return a binary RGB frame")
    width, height = (int(value) for value in header.groups())
    pixels = raster[header.end():]
    if len(pixels) != width * height * 3 or pixels[:3] != b"\x15\x1d\x24":
        raise RuntimeError("console background was not displayed")
    foreground = b"\xe4\xed\xf1"
    # The first two cells hold the 'in' in the opening prompt.
    prompt_i = (4, 0, 12, 4, 4, 4, 14)
    # Row 10 begins immediately after cat prints a file with a bare LF.
    for line, column, expected in ((0, 0, prompt_i), (0, 1, (0, 0, 22, 25, 17, 17, 17)),
                                   (10, 0, prompt_i)):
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


def check_console(configuration, scratch, clang, timeout, evidence, *, no_vga=False):
    scratch.mkdir()
    build(scratch / "boot", clang, console=True)
    args = command(configuration, scratch / "boot" / "invariant-os.img", scratch,
                   data_fixture=volume_image({
                       "app.ivx": compile_source("task status { 70 3 add to_status exit }"),
                       "hello.txt": b"Hello from an Invariant volume.\n",
                       "readme.txt": b"The kernel opened this persistent file.\n",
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

            try:
                read_until(PROMPT, 0)
                enter(b"help\r", expected=(b"help", b"version", b"ls", b"cat", b"run", b"exit"))
                enter(b"verx\x08sion\n", expected=(b"Invariant OS 0.2.0",))
                connection, _ = listener.accept()
                with connection, connection.makefile("rwb") as monitor:
                    connection.settimeout(timeout)
                    if "QMP" not in json.loads(monitor.readline()):
                        raise RuntimeError("missing QMP startup greeting")
                    qmp_call(monitor, "qmp_capabilities")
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
                    enter(b"x" * 65 + b"\r", expected=(b"Input too long",))
                    enter(b"bogus\r", expected=(b"Unknown command",))
                    if not no_vga:
                        capture_console(monitor, scratch, evidence)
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
