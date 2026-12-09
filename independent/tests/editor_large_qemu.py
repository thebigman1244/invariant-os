"""Exercise full-page documents and legacy size limits in the native editor."""

import subprocess
import sys

from directory_volume import Entry, EntryType, MAX_FILE_BYTES, Snapshot, create_volume, recover_volume
from generations import create_volume as create_flat_volume
from installed_qemu import installed_session, read_installed_volume
from mkvolume import SECTOR
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command

EDITOR_PROMPT = b"edit> "


def check_large_editor(configuration, scratch, console_image, clang, timeout, evidence):
    scratch.mkdir()
    old_line = b"Original: " + b"x" * (MAX_FILE_BYTES - len(b"Original: end\r\n")) + b"end"
    new_line = b"Replaced: " + b"y" * (MAX_FILE_BYTES - len(b"Replaced: end\r\n")) + b"end"
    original = create_volume(Snapshot((
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 2, EntryType.FILE, "large.txt", old_line + b"\r\n"),
    ), 4))
    volume_file = scratch / "source-volume.raw"
    volume_file.write_bytes(original)
    source = scratch / "installed.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), str(source),
                    "--clang", clang, "--volume", str(volume_file)], check=True, timeout=timeout)
    original_disk = source.read_bytes()
    exported = scratch / "saved.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables)]
    edit = installed_session(launcher + ["--installed-disk", str(source),
                                         "--export-installed-disk", str(exported)], [
        (b"edit /notes/large.txt", b"Text editor\r\n", EDITOR_PROMPT),
        (b"p", b"1  " + old_line + b"\r\n", EDITOR_PROMPT),
        (b"r 1 " + new_line, EDITOR_PROMPT, EDITOR_PROMPT),
        (b"p", b"1  " + new_line + b"\r\n", EDITOR_PROMPT),
        (b"a", b"File exceeds 4096 bytes", EDITOR_PROMPT),
        (b"r 1 " + new_line + b"!", b"File exceeds 4096 bytes", EDITOR_PROMPT),
        (b"p", b"1  " + new_line + b"\r\n", EDITOR_PROMPT),
        (b"u", b"Undone", EDITOR_PROMPT),
        (b"p", b"1  " + old_line + b"\r\n", EDITOR_PROMPT),
        (b"r 1 " + new_line, EDITOR_PROMPT, EDITOR_PROMPT),
        (b"w", b"Saved"),
    ], timeout)
    saved_bytes = read_installed_volume(exported)
    active, snapshot = recover_volume(saved_bytes)
    document = snapshot.lookup("/notes/large.txt")
    if (source.read_bytes() != original_disk or active.generation != 2 or document.object_id != 3
            or document.data != new_line + b"\r\n"):
        raise RuntimeError("full-page save altered the source, object identity, generation, or document bytes")

    cold = installed_session(launcher + ["--installed-disk", str(exported)], [
        (b"edit /notes/large.txt", b"Text editor (read-only)", EDITOR_PROMPT),
        (b"p", b"1  " + new_line + b"\r\n", EDITOR_PROMPT),
        (b"a denied", b"Read-only file", EDITOR_PROMPT),
        (b"q", b"Canceled"),
    ], timeout)

    constrained_scratch = scratch / "constrained"
    constrained_scratch.mkdir()
    smaller_line = old_line[:-SECTOR]
    constrained_volume = create_volume(Snapshot((
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 2, EntryType.FILE, "large.txt", smaller_line + b"\r\n"),
        Entry(4, 1, EntryType.FILE, "reserved.txt", b"Another file owns the eighth sector.\n"),
    ), 5))
    constrained = installed_session(command(configuration, console_image, constrained_scratch,
                                            data_fixture=constrained_volume, no_vga=True,
                                            export_volume=True), [
        (b"edit /notes/large.txt", b"Text editor\r\n", EDITOR_PROMPT),
        (b"r 1 " + new_line, EDITOR_PROMPT, EDITOR_PROMPT),
        (b"w", b"Save failed. Buffer kept.", EDITOR_PROMPT),
        (b"p", b"1  " + new_line + b"\r\n", EDITOR_PROMPT),
        (b"u", b"Undone", EDITOR_PROMPT),
        (b"p", b"1  " + smaller_line + b"\r\n", EDITOR_PROMPT),
        (b"q", b"Canceled"),
    ], timeout, status=EXPORT_EXIT_STATUS)
    if (constrained_scratch / "data.raw").read_bytes() != constrained_volume:
        raise RuntimeError("out-of-space editor save changed the disk image")

    flat_scratch = scratch / "flat"
    flat_scratch.mkdir()
    flat_line = b"Legacy: " + b"z" * (SECTOR - len(b"Legacy: \n"))
    flat_volume = create_flat_volume({"hello.txt": flat_line + b"\n"})
    flat = installed_session(command(configuration, console_image, flat_scratch, data_fixture=flat_volume,
                                     no_vga=True, export_volume=True), [
        (b"edit hello.txt", b"Text editor\r\n", EDITOR_PROMPT),
        (b"a", b"File exceeds 512 bytes", EDITOR_PROMPT),
        (b"p", b"1  " + flat_line + b"\r\n", EDITOR_PROMPT),
        (b"u", b"Nothing to undo", EDITOR_PROMPT),
        (b"q", b"Canceled"),
    ], timeout, status=EXPORT_EXIT_STATUS)
    if (flat_scratch / "data.raw").read_bytes() != flat_volume:
        raise RuntimeError("rejected flat-volume edit changed the disk image")

    if evidence:
        (evidence / "large-native-editor.txt").write_bytes(edit + cold + constrained + flat)
        (evidence / "large-native-editor.raw").write_bytes(saved_bytes)
    print("PASS native editor full-page installed-disk save, undo, cold boot and size/space denials", flush=True)
