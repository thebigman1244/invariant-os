"""Drive the native surface pointer with real relative input through QMP."""
import argparse
import json
from pathlib import Path
from queue import Queue
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from build import ROOT, assemble, assemble_kernel, pe32_plus
from console_qemu import capture_frame, copy_output, qmp_call, serial_commands
from disk import write_disk
from run_qemu import add_options, command, qemu_configuration
from surface_qemu import GOP_FAULT, IDLE, SCENE_BACKGROUND

PREFIX = b"INV surface input: "
READY = PREFIX + b"two owners ready"
FIRST = PREFIX + b"init received its click"
MOVED = PREFIX + b"focused owner received local motion"
DRAG_RELEASED = PREFIX + b"outside release matched the press owner"
OUTSIDE = PREFIX + b"outside click cleared focus"
REAPED = PREFIX + b"focused peer reaped"
RELEASED = PREFIX + b"focused handle released"
COMPLETE = PREFIX + b"owner delivery and focus cleanup checked"
HEADLESS = PREFIX + b"headless input denied"
TIP = b"\xf5\xf5\xf5"


def send_motion(monitor, dx, dy):
    while dx or dy:
        step_x = max(-90, min(90, dx))
        step_y = max(-90, min(90, dy))
        events = [{"type": "rel", "data": {"axis": axis, "value": value}}
                  for axis, value in (("x", step_x), ("y", step_y)) if value]
        qmp_call(monitor, "input-send-event", {"events": events})
        dx -= step_x
        dy -= step_y
        sleep(0.045)


def send_left_button(monitor, down):
    event = {"type": "btn", "data": {"button": "left", "down": down}}
    qmp_call(monitor, "input-send-event", {"events": [event]})
    sleep(0.08)


def click(monitor):
    send_left_button(monitor, True)
    send_left_button(monitor, False)


def check_raster(monitor, scratch, process, read_until, transcript, evidence):
    def shot(stage):
        path = scratch / f"surface-input-{stage}.ppm"
        frame = capture_frame(monitor, path)
        if evidence:
            shutil.copyfile(path, evidence / path.name)
        return frame

    def pixel(raster, x, y):
        index = 3 * (y * width + x)
        return raster[index:index + 3]

    def unchanged_outside(before, after, x, y):
        if pixel(after, x, y) != TIP:
            raise RuntimeError(f"pointer tip missing at {(x, y)}")
        for row in range(height):
            start = 3 * row * width
            end = start + 3 * width
            if y <= row < y + 16:
                first = start + 3 * x
                last = min(end, first + 3 * 12)
                if before[start:first] == after[start:first] and before[last:end] == after[last:end]:
                    continue
            elif before[start:end] == after[start:end]:
                continue
            raise RuntimeError("surface pointer left a trail outside its current sprite")

    read_until(READY, 0)
    width, height, baseline = shot("initial")
    if (pixel(baseline, 17, 18) != bytes.fromhex("ed412a")
            or pixel(baseline, width - 1, height - 1) != bytes.fromhex("40d6a9")):
        raise RuntimeError("both native owners did not render their distinct surface pixels")
    send_motion(monitor, 17 - width // 2, 18 - height // 2)
    unchanged_outside(baseline, shot("over-init")[2], 17, 18)
    click(monitor)
    read_until(FIRST, 0)

    send_motion(monitor, 1, 0)
    read_until(MOVED, 0)
    send_left_button(monitor, True)
    send_motion(monitor, 30, 0)  # x=48 is exactly beyond the first surface.
    unchanged_outside(baseline, shot("half-open-edge")[2], 48, 18)
    send_left_button(monitor, False)
    read_until(DRAG_RELEASED, 0)
    click(monitor)
    send_motion(monitor, -31, 0)
    process.stdin.write(b"g")
    process.stdin.flush()
    read_until(OUTSIDE, 0)

    send_motion(monitor, width + 50 - 17, height + 50 - 18)
    unchanged_outside(baseline, shot("clipped-peer")[2], width - 1, height - 1)
    click(monitor)
    read_until(REAPED, 0)
    send_motion(monitor, 18 - width, 19 - height)
    _, _, reaped = shot("peer-reaped")
    if pixel(reaped, width - 1, height - 1) != SCENE_BACKGROUND:
        raise RuntimeError("moving off the reaped surface restored stale edge pixels")
    if pixel(reaped, 17, 18) != TIP:
        raise RuntimeError("pointer lost its expected init hotspot after the clipped move")
    click(monitor)
    read_until(IDLE, 0)
    if RELEASED not in transcript or COMPLETE not in transcript or GOP_FAULT not in transcript:
        raise RuntimeError("native owners did not verify focus release and fault cleanup")
    if shot("finished")[2] != SCENE_BACKGROUND * (width * height):
        raise RuntimeError("released surfaces or pointer left pixels after final idle")
    return width, height


def surface_input_session(configuration, image, scratch, timeout, evidence, *, headless=False):
    scratch.mkdir()
    transcript = bytearray()
    with socket.socket() as listener, (scratch / "qemu-error.log").open("wb") as errors:
        args = command(configuration, image, scratch, no_vga=headless)
        if not headless:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(timeout)
            args += ["-qmp", f"tcp:127.0.0.1:{listener.getsockname()[1]},server=off"]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors) as process:
            chunks = Queue()
            reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
            reader.start()
            read_until, _ = serial_commands(process, chunks, transcript, timeout)
            try:
                if headless:
                    read_until(IDLE, 0)
                    if HEADLESS not in transcript or READY in transcript:
                        raise RuntimeError("headless surface input syscall was not denied")
                else:
                    connection, _ = listener.accept()
                    with connection, connection.makefile("rwb") as monitor:
                        connection.settimeout(timeout)
                        if "QMP" not in json.loads(monitor.readline()):
                            raise RuntimeError("missing QMP startup greeting")
                        qmp_call(monitor, "qmp_capabilities")
                        width, height = check_raster(monitor, scratch, process, read_until, transcript, evidence)
            except (OSError, RuntimeError) as error:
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
        name = "surface-input-headless.txt" if headless else "surface-input-native.txt"
        (evidence / name).write_bytes(transcript)
    if headless:
        print("PASS headless surface pointer denial", flush=True)
    else:
        print(f"PASS QMP surface pointer focus, owner events and cleanup ({width}x{height})", flush=True)


def check_surface_input(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "surface-input.img"
    loader = pe32_plus(assemble(ROOT / "boot" / "uefi.s", clang, scratch))
    write_disk(image, loader, assemble_kernel(clang, scratch, test_mode=31))
    surface_input_session(configuration, image, scratch / "screen", timeout, evidence)
    surface_input_session(configuration, image, scratch / "headless", timeout, evidence, headless=True)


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
    with TemporaryDirectory(prefix="invariant-surface-input-") as scratch:
        check_surface_input(qemu_configuration(args), Path(scratch) / "surface-input",
                            clang, args.timeout, args.evidence_dir)


if __name__ == "__main__":
    main()
