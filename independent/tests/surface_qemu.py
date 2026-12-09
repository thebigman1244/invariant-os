"""Verify the opt-in owned surface scene through native tasks and QMP pixels."""

import argparse
import json
from pathlib import Path
from queue import Queue
import re
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from build import ROOT, assemble, assemble_kernel, pe32_plus
from console_qemu import copy_output, qmp_call, serial_commands
from disk import write_disk
from run_qemu import add_options, command, qemu_configuration

ACTIVE = b"INV surfaces: two owners presented"
REAPED = b"INV surfaces: child fault and release observed"
COMPLETE = b"INV surfaces: ownership and cleanup checked"
HEADLESS = b"INV surfaces: headless request denied"
IDLE = b"INV kernel: idle (CLI/HLT)"
GOP_FAULT = (b"INV process: terminated on vector=0x000000000000000e "
             b"error=0x0000000000000007")
SCENE_BACKGROUND = bytes.fromhex("101922")
BLACK = bytes(3)


def capture(monitor, screenshot, stage):
    qmp_call(monitor, "screendump", {"filename": str(screenshot.resolve())})
    raster = screenshot.read_bytes()
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\n", raster)
    if header is None:
        raise RuntimeError("surface screenshot was not an RGB raster")
    width, height = (int(value) for value in header.groups())
    pixels = raster[header.end():]
    if width < 160 or height < 64 or len(pixels) != width * height * 3:
        raise RuntimeError("invalid surface screenshot geometry")
    peer_x, peer_y = width - 16, height - 16
    samples = {(0, 0): SCENE_BACKGROUND, (15, 18): SCENE_BACKGROUND,
               (48, 18): SCENE_BACKGROUND, (peer_x - 1, peer_y): SCENE_BACKGROUND}
    if stage != "released":
        samples.update({(17, 18): bytes.fromhex("ed412a"),
                        (18, 18): bytes.fromhex("28a4ec"), (24, 19): BLACK})
    else:
        samples.update({(16, 16): SCENE_BACKGROUND, (17, 18): SCENE_BACKGROUND})
    if stage == "active":
        samples.update({(peer_x, peer_y): bytes.fromhex("40d6a9"),
                        (peer_x + 1, peer_y): bytes.fromhex("f2ae32"),
                        (peer_x + 2, peer_y): BLACK,
                        (width - 1, height - 1): bytes.fromhex("e168d5")})
    else:
        samples.update({(peer_x, peer_y): SCENE_BACKGROUND,
                        (width - 1, height - 1): SCENE_BACKGROUND})
    for (x, y), expected in samples.items():
        offset = (y * width + x) * 3
        if pixels[offset:offset + 3] != expected:
            actual = pixels[offset:offset + 3].hex()
            raise RuntimeError(f"{stage} surface pixel {(x, y)} was {actual}, expected {expected.hex()}")
    return f"{width}x{height}"


def surface_session(configuration, image, scratch, timeout, evidence, *, headless=False):
    scratch.mkdir()
    transcript = bytearray()
    with socket.socket() as listener, (scratch / "qemu-error.log").open("wb") as errors:
        args = command(configuration, image, scratch, no_vga=headless)
        if not headless:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(timeout)
            args.extend(["-qmp", f"tcp:127.0.0.1:{listener.getsockname()[1]},server=off"])
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=errors) as process:
            chunks = Queue()
            reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
            reader.start()
            read_until, _ = serial_commands(process, chunks, transcript, timeout)
            try:
                if headless:
                    read_until(IDLE, 0)
                    if HEADLESS not in transcript or ACTIVE in transcript:
                        raise RuntimeError("headless guest did not deny surface creation")
                else:
                    connection, _ = listener.accept()
                    with connection, connection.makefile("rwb") as monitor:
                        connection.settimeout(timeout)
                        if "QMP" not in json.loads(monitor.readline()):
                            raise RuntimeError("missing QMP startup greeting")
                        qmp_call(monitor, "qmp_capabilities")
                        for marker, stage in ((ACTIVE, "active"), (REAPED, "reaped"),
                                              (IDLE, "released")):
                            read_until(marker, 0)
                            screenshot = scratch / f"surfaces-{stage}.ppm"
                            dimensions = capture(monitor, screenshot, stage)
                            if evidence:
                                shutil.copyfile(screenshot, evidence / screenshot.name)
                            if marker != IDLE:
                                process.stdin.write(b"g")
                                process.stdin.flush()
                        if (COMPLETE not in transcript or GOP_FAULT not in transcript
                                or b"cr2=0xffff800000000000" not in transcript):
                            raise RuntimeError("surface fixture did not report contained GOP fault and cleanup")
            except (TimeoutError, RuntimeError) as error:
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
        name = "surfaces-headless.txt" if headless else "surfaces-native.txt"
        (evidence / name).write_bytes(transcript)
    if headless:
        print("PASS headless surface creation denial", flush=True)
    else:
        print(f"PASS QMP owned surface pixels and task-exit cleanup ({dimensions})", flush=True)


def check_surfaces(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "surface-test.img"
    loader = pe32_plus(assemble(ROOT / "boot" / "uefi.s", clang, scratch))
    write_disk(image, loader, assemble_kernel(clang, scratch, test_mode=25))
    surface_session(configuration, image, scratch / "screen", timeout, evidence)
    surface_session(configuration, image, scratch / "headless", timeout, evidence, headless=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if clang is None or args.timeout <= 0:
        parser.error("provide an available Clang and a positive timeout")
    if args.evidence_dir:
        args.evidence_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="invariant-surfaces-") as scratch:
        check_surfaces(qemu_configuration(args), Path(scratch) / "surfaces",
                       clang, args.timeout, args.evidence_dir)


if __name__ == "__main__":
    main()
