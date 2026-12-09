"""Exercise the typed volume export through the production QEMU launcher."""

import os
from queue import Queue
import signal
import subprocess
import sys
from threading import Thread

from console_qemu import PROMPT, copy_output, serial_commands
from directory_volume import Entry, EntryType, Snapshot, create_volume, replacement_writes
from run_qemu import ROOT, export_generation


def check_typed_export(configuration, scratch, image, timeout, evidence):
    scratch.mkdir()
    source = scratch / "typed-source.raw"
    destination = scratch / "typed-export.raw"
    directory = Entry(2, 1, EntryType.DIRECTORY, "notes")
    nested = Entry(3, 2, EntryType.FILE, "state.txt", b"nested state")
    earlier = Entry(4, 1, EntryType.FILE, "state.txt", b"previous typed generation")
    current = Entry(4, 1, EntryType.FILE, "state.txt", b"latest typed generation")
    initial = create_volume(Snapshot((directory, nested, earlier), 5))
    updated = bytearray(initial)
    for offset, data in replacement_writes(initial, Snapshot((directory, nested, current), 5)):
        updated[offset:offset + len(data)] = data
    source.write_bytes(updated)

    qemu, firmware_code, firmware_vars = configuration
    launcher = [sys.executable, str(ROOT / "tools" / "run_qemu.py"), "--image", str(image),
                "--qemu", str(qemu), "--firmware-code", str(firmware_code),
                "--firmware-vars", str(firmware_vars)]

    def session(volume, *, export=None):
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
                status = (b"Typed volume (directory creation and /notes file writes enabled)" if export is not None
                          else b"Typed volume (read-only)")
                enter(b"fsinfo\r", expected=(status,))
                enter(b"cat state.txt\r", expected=(current.data,))
                if export is not None:
                    enter(b"exit\r", marker=b"Exported generation 2",
                          expected=(b"INV console: closed", b"INV kernel: idle"))
                    if process.wait(timeout=timeout):
                        raise RuntimeError("launcher reported a failed typed export")
                else:
                    enter(b"exit\r", marker=b"INV kernel: idle (CLI/HLT)",
                          expected=(b"INV console: closed",))
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(f"{error}\n{transcript.decode('ascii', errors='replace')}") from error
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                reader.join(timeout=5)
        return bytes(transcript)

    export_log = session(source, export=destination)
    if (source.read_bytes() != updated or destination.read_bytes() != updated
            or export_generation(destination.read_bytes()) != 2):
        raise RuntimeError("typed export did not preserve both validated slot generations byte-for-byte")
    reboot_log = session(destination)
    collision = subprocess.run(launcher + ["--volume", str(source), "--export-volume", str(destination)],
                               capture_output=True, timeout=timeout)
    if (collision.returncode == 0 or b"destination already exists" not in collision.stderr
            or destination.read_bytes() != updated):
        raise RuntimeError("typed export allowed replacement of an existing destination")
    if evidence:
        (evidence / "typed-volume-export.txt").write_bytes(export_log + reboot_log)
    print("PASS typed volume byte-identical clean export, collision and read-only cold reboot", flush=True)
