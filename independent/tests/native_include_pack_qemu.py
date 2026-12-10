"""Expand multiple scoped source members through an include pack in the guest."""

from dataclasses import replace
import struct
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import HEADER, clang_reference
from native_memory_qemu import run_assembly_fixture
from run_qemu import ROOT

from language.assembler import AssemblyError, assemble_source
from language.include_pack import encode_include_pack


OUTPUT = "/notes/packed.ivx"
MAIN = HEADER + """start:
    call .Lcalculate
    .include "pack/bonus.inc"
    mov eax,1
    int 0x80
    ud2
.include "pack/logic.inc"
.include "pack/finish.inc"
"""
LOGIC = """.include "/pack/abi.inc"
.equ PackStatus, IMAGE_HEADER + CTX_ROOT - IMAGE_VERSION
.Lcalculate:
    mov edi,PackStatus
    .include "pack/bonus.inc"
    call .Lfinish
    ret"""
RUN = f"run {OUTPUT}".encode("ascii")
OLD = RUN, exit_status(17)
READY = RUN, exit_status(73)


def include_members():
    return {
        "/pack/abi.inc": (ROOT / "boot/abi.inc").read_bytes(),
        "/pack/finish.inc": b".Lfinish: ret",
        "/pack/logic.inc": LOGIC.encode("ascii"),
        "/pack/bonus.inc": b"    add edi,1",
    }


def pack_reference(scratch, clang, members):
    for path, data in members.items():
        source = scratch / path.lstrip("/")
        source.parent.mkdir(exist_ok=True)
        # Keep the fixture's logical include names, relative to Clang's scratch root.
        source.write_bytes(data.replace(b'.include "/pack/', b'.include "pack/'))
    return clang_reference(MAIN, clang, scratch)


def include_command(pack, status=0):
    line = f"run assembler.ivx packed.asm {OUTPUT}"
    return (line if pack is None else f"{line} {pack}").encode("ascii"), exit_status(status)


def expect_host_rejection(pack):
    try:
        assemble_source(MAIN, include_pack=pack)
    except AssemblyError:
        return
    raise RuntimeError("hosted assembler accepted a rejected include pack")


def check_native_include_pack(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    members = include_members()
    valid = encode_include_pack(members)
    reference = pack_reference(scratch, clang, members)
    if assemble_source(MAIN, include_pack=valid) != reference:
        raise RuntimeError("hosted pack expansion differs from Clang")
    expect_host_rejection(None)

    binary = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(binary),
                    "--clang", clang, "--with-include"], check=True, timeout=timeout)
    files = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", binary.read_bytes()),
        Entry(4, 1, EntryType.FILE, "packed.asm", MAIN.encode("ascii")),
    )
    output = Entry(9, 2, EntryType.FILE, "packed.ivx", OLD_EXECUTABLE)
    published = replace(output, data=reference)
    missing = encode_include_pack({name: body for name, body in members.items() if name != "/pack/abi.inc"})
    expect_host_rejection(missing)
    inputs = files + (
        Entry(5, 1, EntryType.FILE, "includes.pack", valid),
        Entry(6, 1, EntryType.FILE, "missing.pack", missing),
        Entry(7, 1, EntryType.DIRECTORY, "pack"),
        Entry(8, 7, EntryType.FILE, "abi.inc", members["/pack/abi.inc"]),
    )
    positive = scratch / "pack-expansion"
    positive_log = run_assembly_fixture(
        configuration, positive, image, timeout, inputs + (output,), inputs + (published,), 2,
        [OLD, include_command(None, 1), OLD, include_command("missing.pack", 1), OLD,
         include_command("includes.pack"), READY, include_command("missing.pack", 1), READY],
        [READY], version=5,
    )

    bad_header = bytearray(valid)
    struct.pack_into("<H", bad_header, 10, 1)  # Reserved header field.
    bad_table = bytearray(valid)
    first_offset, = struct.unpack_from("<H", bad_table, 16)
    struct.pack_into("<H", bad_table, 16, first_offset + 1)  # Break contiguous record coverage.
    cycle = members | {"/pack/abi.inc": b'.include "pack/logic.inc"'}
    chain = members | {"/pack/logic.inc": b'.include "pack/chain0.inc"'}
    for level in range(8):
        body = f'.include "pack/chain{level + 1}.inc"' if level < 7 else LOGIC
        chain[f"/pack/chain{level}.inc"] = body.encode("ascii")
    malformed = {
        "bad-header.pack": bytes(bad_header),
        "bad-table.pack": bytes(bad_table),
        "cycle.pack": encode_include_pack(cycle),
        "depth.pack": encode_include_pack(chain),
    }
    for bad_pack in malformed.values():
        expect_host_rejection(bad_pack)
    bad_inputs = files + tuple(Entry(number, 1, EntryType.FILE, name, contents)
                               for number, (name, contents) in enumerate(malformed.items(), 5)) + (output,)
    invalid_log = run_assembly_fixture(
        configuration, scratch / "invalid-packs", image, timeout, bad_inputs, bad_inputs, 1,
        [OLD, *(action for name in malformed for action in (include_command(name, 1), OLD))],
        [OLD], version=5,
    )
    if evidence:
        (evidence / "native-assembler-include-pack.txt").write_bytes(positive_log + invalid_log)
        (evidence / "native-assembler-include-pack.asm").write_text(MAIN, encoding="ascii")
        (evidence / "native-assembler-include-pack.pack").write_bytes(valid)
        (evidence / "native-assembler-include-pack.ivx").write_bytes(reference)
        (evidence / "native-assembler-include-pack-seed.raw").write_bytes((positive / "source.raw").read_bytes())
        (evidence / "native-assembler-include-pack-export.raw").write_bytes((positive / "export.raw").read_bytes())
    print("PASS native include packs expand nested and repeated members, match Clang, reject invalid packs, "
          "and run after cold boot", flush=True)
