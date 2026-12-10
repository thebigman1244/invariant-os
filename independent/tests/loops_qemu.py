"""Execute compiled mutable locals and loops in the native console."""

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

PROGRAMS = {
    "zero.ivx": ("""task status {
        73
        while { 0 1 eq } do { 9 add }
        to_status exit
    }""", 73),
    "nested.ivx": ("""
        fn step i64 -> i64 { 1 add return }
        fn within i64 i64 -> bool { lt return }
        fn count i64 -> i64 {
            var limit
            0 var outer
            0 var inner
            0 var result
            while { get outer get limit call within } do {
                0 set inner
                while { get inner 2 call within } do {
                    get outer 1 eq if {
                        get result 10 add set result
                    } else {
                        get result get inner add set result
                    }
                    get inner call step set inner
                }
                get outer call step set outer
            }
            get result return
        }
        task status { 40 3 call count add to_status exit }
    """, 62),
    "endless.ivx": ("""task status {
        while { 0 0 eq } do {}
        1 to_status exit
    }""", 0x0200),
    "typed.ivx": ("""
        fn while i64 -> i64 { 1 add return }
        task status {
            38 to_status var set
            0 var while
            0 0 eq var do
            while { get do } do {
                get while call while set while
                get while 1 eq if {
                    39 to_status set set
                } else {
                    41 to_status set set
                }
                get while 1 le set do
            }
            get set exit
        }
    """, 41),
}


def check_loops_console(configuration, scratch, clang, timeout, evidence=None, *, image=None):
    scratch.mkdir()
    if image is None:
        boot = scratch / "boot"
        build(boot, clang, console=True)
        image = boot / "invariant-os.img"
    compiler = ROOT / "language" / "compiler.py"
    files = {}
    for name, (program, _) in PROGRAMS.items():
        binary = scratch / name
        source = binary.with_suffix(".iv")
        source.write_text(program, encoding="utf-8")
        subprocess.run([sys.executable, str(compiler), str(source), str(binary)], check=True)
        files[name] = binary.read_bytes()

    args = command(configuration, image, scratch, data_fixture=volume_image(files),
                   data_readonly=True, no_vga=True, export_volume=True)
    commands = [
        (f"run {name}".encode("ascii"), f"Exit status 0x{status:04x}".encode("ascii"))
        for name, (_, status) in PROGRAMS.items()
    ]
    transcript = installed_session(args, commands, timeout, status=EXPORT_EXIT_STATUS)
    if evidence:
        (evidence / "native-typed-loops.txt").write_bytes(transcript)
    print("PASS native zero-iteration and nested loops, timeout, and typed updates (73, 62, 512, 41)",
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
    with TemporaryDirectory(prefix="invariant-loops-") as scratch:
        check_loops_console(qemu_configuration(args), Path(scratch) / "loops",
                            clang, args.timeout, args.evidence_dir)


if __name__ == "__main__":
    main()
