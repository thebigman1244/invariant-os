"""Boot the installed desktop and exercise independent native windows through QMP."""

import json
from pathlib import Path
from queue import Queue
import shutil
import socket
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep

from build import assemble
from console_qemu import capture_frame, copy_output, qmp_call, serial_commands
from directory_volume import Entry, EntryType, Snapshot, create_volume
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command
from surface_input_qemu import TIP, click, send_left_button, send_motion

READY = b"INV desktop: graphical session ready"
CLOSED = b"INV desktop: closed"
HEADLESS = b"INV desktop: unavailable (GOP and PS/2 required)"
FRAME_COUNT = b"INV kernel: allocator frames in use 0x"
IDLE = b"INV kernel: idle (CLI/HLT)"

LAUNCHER = (24, 24)
COUNTER = (176, 24)
SECOND_WINDOW = (328, 24)
PARKED = (152, 162)
SCALE = 4
SIDE = 32 * SCALE
CUE_TOP = 16
CUE_HEIGHT = 4
WINDOW_ORIGINS = (LAUNCHER, COUNTER, SECOND_WINDOW)

BACKGROUND = bytes.fromhex("17202b")
INK = bytes.fromhex("192836")
BLUE = bytes.fromhex("365a79")
ORANGE = bytes.fromhex("e89459")
PAPER = bytes.fromhex("f5e9d4")

DIGITS = (0x7b6f, 0x749a, 0x72a3, 0x39a3, 0x49ed, 0x38cf, 0x2ace, 0x24a7, 0x2aaa, 0x39aa)
CUSTOM_APP = "A1-b_c.2-Long.App_Name-27_Z.ivx"

# Expected 3 by 5 bitmap masks for the launcher names and status text.
GLYPHS = {
    ' ': 0x0000, '-': 0x01c0, '.': 0x2000, '1': 0x749a, '2': 0x72a3, '7': 0x24a7, 'A': 0x5bea,
    'F': 0x12cf, 'L': 0x7249, 'N': 0x5bfd, 'S': 0x388e, 'Z': 0x72a7, '_': 0x7000, 'a': 0x6b70, 'b': 0x3b59,
    'c': 0x6270, 'e': 0x63f0, 'g': 0x4f70, 'l': 0x4493, 'm': 0x5be8, 'n': 0x5b58, 'o': 0x2b50, 'p': 0x1758,
    'r': 0x1358, 's': 0x38b0, 't': 0x64ba, 'u': 0x6b68,
}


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


def counter_region(frame, origin=COUNTER):
    return region(frame, *origin, SIDE, SIDE)


def focus_is(frame, target):
    return all(region(frame, origin[0], CUE_TOP, SIDE, CUE_HEIGHT)
               == (ORANGE if origin == target else BACKGROUND) * (SIDE * CUE_HEIGHT)
               for origin in WINDOW_ORIGINS)


def glyph_at(frame, origin, x, y, foreground):
    mask = 0
    for row in range(5):
        for column in range(3):
            if pixel(frame, *screen_point(origin, x + column, y + row)) == foreground:
                mask |= 1 << (row * 3 + column)
    return mask


def counter_digit(frame, foreground, origin=COUNTER):
    return glyph_at(frame, origin, 26, 12, foreground)


def visible_text(frame, origin, x, y, text, foreground):
    return all(glyph_at(frame, origin, x + index * 4, y, foreground) == GLYPHS[character]
               for index, character in enumerate(text))


def app_name_visible(frame, stem):
    return all(visible_text(frame, LAUNCHER, 1, 7 + row * 5, stem[row * 8:row * 8 + 8].ljust(8), INK)
               for row in range(4))


def status_value(frame, y):
    digits = []
    for x in range(3, 28, 4):
        mask = glyph_at(frame, COUNTER, x, y, PAPER)
        if mask:
            if mask not in DIGITS:
                return None
            digits.append(str(DIGITS.index(mask)))
        elif digits:
            return None
    return int("".join(digits)) if digits else None


def counter_color(frame, origin=COUNTER):
    return pixel(frame, *screen_point(origin, 3, 11))


def counter_has_value(frame, value, origin=COUNTER):
    background, foreground = (ORANGE, INK) if value % 2 else (BLUE, PAPER)
    return (counter_color(frame, origin) == background
            and counter_digit(frame, foreground, origin) == DIGITS[value])


