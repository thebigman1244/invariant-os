"""Exercise the native console through bytes sent over the emulated UART."""

from queue import Empty, Queue
import subprocess
from threading import Thread
from time import monotonic

from build import build
from mkvolume import volume_image
from run_qemu import command

PROMPT = b"invariant> "


def copy_output(stream, chunks):
    for block in iter(stream.read1, b""):
        chunks.put(block)
    chunks.put(None)


def check_console(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    build(scratch / "boot", clang, console=True)
    args = command(configuration, scratch / "boot" / "invariant-os.img", scratch,
                   data_fixture=volume_image({
                       "hello.txt": b"Hello from an Invariant volume.\n",
                       "readme.txt": b"The kernel opened this persistent file.\n",
                   }), data_readonly=True)
    transcript = bytearray()
    with (scratch / "qemu-error.log").open("wb") as errors:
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
                enter(b"help\r", expected=(b"help", b"version", b"ls", b"cat", b"exit"))
                enter(b"verx\x08sion\n", expected=(b"Invariant OS 0.2.0",))
                enter(b"ls\r", expected=(b"hello.txt", b"readme.txt"))
                enter(b"cat readme.txt\r", expected=(b"The kernel opened this persistent file.",))
                enter(b"cat missing.txt\r", expected=(b"Cannot open",))
                enter(b"x" * 65 + b"\r", expected=(b"Input too long",))
                enter(b"bogus\r", expected=(b"Unknown command",))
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
    if evidence:
        (evidence / "native-serial-console.txt").write_bytes(transcript)
    print("PASS native-serial-console (interactive UART commands and VFS reads)", flush=True)
