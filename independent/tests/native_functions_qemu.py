"""Compile and run typed functions inside the Invariant OS guest."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from language.compiler import compile_source
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


TYPED = """fn choose i64 i64 bool -> i64 {
    let use_left let right let left
    get use_left if { get left } else { get right }
    return
}
fn make_status i64 -> status { to_status return }
fn keep_status status -> status { let output_write get output_write return }
fn positive i64 -> bool { -1 gt return }
fn next i64 -> i64 { let input_read get input_read call step add return }
fn step -> i64 { 1 return }
fn fallback -> i64 { 29 return }
fn truth bool -> bool { return }
task status {
    0 var index
    58 var total
    while { get index 6 lt call truth } do {
        get index call positive if {
            get total get index add set total
        } else {
            1 set total
        }
        get index call next set index
    }
    get total call fallback get index 6 eq call choose call make_status call keep_status exit
}
"""

BAD_RETURN = "fn wrong -> status { 7 return } task status { call wrong exit }"
BAD_EXIT = "fn wrong -> status { 7 to_status exit } task status { call wrong exit }"
BAD_TYPES = """fn select bool i64 -> i64 { let number let flag get number return }
task status { 73 1 1 eq call select to_status exit }
"""
DIRECT_CYCLE = """fn forever -> i64 { 1 1 eq if { 73 } else { call forever } return }
task status { 73 to_status exit }
"""
INDIRECT_CYCLE = """fn left -> i64 { call right return }
fn right -> i64 { call left return }
task status { 73 to_status exit }
"""


def stack_graph(retained):
    parameters = "i64 " * 32
    routines = [f"fn f{index} {parameters}-> i64 {{ call f{index + 1} return }}\n" for index in range(13)]
    routines.append(f"fn f13 {parameters}-> i64 {{ {'add ' * 31}return }}\n")
    routines.append("task status { " + "1 " * (32 + retained) + "call f0 " + "add " * retained
                    + "to_status exit }\n")
    return "".join(routines)


def routine_count(count):
    source = "".join(f"fn f{index} -> i64 {{ 0 return }}\n" for index in range(count - 2))
    name = f"f{count - 2}"
    # The launch handle must be preserved even though only the last function uses it.
    return source + f"""fn {name} -> i64 {{
    0 0 1 input_read 1 eq if {{ 0 load8 102 eq if {{ 73 }} else {{ 1 }} }} else {{ 2 }}
    return
}}
task status {{ call {name} to_status exit }}
"""


def compile_in_guest(name, status=0):
    return f"run compiler.ivx {name} /notes/output.ivx".encode("ascii"), exit_status(status)


def check_native_functions(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    tool = scratch / "compiler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_compiler.py"), str(tool),
                    "--clang", clang], check=True, timeout=timeout)
    common = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "compiler.ivx", tool.read_bytes()),
    )
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables), "--image", str(image)]

    def run_fixture(name, sources, commands, published):
        directory = scratch / name
        directory.mkdir()
        inputs = common + tuple(Entry(number, 1, EntryType.FILE, filename, source.encode("ascii"))
                                for number, (filename, source) in enumerate(sources.items(), 4))
        output = Entry(4 + len(sources), 2, EntryType.FILE, "output.ivx", OLD_EXECUTABLE)
        next_id = output.object_id + 1
        original = create_volume(Snapshot(inputs + (output,), next_id, expanded=True), expanded=True)
        source_path = directory / "source.raw"
        source_path.write_bytes(original)
        export_path = directory / "export.raw"
        arguments = launcher + ["--volume", str(source_path), "--export-volume", str(export_path)]
        log = installed_session(arguments, [(b"grant /notes", b"Write scope: /notes"), *commands], timeout)
        exported = export_path.read_bytes()
        if source_path.read_bytes() != original:
            raise RuntimeError(f"{name} export changed its input image")

        current = bytearray(exported)
        for generation, filename in reversed(tuple(enumerate(published, 2))):
            slot, snapshot = recover_volume(current)
            hosted = compile_source(sources[filename])
            expected = Snapshot(inputs + (replace(output, data=hosted),), next_id, expanded=True)
            if slot.generation != generation or snapshot != expected:
                raise RuntimeError(f"{name} generation {generation} did not match hosted IVX1 for {filename}")
            footer = slot.offset + EXPANDED_SLOT_SIZE
            current[footer:footer + 8] = bytes(8)
        return log, exported

    run = b"run /notes/output.ivx"
    stack_sources = {
        "typed.iv": TYPED,
        "stack-full.iv": stack_graph(4),
        "stack-over.iv": stack_graph(5),
        "bad-return.iv": BAD_RETURN,
        "bad-exit.iv": BAD_EXIT,
    }
    stack_log, saved = run_fixture("typed-and-stack", stack_sources, [
        (run, exit_status(17)),
        compile_in_guest("bad-return.iv", 1),
        compile_in_guest("bad-exit.iv", 1),
        (run, exit_status(17)),
        compile_in_guest("typed.iv"),
        (run, exit_status(73)),
        compile_in_guest("stack-full.iv"),
        (run, exit_status(36)),
        compile_in_guest("stack-over.iv", 1),
        (run, exit_status(36)),
    ], ("typed.iv", "stack-full.iv"))

    validation_sources = {
        "routine-limit.iv": routine_count(64),
        "too-many.iv": routine_count(65),
        "bad-types.iv": BAD_TYPES,
        "direct-cycle.iv": DIRECT_CYCLE,
        "indirect-cycle.iv": INDIRECT_CYCLE,
    }
    read_input = (run + b" routine-limit.iv", exit_status(73))
    validation_log, _ = run_fixture("function-validation", validation_sources, [
        compile_in_guest("routine-limit.iv"),
        (run, exit_status(2)),
        read_input,
        *(compile_in_guest(name, 1) for name in validation_sources if name != "routine-limit.iv"),
        read_input,
    ], ("routine-limit.iv",))

    cold = scratch / "cold"
    cold.mkdir()
    args = command(configuration, image, cold, data_fixture=saved,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold_log = installed_session(args, [(run, exit_status(36))], timeout, status=EXPORT_EXIT_STATUS)
    if (cold / "data.raw").read_bytes() != saved:
        raise RuntimeError("native functions cold boot changed the exported volume")
    if evidence:
        (evidence / "native-compiler-functions.txt").write_bytes(stack_log + validation_log + cold_log)
    print("PASS guest typed functions match hosted IVX1, enforce the exact stack and routine limits, "
          "preserve output on invalid calls, and run after cold boot", flush=True)
