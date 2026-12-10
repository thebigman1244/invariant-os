"""Run compiled private byte-page operations in the native console."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from build import ROOT, build
from installed_qemu import installed_session
from mkvolume import volume_image
from run_qemu import EXPORT_EXIT_STATUS, add_options, command, qemu_configuration


BOUNDARY_PROGRAM = """task status {
    0 37 store8
    data_size 1 sub 255 store8
    0 load8 37 eq if {
        data_size 1 sub load8 255 eq if {
            data_size 4096 eq if { 73 } else { 3 }
        } else { 2 }
    } else { 1 }
    to_status exit
}"""

EMPTY_PROGRAM = """task status {
    0 load8 0 eq if {
        data_size 1 sub load8 0 eq if { 0 } else { 2 }
    } else { 1 }
    to_status exit
}"""

LOOP_PROGRAM = """task status {
    0 var index
    0 var sum
    while { get index 12 lt } do {
        get index get index 1 add store8
        get sum get index load8 add set sum
        get index 1 add set index
    }
    get sum to_status exit
}"""

INVALID_BOUNDARIES = {
    "load-low.ivx": "-1 load8",
    "load-high.ivx": "data_size load8",
    "store-low.ivx": "-1 1 store8",
    "store-high.ivx": "data_size 1 store8",
    "value-low.ivx": "0 -1 store8",
    "value-high.ivx": "0 256 store8",
}

INVALID_WIDTHS = {
    "load-wrap.ivx": "4294967296 load8",
    "store-wrap.ivx": "4294967296 1 store8",
    "value-wrap.ivx": "0 4294967296 store8",
}


def run_programs(configuration, scratch, image, programs, launches, timeout):
    scratch.mkdir()
    compiler = ROOT / "language" / "compiler.py"
    files = {}
    for name, program in programs.items():
        binary = scratch / name
        source = binary.with_suffix(".iv")
        source.write_text(program, encoding="utf-8")
        subprocess.run([sys.executable, str(compiler), str(source), str(binary)], check=True)
        files[name] = binary.read_bytes()
    args = command(configuration, image, scratch, data_fixture=volume_image(files),
                   data_readonly=True, no_vga=True, export_volume=True)
    commands = [
        (f"run {name}".encode("ascii"),
         f"Exit status 0x{status:04x}".encode("ascii"))
        for name, status in launches
    ]
    return installed_session(args, commands, timeout, status=EXPORT_EXIT_STATUS)


def invalid_programs(operations):
    programs = {}
    for name, operation in operations.items():
        # A load that improperly returns must exit 1 regardless of the byte read.
        suffix = "0 eq if { 1 } else { 1 }" if name.startswith("load-") else "1"
        programs[name] = f"task status {{ {operation} {suffix} to_status exit }}"
    return programs


def check_language_data(configuration, scratch, clang, timeout, evidence=None, *, image=None):
    scratch.mkdir()
    if image is None:
        boot = scratch / "boot"
        build(boot, clang, console=True)
        image = boot / "invariant-os.img"

    boundaries = {"boundaries.ivx": BOUNDARY_PROGRAM, "empty.ivx": EMPTY_PROGRAM}
    boundary_launches = [
        ("empty.ivx", 0), ("boundaries.ivx", 73), ("empty.ivx", 0),
        *((name, 255) for name in INVALID_BOUNDARIES),
        ("boundaries.ivx", 73), ("empty.ivx", 0),
    ]
    boundary_log = run_programs(configuration, scratch / "boundaries", image,
                                boundaries | invalid_programs(INVALID_BOUNDARIES),
                                boundary_launches, timeout)

    width_launches = [*((name, 255) for name in INVALID_WIDTHS), ("loop.ivx", 78)]
    width_log = run_programs(configuration, scratch / "width", image,
                             {"loop.ivx": LOOP_PROGRAM} | invalid_programs(INVALID_WIDTHS),
                             width_launches, timeout)
    if evidence:
        (evidence / "native-language-data.txt").write_bytes(boundary_log)
        (evidence / "native-language-data-width.txt").write_bytes(width_log)
    print("PASS native data-page boundaries, unsigned loads, nine bounds traps, byte loop, and clearing",
          flush=True)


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
    with TemporaryDirectory(prefix="invariant-language-data-") as scratch:
        check_language_data(qemu_configuration(args), Path(scratch) / "data", clang, args.timeout,
                            args.evidence_dir)


if __name__ == "__main__":
    main()
