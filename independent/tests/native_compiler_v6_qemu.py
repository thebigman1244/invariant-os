"""Compile an exact one-page IVX1 into the guest's detached V6 volume."""

from dataclasses import replace
import subprocess
import sys

from language.compiler import compile_source
from native_assembler_qemu import exit_status
from native_compiler_qemu import page_sized_loop
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from run_qemu import ROOT
from volume_v6 import Snapshot


def check_native_compiler_v6(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    compiler = scratch / "compiler.ivx"
    subprocess.run([sys.executable, ROOT / "tools/build_native_compiler.py", compiler, "--clang", clang],
                   check=True, timeout=timeout)
    tool = compiler.read_bytes()
    source = page_sized_loop()
    program = compile_source(source.decode("ascii"))
    if len(source) != 4096 or len(program) != 4096:
        raise RuntimeError("V6 compiler fixture does not reach both exact page limits")
    entries = (
        NOTE_DIRECTORY,
        file(3, "compiler.ivx", tool),
        file(4, "exact.iv", source),
        file(5, "oversized-source.iv", source + b" "),
        file(6, "oversized-result.iv", page_sized_loop(overflow=True)),
    )
    target = file(7, "program.ivx", PRIOR, parent=2)
    output = "/notes/program.ivx"
    launch = b"run /notes/program.ivx", exit_status(83)
    chain = scratch / "chain"
    saved, trace = v6_session(configuration, chain, image, entries + (target,), [
        run("compiler", "exact.iv", output),
        launch,
        run("compiler", "oversized-source.iv", output, status=1),
        run("compiler", "oversized-result.iv", output, status=1),
        launch,
    ], 2, timeout)
    if saved != Snapshot(entries + (replace(target, data=program),), 8):
        raise RuntimeError("V6 compiler changed a previous result or another file")
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-compiler-v6.ivx").write_bytes(tool)
        (evidence / "native-compiler-v6.txt").write_bytes(trace)
        (evidence / "native-compiler-v6-program.ivx").write_bytes(program)
        (evidence / "native-compiler-v6-seed.raw").write_bytes((chain / "source.raw").read_bytes())
        (evidence / "native-compiler-v6-export.raw").write_bytes((chain / "export.raw").read_bytes())
    print("PASS native compiler publishes and runs an exact 4096-byte IVX1 on V6 and preserves it on rejection",
          flush=True)
