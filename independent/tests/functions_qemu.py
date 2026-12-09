"""Run compiled typed functions under the Invariant OS native console."""

import argparse
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from build import ROOT, build
from console_qemu import PROMPT, copy_output, serial_commands
from mkvolume import volume_image
from run_qemu import add_options, command, qemu_configuration

IDLE = b"INV kernel: idle (CLI/HLT)"
CALLS = """fn choose i64 i64 bool -> i64 {
    let flag let right let left
    get flag if { get left } else { get right }
    return
}
fn make_status i64 i64 -> status { call difference to_status return }
fn difference i64 i64 -> i64 { sub return }
fn above i64 i64 -> bool { gt return }
task status {
    100 let saved
    88 5 call difference
    70 10 call difference
    7 2 call above call choose
    10 call make_status let outcome
    get saved 100 eq if { get outcome } else { 1 to_status }
    exit
}"""
PROGRAMS = {
    "calls.ivx": (CALLS, 73),
    "alternate.ivx": (CALLS.replace("7 2 call above", "2 7 call above"), 50),
    "overflow.ivx": ("""fn add_pair i64 i64 -> i64 { add return }
        fn nested i64 i64 -> i64 { call add_pair return }
        task status { 9223372036854775807 1 call nested to_status exit }""", 255),
}


def check_functions_console(configuration, scratch, clang, timeout, evidence=None, *, image=None):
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
                   data_readonly=True, no_vga=True)
    transcript = bytearray()
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as process:
        chunks = Queue()
        reader = Thread(target=copy_output, args=(process.stdout, chunks), daemon=True)
        reader.start()
        read_until, enter = serial_commands(process, chunks, transcript, timeout)
        try:
            read_until(PROMPT, 0)
            for name, (_, status) in PROGRAMS.items():
                marker = f"Exit status 0x{status:04x}".encode("ascii")
                enter(f"run {name}\r".encode("ascii"), expected=(marker,))
            enter(b"exit\r", marker=IDLE, expected=(b"INV console: closed",))
        except RuntimeError as error:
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
        (evidence / "native-typed-functions.txt").write_bytes(transcript)
    print("PASS native typed functions, nested calls, reuse, and overflow (73, 50, 255)", flush=True)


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
    with TemporaryDirectory(prefix="invariant-functions-") as scratch:
        check_functions_console(qemu_configuration(args), Path(scratch) / "functions",
                             clang, args.timeout, args.evidence_dir)


if __name__ == "__main__":
    main()
