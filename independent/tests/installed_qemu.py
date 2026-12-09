"""Boot and recover the single-disk virtual installation in QEMU."""

import os
from queue import Queue
import shutil
import signal
import struct
import subprocess
import sys
from threading import Thread
from zlib import crc32

from console_qemu import PROMPT, copy_output, serial_commands
from directory_volume import recover_volume
from generations import SLOT_SIZE
from disk import DISK_SECTORS, GPT_TABLE_SECTORS, INSTALLED_VOLUME_FIRST_LBA, SECTOR_SIZE, read_installed_volume
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command

IDLE = b"INV kernel: idle (CLI/HLT)"


def installed_session(args, commands, timeout, *, status=0, interrupt=False):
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
                enter(line + b"\r", expected=(expected,), marker=markers[0] if markers else PROMPT)
            if interrupt:
                os.killpg(process.pid, signal.SIGINT)
                process.wait(timeout=timeout)
            else:
                enter(b"exit\r", expected=(b"INV console: closed",), marker=IDLE)
                if process.wait(timeout=timeout) != status:
                    raise RuntimeError("installed guest did not exit with the expected status")
            reader.join(timeout=5)
            while not chunks.empty():
                block = chunks.get_nowait()
                if block is not None:
                    transcript.extend(block)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"{error}\n{transcript.decode('ascii', errors='replace')}") from error
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            reader.join(timeout=5)
    return transcript


def move_volume_partition(path, copies):
    # Adjust chosen copies without making their CRCs invalid. Keep a real
    # volume at both the expected location and the forged one.
    last = DISK_SECTORS - 1
    table_bytes = GPT_TABLE_SECTORS * SECTOR_SIZE
    volume = read_installed_volume(path)
    with path.open("r+b") as stream:
        locations = ((1, 2), (last, last - GPT_TABLE_SECTORS))
        for copy in copies:
            header_lba, table_lba = locations[copy]
            stream.seek(table_lba * SECTOR_SIZE)
            table = bytearray(stream.read(table_bytes))
            layout = 128 + 32
            first, end = struct.unpack_from("<QQ", table, layout)
            struct.pack_into("<QQ", table, layout, first + 32, end + 32)
            stream.seek(table_lba * SECTOR_SIZE)
            stream.write(table)
            stream.seek(header_lba * SECTOR_SIZE)
            header = bytearray(stream.read(SECTOR_SIZE))
            struct.pack_into("<I", header, 88, crc32(table))
            struct.pack_into("<I", header, 16, 0)
            struct.pack_into("<I", header, 16, crc32(header[:92]))
            stream.seek(header_lba * SECTOR_SIZE)
            stream.write(header)
        stream.seek((first + 32) * SECTOR_SIZE)
        stream.write(volume)


def check_installed_disk(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    installer = ROOT / "tools" / "install.py"
    source = scratch / "installed.raw"
    output = scratch / "installed-saved.raw"
    interrupted = scratch / "interrupted.raw"
    subprocess.run([sys.executable, str(installer), str(source), "--clang", clang], check=True,
                   capture_output=True)
    initial = source.read_bytes()
    qemu, code, variables = configuration

    def launch(image):
        return [sys.executable, str(ROOT / "tools" / "run_qemu.py"),
                "--qemu", str(qemu), "--firmware-code", str(code), "--firmware-vars", str(variables),
                "--installed-disk", str(image)]

    exported = installed_session(launch(source) + ["--export-installed-disk", str(output)], [
        (b"fsinfo", b"Typed volume (directory creation and scoped file writes enabled)"),
        (b"run app.ivx", b"Exit status 0x0049"),
        (b"edit /notes/welcome.txt", b"Text editor", b"edit> "),
        (b"r 1 Saved on the installed disk", b"edit> ", b"edit> "),
        (b"w", b"Saved"),
        (b"cp app.ivx /notes/native.ivx", b"Copied"),
        (b"run /notes/native.ivx", b"Exit status 0x0049"),
    ], timeout)
    if source.read_bytes() != initial or output.read_bytes() == initial or b"Exported installed disk generation 3" not in exported:
        raise RuntimeError("installed disk export lost a committed change or altered the source")
    cold = installed_session(launch(output), [
        (b"fsinfo", b"Typed volume (read-only)"),
        (b"cat /notes/welcome.txt", b"Saved on the installed disk"),
        (b"run /notes/native.ivx", b"Exit status 0x0049"),
        (b"touch /notes/blocked.txt", b"Write denied"),
    ], timeout)
    installed_session(launch(source) + ["--export-installed-disk", str(interrupted)], [
        (b"touch /notes/unfinished.txt", b"File created"),
    ], timeout, interrupt=True)
    if interrupted.exists() or source.read_bytes() != initial:
        raise RuntimeError("interrupted installed guest published or modified its source")
    collision = subprocess.run(launch(source) + ["--export-installed-disk", str(output)],
                               capture_output=True, timeout=timeout)
    if collision.returncode == 0 or b"destination already exists" not in collision.stderr:
        raise RuntimeError("installed disk export accepted a destination that already exists")

    recovered_image = scratch / "recovered.raw"
    shutil.copyfile(output, recovered_image)
    with recovered_image.open("r+b") as stream:
        stream.seek(SECTOR_SIZE + 16)
        raw = stream.read(1)
        stream.seek(-1, os.SEEK_CUR)
        stream.write(bytes([raw[0] ^ 1]))
    corrupt_gpt = recovered_image.read_bytes()
    recovered = installed_session(launch(recovered_image), [
        (b"fsinfo", b"Typed volume (read-only)"),
        (b"cat /notes/welcome.txt", b"Saved on the installed disk"),
        (b"run /notes/native.ivx", b"Exit status 0x0049"),
    ], timeout)
    if b"Restored installed GPT on the disposable disk copy" not in recovered or recovered_image.read_bytes() != corrupt_gpt:
        raise RuntimeError("GPT recovery did not preserve the damaged source")

    torn_image = scratch / "incomplete-generation.raw"
    shutil.copyfile(output, torn_image)
    newest, _ = recover_volume(read_installed_volume(torn_image))
    with torn_image.open("r+b") as stream:
        stream.seek(INSTALLED_VOLUME_FIRST_LBA * SECTOR_SIZE + newest.offset + SLOT_SIZE)
        stream.write(b"\0")
    fallback = installed_session(launch(torn_image), [
        (b"cat /notes/welcome.txt", b"Saved on the installed disk"),
        (b"run app.ivx", b"Exit status 0x0049"),
        (b"run /notes/native.ivx", b"Cannot run file"),
    ], timeout)

    rejected = bytearray()
    for copies in ((0,), (1,), (0, 1)):
        malformed_image = scratch / "misdirected.raw"
        shutil.copyfile(source, malformed_image)
        move_volume_partition(malformed_image, copies)
        raw_launch = command(configuration, malformed_image, scratch, installed_disk=True)
        rejected.extend(installed_session(raw_launch, [(b"fsinfo", b"No mounted volume")], timeout,
                                          status=EXPORT_EXIT_STATUS))
    if evidence:
        (evidence / "installed-disk.txt").write_bytes(exported + cold + recovered + fallback + rejected)
        shutil.copyfile(output, evidence / "installed-disk-saved.raw")
    print("PASS single installed disk cold boot, durable files and apps, and partition recovery and denial", flush=True)
