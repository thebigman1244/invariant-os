"""Exercise contiguous V3 file extents through the native console."""

import struct
import subprocess
import sys
from zlib import crc32

from directory_volume import Entry, EntryType, Snapshot, create_volume, encode_payload, recover_volume
from generations import SLOT_SIZE, SLOT_STARTS, slot_footer
from installed_qemu import installed_session
from language.compiler import compile_source
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


def file_entry(number, name, content):
    return Entry(number, 1, EntryType.FILE, name, content)


def page_sized_ivx():
    # Exit 73 at the very end of the single mapped application page.
    code = bytes.fromhex("bf 49 00 00 00 b8 01 00 00 00 cd 80")
    entry = 4096 - len(code)
    return struct.pack("<4sIII", b"IVX1", 1, 4096, entry) + b"\xcc" * (entry - 16) + code


def invalid_extent_fixtures():
    original = create_volume(Snapshot((file_entry(2, "fallback.txt", b"Older intact generation.\n"),), 3))
    snapshot = Snapshot((file_entry(2, "broken.txt", b"x" * 800), file_entry(3, "other.txt", b"y")), 4)
    payload = encode_payload(snapshot)
    overlap = bytearray(payload)
    struct.pack_into("<Q", overlap, 512 + 64 + 32, 3)  # Second sector of broken.txt.
    struct.pack_into("<I", overlap, 16, crc32(overlap[512:1024]))
    wrong_file_crc = bytearray(payload)
    wrong_file_crc[3 * 512] ^= 1
    for name, candidate in (("overlap", overlap), ("file-crc", wrong_file_crc)):
        start = SLOT_STARTS[1]
        image = bytearray(original)
        image[start:start + SLOT_SIZE] = candidate
        image[start + SLOT_SIZE:] = slot_footer(2, candidate)
        yield name, bytes(image)


def check_large_volume(configuration, scratch, console_image, clang, timeout, evidence):
    scratch.mkdir()
    snapshot = Snapshot((
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        file_entry(3, "manual.txt", b"Header in first sector.\n" + b"x" * 700 + b"\nTail in second sector.\n"),
        file_entry(4, "app.ivx", compile_source("task status { 40 " + "1 add " * 33 + "to_status exit }")),
    ), 5)
    original = create_volume(snapshot)
    source = scratch / "large-source.raw"
    source.write_bytes(original)
    output = scratch / "large-saved.raw"
    qemu, firmware, variables = configuration
    firmware_options = ["--qemu", str(qemu), "--firmware-code", str(firmware),
                        "--firmware-vars", str(variables)]
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), *firmware_options]
    replacement = b"R" * 512 + b"Z"
    exported = installed_session(launcher + ["--image", str(console_image), "--volume", str(source),
                                             "--export-volume", str(output)], [
        (b"cat manual.txt", b"Tail in second sector."),
        (b"edit manual.txt", b"Text editor (read-only)", b"edit> "),
        (b"p", b"Tail in second sector.", b"edit> "),
        (b"q", b"Canceled"),
        (b"run app.ivx", b"Exit status 0x0049"),
        (b"cp app.ivx /notes/app.ivx", b"Copied"),
        (b"cp manual.txt /notes/first.txt", b"Copied"),
        (b"cp app.ivx /notes/overflow.ivx", b"Volume is full"),
        (b"mv /notes/app.ivx /notes/native.ivx", b"Renamed"),
        (b"write /notes/first.txt " + replacement, b"Saved"),
        (b"cat /notes/first.txt", replacement),
        (b"rm /notes/first.txt", b"Removed"),
        (b"cp manual.txt /notes/second.txt", b"Copied"),
    ], timeout)
    if source.read_bytes() != original:
        raise RuntimeError("large volume mutation changed its source image")
    active, saved = recover_volume(output.read_bytes())
    if (active.generation != 7 or saved.lookup("/notes/native.ivx").data != snapshot.lookup("/app.ivx").data
            or saved.lookup("/notes/second.txt").data != snapshot.lookup("/manual.txt").data):
        raise RuntimeError("multi-sector export changed bytes, lost data, or committed a failed operation")
    cold_scratch = scratch / "cold"
    cold_scratch.mkdir()
    cold = installed_session(command(configuration, console_image, cold_scratch, data_fixture=output.read_bytes(),
                                     data_readonly=True, no_vga=True, export_volume=True), [
        (b"run /notes/native.ivx", b"Exit status 0x0049"),
        (b"cat /notes/second.txt", b"Tail in second sector."),
        (b"touch /notes/denied", b"Write denied"),
    ], timeout, status=EXPORT_EXIT_STATUS)

    maximal = scratch / "maximal.raw"
    maximal.write_bytes(create_volume(Snapshot((file_entry(2, "edge.ivx", page_sized_ivx()),), 3)))
    installed = scratch / "installed.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), str(installed), "--clang", clang,
                    "--volume", str(maximal)], check=True, capture_output=True, timeout=timeout)
    edge = installed_session(launcher + ["--installed-disk", str(installed)], [
        (b"run edge.ivx", b"Exit status 0x0049"),
    ], timeout)

    rejected = bytearray()
    for name, fixture in invalid_extent_fixtures():
        vm = scratch / name
        vm.mkdir()
        args = command(configuration, console_image, vm, data_fixture=fixture, data_readonly=True,
                       no_vga=True, export_volume=True)
        rejected.extend(installed_session(args, [(b"cat fallback.txt", b"Older intact generation."),
                                                  (b"cat broken.txt", b"Cannot open")],
                                          timeout, status=EXPORT_EXIT_STATUS))
    if evidence:
        (evidence / "large-typed-volume.txt").write_bytes(exported + cold + edge + rejected)
        (evidence / "large-typed-volume.raw").write_bytes(output.read_bytes())
    print("PASS multi-sector typed volume copy, cold boot, full-page native launch and invalid-extent recovery",
          flush=True)
