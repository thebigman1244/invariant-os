"""Edit, save, and assemble an exact 16 KiB source on an installed V5 disk."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import Entry, EntryType, LARGE_MAX_FILE_BYTES, Snapshot, create_volume, recover_volume
from editor_large_qemu import EDITOR_PROMPT
from installed_qemu import installed_session, read_installed_volume
from language.assembler import assemble_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from run_qemu import ROOT


PAGE_BYTES = 4096
SOURCE_PATH = b"/notes/wide.asm"
IMAGE_PATH = b"/notes/wide.ivx"
EDIT_SOURCE = b"edit " + SOURCE_PATH
BUILD_SOURCE = b"run assembler.ivx " + SOURCE_PATH + b" " + IMAGE_PATH
RUN_IMAGE = b"run " + IMAGE_PATH
ORIGINAL_MOV = b" mov edi,71"
SHORT_MOV = b"\tmov edi,7"
FINAL_MOV = b"\tmov edi,73"
EMPTY_PATH = b"/notes/empty.txt"
HELP = b"u undo   w save and close   q cancel   ? help"
FILE_FULL = b"File exceeds 16384 bytes"


def fill_to(source, offset, label):
    comment = b"# " + label + b" "
    return source + comment + b"x" * (offset - len(source) - len(comment) - 2) + b"\r\n"


def four_page_document():
    source = b".ivx2 1\r\n.entry start\r\nstart:\r\n"
    source = fill_to(source, PAGE_BYTES - 7, b"before editable line")
    source += ORIGINAL_MOV + b"\r\n"
    exit_setup = b"\tmov eax,1"
    source = fill_to(source, 2 * PAGE_BYTES - len(exit_setup) - 1, b"before split CRLF")
    source += exit_setup + b"\r\n"
    source = fill_to(source, 3 * PAGE_BYTES - 7, b"before exit across page boundary")
    source += b"    int 0x80\r\n    ud2\r\n"
    padding = b"    .zero 16384 - 34\r\n"
    source = fill_to(source, LARGE_MAX_FILE_BYTES - len(padding), b"before final directive")
    return source + padding


def check_editor_v5(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    original = four_page_document()
    edited = original.replace(ORIGINAL_MOV, FINAL_MOV, 1)
    image = assemble_source(edited.decode("ascii"))
    if (len(original) != LARGE_MAX_FILE_BYTES or len(edited) != LARGE_MAX_FILE_BYTES
            or len(image) != LARGE_MAX_FILE_BYTES or original[2 * PAGE_BYTES - 1:2 * PAGE_BYTES + 1] != b"\r\n"):
        raise RuntimeError("V5 editor fixture missed an exact source, CRLF seam, or executable boundary")
    assembler = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(assembler),
                    "--clang", clang], check=True, capture_output=True, timeout=timeout)
    notes = Entry(2, 1, EntryType.DIRECTORY, "notes")
    tool = Entry(3, 1, EntryType.FILE, "assembler.ivx", assembler.read_bytes())
    document = Entry(4, 2, EntryType.FILE, "wide.asm", original)
    executable = Entry(5, 2, EntryType.FILE, "wide.ivx", OLD_EXECUTABLE)
    empty = Entry(6, 2, EntryType.FILE, "empty.txt", b"Remove this line.\r\n")
    seed = create_volume(Snapshot((notes, tool, document, executable, empty), 7, version=5))
    volume = scratch / "source.raw"
    volume.write_bytes(seed)
    installed = scratch / "installed.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), str(installed),
                    "--clang", clang, "--volume", str(volume)], check=True, capture_output=True, timeout=timeout)
    installed_before = installed.read_bytes()
    output = scratch / "saved.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables)]

    def editor_command(line, expected=EDITOR_PROMPT):
        return line, expected, EDITOR_PROMPT

    warm = installed_session(launcher + ["--installed-disk", str(installed),
                                         "--export-installed-disk", str(output)], [
        (RUN_IMAGE, exit_status(17)),
        editor_command(EDIT_SOURCE, b"Text editor\r\n"),
        editor_command(b"?", HELP),
        editor_command(b"a", FILE_FULL),
        editor_command(b"r 5 " + FINAL_MOV + b"!", FILE_FULL),
        editor_command(b"u", b"Nothing to undo"),
        editor_command(b"r 5 " + SHORT_MOV),
        editor_command(b"a"),
        editor_command(b"a excess", FILE_FULL),
        editor_command(b"u", b"Undone"),
        editor_command(b"p", b"5      mov edi,7\r\n"),
        editor_command(b"d 5"),
        editor_command(b"u", b"Undone"),
        editor_command(b"r 5 " + FINAL_MOV),
        editor_command(b"a", FILE_FULL),
        (b"w", b"Saved"),
        editor_command(b"edit " + EMPTY_PATH, b"Text editor\r\n"),
        editor_command(b"d 1"),
        editor_command(b"p", b"Empty buffer"),
        (b"w", b"Saved"),
        (BUILD_SOURCE, exit_status(0)),
        (RUN_IMAGE, exit_status(73)),
    ], timeout)

    saved = read_installed_volume(output)
    slot, snapshot = recover_volume(saved)
    expected = Snapshot((notes, tool, replace(document, data=edited), replace(executable, data=image),
                         replace(empty, data=b"")), 7, version=5)
    if (volume.read_bytes() != seed or installed.read_bytes() != installed_before
            or slot.generation != 4 or snapshot != expected):
        raise RuntimeError("V5 editor changed the seed or exported unexpected bytes, identities, or generation")

    cold = installed_session(launcher + ["--installed-disk", str(output)], [
        editor_command(EDIT_SOURCE, b"Text editor (read-only)"),
        editor_command(b"p", b"5      mov edi,73\r\n"),
        editor_command(b"r 5 " + SHORT_MOV, b"Read-only file"),
        (b"q", b"Canceled"),
        editor_command(b"edit " + EMPTY_PATH, b"Text editor (read-only)"),
        editor_command(b"p", b"Empty buffer"),
        (b"q", b"Canceled"),
        (RUN_IMAGE, exit_status(73)),
    ], timeout)
    if (read_installed_volume(output) != saved or b"7      mov eax,1\r\n" not in cold
            or b"12      .zero 16384 - 34\r\n" not in cold):
        raise RuntimeError("cold V5 editor changed the snapshot or lost the tab and final directive")
    if evidence:
        (evidence / "v5-native-editor.txt").write_bytes(warm + cold)
        (evidence / "v5-native-editor-seed.raw").write_bytes(seed)
        (evidence / "v5-native-editor.raw").write_bytes(saved)
        (evidence / "v5-native-editor.asm").write_bytes(edited)
        (evidence / "v5-native-editor.ivx").write_bytes(image)
    print("PASS V5 native editor saves and reopens exact 16 KiB with CRLF and tabs, preserves undo, "
          "saves an empty file, and assembles runnable output", flush=True)
