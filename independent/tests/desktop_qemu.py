"""Boot the installed desktop and exercise both native windows through QMP."""

import json
from pathlib import Path
from queue import Queue
import shutil
import socket
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep

from console_qemu import capture_frame, copy_output, qmp_call, serial_commands
from directory_volume import Snapshot, create_volume
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from surface_input_qemu import click, send_motion

READY = b"INV desktop: graphical session ready"
CLOSED = b"INV desktop: closed"
HEADLESS = b"INV desktop: unavailable (GOP and PS/2 required)"
FRAME_COUNT = b"INV kernel: allocator frames in use 0x"
IDLE = b"INV kernel: idle (CLI/HLT)"

LAUNCHER = (24, 24)
COUNTER = (176, 24)
PARKED = (152, 162)
SCALE = 4
SIDE = 32 * SCALE

BACKGROUND = bytes.fromhex("17202b")
INK = bytes.fromhex("192836")
BLUE = bytes.fromhex("365a79")
ORANGE = bytes.fromhex("e89459")
PAPER = bytes.fromhex("f5e9d4")


def screen_point(origin, x, y):
    return origin[0] + x * SCALE + 1, origin[1] + y * SCALE + 1


def pixel(frame, x, y):
    width, _, raster = frame
    offset = 3 * (y * width + x)
    return raster[offset:offset + 3]


def region(frame, x, y, width, height):
    stride = frame[0] * 3
    raster = frame[2]
    start = 3 * x
    end = start + 3 * width
    return b"".join(raster[row * stride + start:row * stride + end] for row in range(y, y + height))


def counter_region(frame):
    return region(frame, *COUNTER, SIDE, SIDE)


def counter_digit(frame, foreground):
    mask = 0
    for row in range(5):
        for column in range(3):
            if pixel(frame, *screen_point(COUNTER, 26 + column, 12 + row)) == foreground:
                mask |= 1 << (row * 3 + column)
    return mask


def counter_color(frame):
    return pixel(frame, *screen_point(COUNTER, 3, 11))


def check_desktop_actions(monitor, scratch, timeout, evidence, *, missing=False):
    screenshot = scratch / "desktop.ppm"

    def await_frame(stage, predicate, *, save=False):
        deadline = monotonic() + timeout
        while True:
            frame = capture_frame(monitor, screenshot)
            if frame[0] >= 320 and frame[1] >= 200 and predicate(frame):
                if evidence is not None and save:
                    shutil.copyfile(screenshot, evidence / f"desktop-{stage}.ppm")
                return frame
            if monotonic() >= deadline:
                if evidence is not None:
                    shutil.copyfile(screenshot, evidence / f"desktop-failed-{stage}.ppm")
                raise RuntimeError(f"desktop did not render the expected {stage} state")
            sleep(0.06)

    blank_counter = BACKGROUND * (SIDE * SIDE)
    def launcher_visible(frame):
        return pixel(frame, *screen_point(LAUNCHER, 1, 1)) == INK

    count_focus = screen_point(LAUNCHER, 2, 11)
    quit_focus = screen_point(LAUNCHER, 2, 21)
    initial = await_frame("launcher", lambda frame: launcher_visible(frame)
                          and pixel(frame, *count_focus) == ORANGE
                          and counter_region(frame) == blank_counter, save=not missing)
    pointer = initial[0] // 2, initial[1] // 2

    def move(point):
        nonlocal pointer
        send_motion(monitor, point[0] - pointer[0], point[1] - pointer[1])
        pointer = point

    def press(origin, x, y):
        move(screen_point(origin, x, y))
        click(monitor)
        move(PARKED)

    def key(name):
        qmp_call(monitor, "send-key", {
            "keys": [{"type": "qcode", "data": name}],
            "hold-time": 20,
        })
        sleep(0.09)

    def quit_with_keyboard():
        key("tab")
        await_frame("quit-focus", lambda frame: pixel(frame, *quit_focus) == ORANGE
                    and pixel(frame, *count_focus) == PAPER)
        key("ret")

    press(LAUNCHER, 4, 15)
    if missing:
        # Both corners of the N in “No app” are on. The normal A and the
        # D in “Denied” have their upper-right pixel off.
        missing_label = screen_point(LAUNCHER, 2, 3), screen_point(LAUNCHER, 4, 3)
        await_frame("missing-counter", lambda frame: counter_region(frame) == blank_counter
                    and all(pixel(frame, *point) == PAPER for point in missing_label), save=True)
        quit_with_keyboard()
        return initial[:2]

    zero = await_frame("counter-open", lambda frame: launcher_visible(frame) and counter_color(frame) == BLUE
                       and counter_digit(frame, PAPER) == 0x7b6f, save=True)
    if pixel(zero, COUNTER[0] - 1, COUNTER[1] + 20) != BACKGROUND:
        raise RuntimeError("counter window drew outside its assigned bounds")
    zero_window = counter_region(zero)

    press(COUNTER, 6, 25)
    one = await_frame("counter-one", lambda frame: counter_color(frame) == ORANGE
                      and counter_digit(frame, INK) == 0x749a, save=True)
    one_window = counter_region(one)

    # The launcher now owns focus. A real Space key must not change the counter.
    press(LAUNCHER, 4, 5)
    key("spc")
    unfocused = capture_frame(monitor, screenshot)
    if counter_region(unfocused) != one_window:
        raise RuntimeError("the counter changed after keyboard input went to the launcher")

    # Focus the counter without activating either control, then use the keyboard.
    press(COUNTER, 3, 5)
    key("spc")
    await_frame("counter-two", lambda frame: counter_color(frame) == BLUE
                and counter_digit(frame, PAPER) == 0x72a3, save=True)

    key("esc")
    await_frame("counter-closed", lambda frame: launcher_visible(frame)
                and counter_region(frame) == blank_counter)

    press(LAUNCHER, 4, 5)
    key("ret")
    await_frame("counter-reopened", lambda frame: counter_region(frame) == zero_window)

    press(COUNTER, 28, 5)
    await_frame("counter-closed-by-pointer", lambda frame: launcher_visible(frame)
                and counter_region(frame) == blank_counter)

    press(LAUNCHER, 4, 5)
    quit_with_keyboard()
    return initial[:2]


