"""Run compiled immutable locals under the Invariant OS native console."""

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
PROGRAMS = {
    "locals.ivx": ("""task status {
        70 let base
        3 let step
        get base get step gt let ready
        get ready if { get base get step add } else { 1 }
        to_status let result
        get result exit
    }""", 73),
    "alternate.ivx": ("""task status {
        40 let base
        2 let step
        get step get base gt let ready
        get ready if { 1 } else { get base get step add }
        to_status let result
        get result exit
    }""", 42),
    "overflow.ivx": ("""task status {
        9223372036854775807 let limit
        get limit 1 add to_status exit
    }""", 255),
}


def check_locals_console(configuration, scratch, clang, timeout, evidence=None, *, image=None):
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
        (evidence / "native-typed-locals.txt").write_bytes(transcript)
    print("PASS native typed locals, both branch paths, and overflow exit (73, 42, 255)", flush=True)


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
    with TemporaryDirectory(prefix="invariant-locals-") as scratch:
        check_locals_console(qemu_configuration(args), Path(scratch) / "locals",
                             clang, args.timeout, args.evidence_dir)


if __name__ == "__main__":
    main()
