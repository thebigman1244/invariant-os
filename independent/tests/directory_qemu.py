"""Check typed volume selection and compatibility through the native console."""

import subprocess
from queue import Queue
from threading import Thread

from console_qemu import PROMPT, copy_output, serial_commands
from directory_volume import Entry, EntryType, Snapshot, create_volume, replacement_writes
from run_qemu import EXPORT_EXIT_STATUS, command
from generations import SLOT_SIZE, slot_footer


def check_directory_volumes(configuration, scratch, image, timeout, evidence):
    scratch.mkdir()
    base = (
        Entry(2, 1, EntryType.DIRECTORY, "folder"),
        Entry(3, 2, EntryType.FILE, "state.txt", b"nested shadow"),
        Entry(4, 2, EntryType.FILE, "nested.txt", b"outside root"),
        Entry(5, 1, EntryType.FILE, "empty.txt"),
    )
    previous = create_volume(Snapshot(base + (
        Entry(6, 1, EntryType.FILE, "state.txt", b"original root"),
    ), 7))
    next_snapshot = Snapshot(base + (
        Entry(6, 1, EntryType.FILE, "state.txt", b"updated root"),
    ), 7)
    (payload_start, payload), (footer_start, footer) = replacement_writes(previous, next_snapshot)

    current = bytearray(previous)
    current[payload_start:payload_start + SLOT_SIZE] = payload
    current[footer_start:footer_start + len(footer)] = footer

    damaged = current.copy()
    # The newest snapshot validates all physical CRCs, but next_object_id=1
    # is structurally invalid. The guest should fall back to generation 1.
    damaged[payload_start + 20:payload_start + 24] = b"\x01\0\0\0"
    damaged[footer_start:footer_start + len(footer)] = slot_footer(
        2, damaged[payload_start:footer_start])

    ambiguous = current.copy()
    ambiguous[footer_start:footer_start + len(footer)] = slot_footer(1, payload)

    def run(name, volume, expected_text):
        fixture = scratch / name
        fixture.mkdir()
        log = bytearray()
        args = command(configuration, image, fixture, data_fixture=volume, export_volume=True)
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as process:
            chunks = Queue()
            reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
            reader.start()
            read_until, enter = serial_commands(process, chunks, log, timeout)
            try:
                read_until(PROMPT, 0)
                if expected_text is None:
                    enter(b"fsinfo\r", expected=(b"No mounted volume",))
                else:
                    enter(b"fsinfo\r", expected=(b"Generation volume (read-only)",))
                    start = len(log)
                    enter(b"ls\r", expected=(b"state.txt", b"empty.txt"))
                    if b"folder" in log[start:] or b"nested.txt" in log[start:]:
                        raise RuntimeError("legacy listing exposed non-root or non-file entries")
                    enter(b"cat state.txt\r", expected=(expected_text,))
                    enter(b"cat nested.txt\r", expected=(b"Cannot open file",))
                    enter(b"cat folder\r", expected=(b"Cannot open file",))
                    enter(b"write state.txt changed\r", expected=(b"Write denied",))
                    enter(b"edit empty.txt\r", marker=b"edit> ",
                          expected=(b"Text editor (read-only)",))
                    enter(b"p\r", marker=b"edit> ", expected=(b"Empty buffer",))
                    enter(b"q\r", expected=(b"Canceled",))
                enter(b"exit\r", marker=b"INV kernel: idle (CLI/HLT)")
                if process.wait(timeout=timeout) != EXPORT_EXIT_STATUS:
                    raise RuntimeError("console did not shut down as expected")
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(f"{error}\n{log.decode('ascii', errors='replace')}") from error
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                reader.join(timeout=5)
        if (fixture / "data.raw").read_bytes() != volume:
            raise RuntimeError("guest changed a typed volume during a read-only session")
        if evidence:
            (evidence / f"directory-volume-{name}.txt").write_bytes(log)

    run("latest", current, b"updated root")
    run("fallback", damaged, b"original root")
    run("ambiguous", ambiguous, None)
    print("PASS typed volume selection, root-file compatibility and write isolation", flush=True)
