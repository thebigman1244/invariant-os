"""Assemble and link two modules inside the guest, then reboot the export."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import EXPANDED_SLOT_SIZE, Entry, EntryType, Snapshot, create_volume, recover_volume
from installed_qemu import installed_session
from language.assembler import assemble_object
from language.linker import link_objects
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


def check_native_linker(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    tools = {}
    for name in ("assembler", "linker"):
        binary = scratch / f"{name}.ivx"
        subprocess.run([sys.executable, str(ROOT / f"tools/build_native_{name}.py"), str(binary),
                        "--clang", clang], check=True, timeout=timeout)
        tools[name] = binary.read_bytes()

    examples = ROOT / "language/examples"
    main_source = (examples / "linked-main.asm").read_bytes()
    add_source = (examples / "linked-add.asm").read_bytes()
    main_object = assemble_object(main_source.decode("ascii"))
    add_object = assemble_object(add_source.decode("ascii"))
    unrelated = assemble_object(".global unrelated\nunrelated: ret\n")
    forward = link_objects((main_object, add_object))
    reverse = link_objects((add_object, main_object))

    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", tools["assembler"]),
        Entry(4, 1, EntryType.FILE, "linker.ivx", tools["linker"]),
        Entry(5, 1, EntryType.FILE, "main.asm", b".object\n" + main_source),
        Entry(6, 1, EntryType.FILE, "add.asm", b".object\n" + add_source),
    )
    main_slot = Entry(7, 2, EntryType.FILE, "main.ivo", main_object[:-1])
    add_slot = Entry(8, 2, EntryType.FILE, "add.ivo", unrelated)
    result = Entry(9, 2, EntryType.FILE, "result.ivx", OLD_EXECUTABLE)
    initial = create_volume(Snapshot(inputs + (main_slot, add_slot, result), 10, expanded=True),
                            expanded=True)
    source = scratch / "link-source.raw"
    source.write_bytes(initial)
    exported = scratch / "link-export.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables),
                "--image", str(image), "--volume", str(source), "--export-volume", str(exported)]

    run = b"run /notes/result.ivx"
    linker = b"run linker.ivx /notes/main.ivo /notes/result.ivx"
    link = linker + b" /notes/add.ivo"
    reversed_link = b"run linker.ivx /notes/add.ivo /notes/result.ivx /notes/main.ivo"
    warm_log = installed_session(launcher, [
        (b"grant /notes", b"Write scope: /notes"),
        (run, exit_status(17)),
        (linker, exit_status(2)),
        (linker + b" /notes/missing.ivo", b"Cannot run file"),
        (link + b" extra", b"Usage: run <program> [<source> [<output> [<aux-source>]]]"),
        (link, exit_status(1)),
        (run, exit_status(17)),
        (b"run assembler.ivx main.asm /notes/main.ivo", exit_status(0)),
        (link, exit_status(1)),
        (run, exit_status(17)),
        (b"run assembler.ivx add.asm /notes/add.ivo", exit_status(0)),
        (link, exit_status(0)),
        (run, exit_status(73)),
        (reversed_link, exit_status(0)),
        (run, exit_status(73)),
    ], timeout)

    saved = exported.read_bytes()
    if source.read_bytes() != initial:
        raise RuntimeError("native linking export changed its input volume")
    assembled = inputs + (replace(main_slot, data=main_object), replace(add_slot, data=add_object))

    def require_generation(volume, generation, linked):
        slot, snapshot = recover_volume(volume)
        expected = Snapshot(assembled + (replace(result, data=linked),), 10, expanded=True)
        if slot.generation != generation or snapshot != expected:
            raise RuntimeError(f"native linking generation {generation} disagreed with hosted object or IVX1 bytes")
        return slot

    active = require_generation(saved, 5, reverse)
    older = bytearray(saved)
    footer = active.offset + EXPANDED_SLOT_SIZE
    older[footer:footer + 8] = bytes(8)
    require_generation(older, 4, forward)

    cold = scratch / "cold"
    cold.mkdir()
    args = command(configuration, image, cold, data_fixture=saved,
                   data_readonly=True, no_vga=True, export_volume=True)
    cold_log = installed_session(args, [(run, exit_status(73))], timeout, status=EXPORT_EXIT_STATUS)
    if (cold / "data.raw").read_bytes() != saved:
        raise RuntimeError("native link cold boot changed the exported volume")
    if evidence:
        (evidence / "native-linker.txt").write_bytes(warm_log + cold_log)
    print("PASS guest assembly and linking match hosted bytes in both orders, preserve output on rejection, "
          "and run after cold boot", flush=True)
