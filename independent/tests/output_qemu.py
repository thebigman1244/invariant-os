"""Commit native task output to a V4 volume and verify it after a cold boot."""

from dataclasses import replace
import sys

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from language.compiler import compile_source
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


SOURCE = bytes(offset % 251 for offset in range(4096))
TRANSFORMED = bytes(255 - value for value in SOURCE)
SLICE = bytes((0, 255, 128, 1))


def transform_program():
    invalid_spans = (
        "-1 1", "4294967296 1", "0 -1", "0 4294967297", "0 9223372036854775807",
        "4095 2", "4097 0",
    )
    checks = "\n".join(
        f"{span} output_write -22 ne if {{ {status} set result }} else {{}}"
        for status, span in enumerate(invalid_spans, 10)
    )
    return f"""
    fn save i64 i64 -> i64 {{ output_write return }}
    task status {{
        0 var offset
        73 var result
        {checks}
        0 0 data_size input_read data_size ne if {{ 1 set result }} else {{}}
        while {{ get offset data_size lt }} do {{
            get offset 255 get offset load8 sub store8
            get offset 1 add set offset
        }}
        0 data_size call save data_size ne if {{ 2 set result }} else {{}}
        0 171 store8
        0 8 output_write -13 ne if {{ 3 set result }} else {{}}
        0 0 1 input_read -13 ne if {{ 4 set result }} else {{}}
        get result to_status exit
    }}
    """


INSPECT_PROGRAM = """task status {
    0 var offset
    0 var expected
    74 var result
    0 0 data_size input_read data_size ne if { 1 set result } else {}
    while { get offset data_size lt } do {
        get offset load8 255 get expected sub ne if { 2 set result } else {}
        get expected 1 add set expected
        get expected 251 eq if { 0 set expected } else {}
        get offset 1 add set offset
    }
    get result to_status exit
}"""

SLICE_PROGRAM = """task status {
    4 17 store8
    5 0 store8
    6 255 store8
    7 128 store8
    8 1 store8
    9 42 store8
    5 4 output_write var written
    get written -13 eq if {
        75
    } else {
        get written 4 eq if {
            4 1 output_write -13 eq if { 76 } else { 2 }
        } else { 1 }
    }
    to_status exit
}"""


def check_output(configuration, scratch, image, timeout, evidence):
    scratch.mkdir()
    output = Entry(7, 2, EntryType.FILE, "out.bin", b"Original output")
    slice_file = Entry(8, 2, EntryType.FILE, "slice.bin", b"Original slice")
    protected = Entry(9, 1, EntryType.FILE, "protected.bin", b"Original protected file")
    common = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "transform.ivx", compile_source(transform_program())),
        Entry(4, 1, EntryType.FILE, "inspect.ivx", compile_source(INSPECT_PROGRAM)),
        Entry(5, 1, EntryType.FILE, "slice.ivx", compile_source(SLICE_PROGRAM)),
        Entry(6, 1, EntryType.FILE, "source.bin", SOURCE),
    )
    base = Snapshot(common + (output, slice_file, protected), 10, expanded=True)
    initial = create_volume(base, expanded=True)
    source_path = scratch / "output-source.raw"
    source_path.write_bytes(initial)
    saved_path = scratch / "output-export.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables),
                "--image", str(image), "--volume", str(source_path), "--export-volume", str(saved_path)]

    transform = b"run transform.ivx source.bin /notes/out.bin"
    inspect = (b"run inspect.ivx /notes/out.bin", b"Exit status 0x004a")
    unscoped = (b"run slice.ivx source.bin", b"Exit status 0x004b")
    cant_run = b"Cannot run file"
    usage = b"Usage: run <program> [<source> [<output> [<aux-source>]]]"
    invalid_image = (b"run /protected.bin source.bin /notes/slice.bin", cant_run)
    unused_grant = (b"run inspect.ivx /notes/out.bin /notes/slice.bin", b"Exit status 0x004a")
    write_log = installed_session(launcher, [
        (b"grant /notes", b"Write scope: /notes"),
        (b"run slice.ivx", b"Exit status 0x004b"),
        unscoped,
        (b"run transform.ivx source.bin /protected.bin", cant_run),
        (b"run transform.ivx source.bin /notes/missing.bin", cant_run),
        (b"cat /notes/missing.bin", b"Cannot open file"),
        (b"run transform.ivx source.bin out.bin", usage),
        (transform + b" extra another", usage),
        (transform, b"Exit status 0x0049"),
        inspect,
        # Failed admission and exit without a commit must both close the grants.
        *[launch for _ in range(9) for launch in (invalid_image, unused_grant)],
        (b"run slice.ivx source.bin /notes/slice.bin", b"Exit status 0x004c"),
        unscoped,
    ], timeout)

    saved = saved_path.read_bytes()
    if source_path.read_bytes() != initial:
        raise RuntimeError("scoped output export changed its source image")
    after_full = Snapshot(common + (replace(output, data=TRANSFORMED), slice_file, protected),
                          10, expanded=True)
    after_slice = Snapshot(common + (replace(output, data=TRANSFORMED),
                                     replace(slice_file, data=SLICE), protected), 10, expanded=True)
    active, snapshot = recover_volume(saved)
    if active.generation != 3 or snapshot != after_slice:
        raise RuntimeError("scoped output export did not contain the exact second publication")

    # Hide the new footer in a private copy to verify the previous commit.
    inactive_image = bytearray(saved)
    footer = active.offset + EXPANDED_SLOT_SIZE
    inactive_image[footer:footer + 8] = bytes(8)
    prior, prior_snapshot = recover_volume(inactive_image)
    if prior.generation != 2 or prior_snapshot != after_full:
        raise RuntimeError("scoped output export did not retain the exact first publication")

    cold = scratch / "cold"
    cold.mkdir()
    args = command(configuration, image, cold, data_fixture=saved,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold_log = installed_session(args, [
        (b"fsinfo", b"Typed volume (read-only)"),
        (transform, cant_run),
        inspect,
        unscoped,
    ], timeout, status=EXPORT_EXIT_STATUS)
    if (cold / "data.raw").read_bytes() != saved:
        raise RuntimeError("read-only cold boot changed the output volume")
    if evidence:
        (evidence / "native-language-output.txt").write_bytes(write_log + cold_log)
    print("PASS scoped native output commits exact V4 bytes, denies replay, cleans up grants, and cold boots",
          flush=True)