def check_desktop_actions(monitor, scratch, timeout, evidence, *, missing=False, custom=False):
    screenshot = scratch / "desktop.ppm"

    def await_frame(stage, predicate, *, save=False):
        deadline = monotonic() + timeout
        while True:
            frame = capture_frame(monitor, screenshot)
            if frame[0] >= SECOND_WINDOW[0] + SIDE and frame[1] >= 200 and predicate(frame):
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
        return visible_text(frame, LAUNCHER, 8, 1, "Apps", PAPER)

    def child_absent(frame):
        return (launcher_visible(frame) and counter_region(frame) == blank_counter
                and counter_region(frame, SECOND_WINDOW) == blank_counter)

    open_focus = screen_point(LAUNCHER, 0, 27)
    quit_focus = screen_point(LAUNCHER, 16, 27)
    previous = screen_point(LAUNCHER, 0, 0)
    following = screen_point(LAUNCHER, 31, 0)
    name = CUSTOM_APP[:-4] if custom else "counter"

    if missing:
        initial = await_frame(
            "missing-counter", lambda frame: child_absent(frame)
            and visible_text(frame, LAUNCHER, 1, 7, "No app", INK)
            and pixel(frame, *quit_focus) == ORANGE,
            save=True,
        )
    else:
        initial = await_frame(
            "custom-launcher" if custom else "launcher",
            lambda frame: child_absent(frame) and app_name_visible(frame, name)
            and pixel(frame, *open_focus) == ORANGE
            and pixel(frame, *previous) == (INK if custom else BLUE)
            and pixel(frame, *following) == (INK if custom else BLUE),
            save=True,
        )
    pointer = initial[0] // 2, initial[1] // 2

    def move(point):
        nonlocal pointer
        send_motion(monitor, point[0] - pointer[0], point[1] - pointer[1])
        pointer = point

    def press(origin, x, y):
        move(screen_point(origin, x, y))
        click(monitor)
        move(PARKED)

    def key(*names):
        qmp_call(monitor, "send-key", {
            "keys": [{"type": "qcode", "data": name} for name in names],
            "hold-time": 20,
        })
        sleep(0.09)

    # The shortcut does not turn into the launcher's ordinary Tab action.
    one_window_action = quit_focus if missing else open_focus
    key("alt", "tab")
    await_frame("only-window-focus", lambda frame: focus_is(frame, LAUNCHER)
                and pixel(frame, *one_window_action) == ORANGE)

    def quit_with_keyboard():
        key("tab")
        await_frame("quit-focus", lambda frame: pixel(frame, *quit_focus) == ORANGE
                    and pixel(frame, *open_focus) == BLUE)
        key("ret")

    if missing:
        press(LAUNCHER, 4, 29)
        await_frame("empty-open-unavailable", lambda frame: child_absent(frame)
                    and visible_text(frame, LAUNCHER, 1, 7, "No app", INK))
        key("ret")
        return initial[:2]

    if custom:
        key("right")
        key("left")
        await_frame("custom-selection", lambda frame: child_absent(frame) and app_name_visible(frame, name))

    press(LAUNCHER, 4, 29)
    zero = await_frame("counter-open", lambda frame: launcher_visible(frame) and counter_color(frame) == BLUE
                       and counter_digit(frame, PAPER) == DIGITS[0], save=not custom)
    if pixel(zero, COUNTER[0] - 1, COUNTER[1] + 20) != BACKGROUND:
        raise RuntimeError("counter window drew outside its assigned bounds")
    if custom:
        press(COUNTER, 6, 25)
        await_frame("custom-app-open", lambda frame: counter_color(frame) == ORANGE
                    and counter_digit(frame, INK) == DIGITS[1], save=True)
        key("esc")
        await_frame("custom-app-closed", lambda frame: child_absent(frame) and app_name_visible(frame, name))
        quit_with_keyboard()
        return initial[:2]

    zero_window = counter_region(zero)

    press(COUNTER, 6, 25)
    one = await_frame("counter-one", lambda frame: counter_color(frame) == ORANGE
                      and counter_digit(frame, INK) == DIGITS[1], save=True)
    one_window = counter_region(one)

    # The launcher now owns focus. A real Space key must not change the counter.
    press(LAUNCHER, 12, 3)
    key("spc")
    unfocused = capture_frame(monitor, screenshot)
    if counter_region(unfocused) != one_window:
        raise RuntimeError("the counter changed after keyboard input went to the launcher")

    # Focus the counter without activating either control, then use the keyboard.
    press(COUNTER, 3, 5)
    key("spc")
    await_frame("counter-two", lambda frame: focus_is(frame, COUNTER) and counter_color(frame) == BLUE
                and counter_digit(frame, PAPER) == DIGITS[2], save=True)

    key("esc")
    await_frame("counter-closed", lambda frame: launcher_visible(frame)
                and counter_region(frame) == blank_counter)

    press(LAUNCHER, 12, 3)
    key("ret")
    await_frame("counter-reopened", lambda frame: counter_region(frame) == zero_window)

    press(COUNTER, 28, 5)
    await_frame("counter-closed-by-pointer", lambda frame: launcher_visible(frame)
                and counter_region(frame) == blank_counter)

    key("right")
    await_frame("status-selected", lambda frame: child_absent(frame) and app_name_visible(frame, "status"))
    key("right")
    await_frame("catalog-wrap-forward", lambda frame: child_absent(frame) and app_name_visible(frame, "counter"))
    key("left")
    await_frame("catalog-wrap-backward", lambda frame: child_absent(frame) and app_name_visible(frame, "status"))
    press(LAUNCHER, 3, 3)
    await_frame("counter-selected-again", lambda frame: child_absent(frame) and app_name_visible(frame, "counter"))
    press(LAUNCHER, 28, 3)
    await_frame("status-selected-again", lambda frame: child_absent(frame) and app_name_visible(frame, "status"))
    key("ret")
    # The earlier Counter launches used PIDs 5 and 6. Status gets PID 7
    # in the first slot and stays open while the next Counter is launched.
    status = await_frame("status-open", lambda frame: visible_text(frame, COUNTER, 1, 3, "Status", PAPER)
                         and status_value(frame, 15) == 7 and status_value(frame, 26) is not None, save=True)
    before = status_value(status, 26)

    press(LAUNCHER, 3, 3)
    await_frame("counter-selection-with-status", lambda frame: app_name_visible(frame, "counter")
                and status_value(frame, 15) == 7)
    press(LAUNCHER, 4, 29)
    both = await_frame("two-app-windows", lambda frame: status_value(frame, 15) == 7
                       and counter_has_value(frame, 0, SECOND_WINDOW) and launcher_visible(frame),
                       save=True)
    if pixel(both, SECOND_WINDOW[0] - 1, SECOND_WINDOW[1] + 20) != BACKGROUND:
        raise RuntimeError("the second window drew outside its assigned bounds")
    key("spc")
    await_frame("second-window-keyboard", lambda frame: status_value(frame, 15) == 7
                and counter_has_value(frame, 1, SECOND_WINDOW))

    # Moving keyboard focus to Status stops Space reaching Counter.
    press(COUNTER, 3, 5)
    key("spc")

    def status_advanced(frame):
        seconds = status_value(frame, 26)
        return (status_value(frame, 15) == 7 and seconds is not None and seconds > before
                and counter_has_value(frame, 1, SECOND_WINDOW))

    await_frame("status-advanced", status_advanced, save=True)

    # Opening a third app or quitting with live children preserves both.
    press(LAUNCHER, 4, 29)
    await_frame("two-app-limit", lambda frame: visible_text(frame, LAUNCHER, 1, 7, "Full", INK)
                and status_value(frame, 15) == 7 and counter_has_value(frame, 1, SECOND_WINDOW),
                save=True)
    press(LAUNCHER, 20, 29)
    await_frame("quit-with-children", lambda frame: visible_text(frame, LAUNCHER, 1, 7, "App open", INK)
                and status_value(frame, 15) == 7 and counter_has_value(frame, 1, SECOND_WINDOW))

    # Releasing the first slot leaves the second app and its state intact.
    press(COUNTER, 28, 5)
    await_frame("first-slot-cleared", lambda frame: counter_region(frame) == blank_counter
                and counter_has_value(frame, 1, SECOND_WINDOW))
    press(LAUNCHER, 28, 3)
    await_frame("status-relaunch-selection", lambda frame: app_name_visible(frame, "status"))
    press(LAUNCHER, 4, 29)
    await_frame("status-relaunched", lambda frame: status_value(frame, 15) == 9
                and counter_has_value(frame, 1, SECOND_WINDOW), save=True)
    key("esc")
    await_frame("status-relaunch-closed", lambda frame: counter_region(frame) == blank_counter
                and counter_has_value(frame, 1, SECOND_WINDOW))

    # A second instance of the same executable starts at zero and only
    # changes when its own window receives input.
    press(LAUNCHER, 3, 3)
    await_frame("counter-pair-selection", lambda frame: app_name_visible(frame, "counter"))
    press(LAUNCHER, 4, 29)
    await_frame("independent-counter-start", lambda frame: counter_has_value(frame, 0)
                and counter_has_value(frame, 1, SECOND_WINDOW))
    key("spc")
    key("spc")
    await_frame("independent-counter-pair", lambda frame: counter_has_value(frame, 2)
                and counter_has_value(frame, 1, SECOND_WINDOW), save=True)

    key("alt", "tab")
    await_frame("keyboard-focus-forward", lambda frame: focus_is(frame, SECOND_WINDOW))
    key("spc")
    await_frame("keyboard-input-second-counter", lambda frame: counter_has_value(frame, 2)
                and counter_has_value(frame, 2, SECOND_WINDOW))

    key("shift_r", "alt_r", "tab")
    await_frame("keyboard-focus-reverse", lambda frame: focus_is(frame, COUNTER))
    key("spc")
    await_frame("keyboard-input-first-counter", lambda frame: focus_is(frame, COUNTER)
                and counter_has_value(frame, 3) and counter_has_value(frame, 2, SECOND_WINDOW),
                save=True)

    key("shift", "alt", "tab")
    await_frame("keyboard-focus-launcher", lambda frame: focus_is(frame, LAUNCHER)
                and pixel(frame, *open_focus) == ORANGE)
    key("alt", "tab")
    await_frame("keyboard-focus-back-to-first", lambda frame: focus_is(frame, COUNTER))

    # Moving off the old cue must restore background from the cursor backing.
    cue_hotspot = (COUNTER[0] + 48, CUE_TOP + 1)
    move(cue_hotspot)
    await_frame("cursor-over-focus-cue", lambda frame: pixel(frame, *cue_hotspot) == TIP)
    key("alt", "tab")
    move(PARKED)
    await_frame("keyboard-focus-cue-erased-under-cursor", lambda frame: focus_is(frame, SECOND_WINDOW))

    # A keyboard switch is ignored while this window owns a left-button press.
    move(screen_point(SECOND_WINDOW, 6, 25))
    send_left_button(monitor, True)
    try:
        key("alt", "tab")
        await_frame("keyboard-focus-held-by-press", lambda frame: focus_is(frame, SECOND_WINDOW))
    finally:
        send_left_button(monitor, False)
    move(PARKED)
    await_frame("held-press-release-to-original-window", lambda frame: counter_has_value(frame, 3)
                and counter_has_value(frame, 3, SECOND_WINDOW))

    key("alt", "tab")
    await_frame("keyboard-focus-wrap", lambda frame: focus_is(frame, LAUNCHER)
                and pixel(frame, *open_focus) == ORANGE)
    press(SECOND_WINDOW, 28, 5)
    await_frame("second-slot-cleared", lambda frame: focus_is(frame, LAUNCHER)
                and counter_has_value(frame, 3) and counter_region(frame, SECOND_WINDOW) == blank_counter)
    key("shift", "alt", "tab")
    await_frame("keyboard-focus-skips-closed-slot", lambda frame: focus_is(frame, COUNTER))
    key("esc")
    await_frame("both-slots-cleared", lambda frame: child_absent(frame) and focus_is(frame, LAUNCHER))

    quit_with_keyboard()
    return initial[:2]