def desktop_session(configuration, image, scratch, timeout, evidence, *, headless=False, missing=False):
    scratch.mkdir()
    transcript = bytearray()
    with socket.socket() as listener, (scratch / "qemu-error.log").open("wb") as errors:
        args = command(configuration, image, scratch, no_vga=headless, data_readonly=True,
                       export_volume=True, installed_disk=True)
        if not headless:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(timeout)
            args.extend(["-qmp", f"tcp:127.0.0.1:{listener.getsockname()[1]},server=off"])
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors) as process:
            chunks = Queue()
            reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
            reader.start()
            read_until, _ = serial_commands(process, chunks, transcript, timeout)
            try:
                if headless:
                    read_until(HEADLESS, 0)
                else:
                    connection, _ = listener.accept()
                    with connection, connection.makefile("rwb") as monitor:
                        connection.settimeout(timeout)
                        if "QMP" not in json.loads(monitor.readline()):
                            raise RuntimeError("desktop QEMU did not provide its QMP greeting")
                        qmp_call(monitor, "qmp_capabilities")
                        read_until(READY, 0)
                        width, height = check_desktop_actions(monitor, scratch, timeout, evidence, missing=missing)
                        read_until(CLOSED, 0)
                read_until(IDLE, 0)
                if FRAME_COUNT not in transcript or (headless and READY in transcript):
                    raise RuntimeError("desktop did not leave the kernel at its clean idle baseline")
                if process.wait(timeout=timeout) != EXPORT_EXIT_STATUS:
                    raise RuntimeError("installed desktop did not report a clean shutdown")
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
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
    if evidence is not None:
        stage = "headless" if headless else "missing-counter" if missing else "installed"
        (evidence / f"desktop-{stage}.txt").write_bytes(transcript)
    if headless:
        print("PASS headless installed desktop reports unavailable and exits cleanly", flush=True)
    elif missing:
        print("PASS installed desktop displays missing-app error without a child window", flush=True)
    else:
        print(f"PASS installed desktop pointer launch, keyboard focus, counter, relaunch and cleanup ({width}x{height})",
              flush=True)


def check_desktop(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "desktop.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), "--desktop", "--clang", clang, str(image)],
                   check=True, capture_output=True, timeout=timeout)
    desktop_session(configuration, image, scratch / "graphical", timeout, evidence)
    desktop_session(configuration, image, scratch / "headless", timeout, evidence, headless=True)

    missing_volume = scratch / "empty-volume.raw"
    missing_volume.write_bytes(create_volume(Snapshot((), 2)))
    missing_image = scratch / "desktop-empty.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), "--desktop", "--clang", clang,
                    "--volume", str(missing_volume), str(missing_image)],
                   check=True, capture_output=True, timeout=timeout)
    desktop_session(configuration, missing_image, scratch / "missing", timeout, evidence, missing=True)
