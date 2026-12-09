"""Run a separately assembled and linked two-module program in Invariant OS."""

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


def check_linked_console(configuration, scratch, clang, timeout, evidence=None, *, image=None):
    scratch.mkdir()
    if image is None:
        boot = scratch / "boot"
        build(boot, clang, console=True)
        image = boot / "invariant-os.img"
    language = ROOT / "language"
    main, helper = (scratch / f"linked-{name}.ivo" for name in ("main", "add"))
    assembler = [sys.executable, str(language / "assembler.py"), "--object"]
    for obj in (main, helper):
        source = language / "examples" / obj.with_suffix(".asm").name
        subprocess.run(assembler + [str(source), str(obj)], check=True)
    files = {}
    linker = [sys.executable, str(language / "linker.py"), "-o"]
    for name, modules in (("linked.ivx", (main, helper)), ("reverse.ivx", (helper, main))):
        binary = scratch / name
        subprocess.run(linker + [str(binary), *(str(obj) for obj in modules)], check=True)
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
            for name in files:
                enter(f"run {name}\r".encode("ascii"), expected=(b"Exit status 0x0049",))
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
        (evidence / "linked-ivx1.txt").write_bytes(transcript)
    print("PASS linked IVX1 call and return in both module orders (status 73)", flush=True)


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
    with TemporaryDirectory(prefix="invariant-linked-") as scratch:
        check_linked_console(qemu_configuration(args), Path(scratch) / "linked",
                             clang, args.timeout, args.evidence_dir)


if __name__ == "__main__":
    main()