def desktop_session(configuration, image, scratch, timeout, evidence, *, headless=False, missing=False, custom=False):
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
                        width, height = check_desktop_actions(monitor, scratch, timeout, evidence,
                                                              missing=missing, custom=custom)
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
        if headless:
            stage = "headless"
        elif missing:
            stage = "missing-counter"
        elif custom:
            stage = "custom-catalog"
        else:
            stage = "installed"
        (evidence / f"desktop-{stage}.txt").write_bytes(transcript)
    if headless:
        print("PASS headless installed desktop reports unavailable and exits cleanly", flush=True)
    elif missing:
        print("PASS installed desktop displays missing-app error without a child window", flush=True)
    elif custom:
        print("PASS installed desktop wraps and launches a custom root app, skipping directories and unrelated files",
              flush=True)
    else:
        print(f"PASS installed desktop runs two independent apps, switches focus, enforces quota and reclaims windows "
              f"({width}x{height})",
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

    binary = assemble(ROOT / "userland/counter.s", clang, scratch, desktop=True)
    custom_volume = scratch / "custom-volume.raw"
    custom_volume.write_bytes(create_volume(Snapshot((
        Entry(2, 1, EntryType.FILE, "notes.txt", b"A root file outside the app catalog"),
        Entry(3, 1, EntryType.DIRECTORY, "decoy.ivx"),
        Entry(4, 3, EntryType.FILE, "nested.ivx", binary),
        Entry(5, 1, EntryType.FILE, CUSTOM_APP, binary),
    ), 6)))
    custom_image = scratch / "desktop-custom.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), "--desktop", "--clang", clang,
                    "--volume", str(custom_volume), str(custom_image)],
                   check=True, capture_output=True, timeout=timeout)
    desktop_session(configuration, custom_image, scratch / "custom", timeout, evidence, custom=True)
