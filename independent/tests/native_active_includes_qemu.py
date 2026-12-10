"""Check that only active assembly lines resolve and expand includes."""

from dataclasses import replace
from pathlib import Path
import re
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import HEADER, clang_reference
from native_memory_qemu import assemble_in_guest, run_assembly_fixture
from run_qemu import ROOT

from language.assembler import AssemblyError, assemble_source
from language.include_pack import encode_include_pack


OUTPUT = "active.ivx"
RUN = f"run /notes/{OUTPUT}".encode("ascii")
OLD = RUN, exit_status(17)
READY = RUN, exit_status(73)
BODY = """start:
    mov edi,Selected
    mov eax,1
    int 0x80
    ud2
"""
DIRECT = HEADER + """.equ Choose,1
.if Choose
.include "declared.inc"
.endif
""" + BODY
DIRECT_MEMBER = b".equ Selected,73"
UNUSED_PACK = b"INVINC01"


def kernel_include_block():
    entry = (ROOT / "kernel/entry.s").read_text(encoding="ascii")
    start = entry.index('.if INVARIANT_CONSOLE\n.include "kernel/console.inc"\n')
    end = entry.index('\n.include "fs/root.inc"', start)
    return entry[start:end]


def inactive_source():
    return (HEADER + ".equ INVARIANT_CONSOLE,0\n.equ INVARIANT_DESKTOP,0\n"
            + kernel_include_block() + """
.if 0
.include "unavailable.inc"
.include "unavailable.inc" extra
.include "bad/../path.inc"
.include 123
.endif
.equ Selected,73
""" + BODY)


def packed_source():
    return HEADER + '.include "active/profile.inc"\n' + kernel_include_block() + """
.if ProfileValue == 70 && UserValue == 72
.include "active/result.inc"
.else
.error "selected members lost context"
.endif
""" + BODY


def pack_members():
    return {
        "/active/profile.inc": b".equ INVARIANT_CONSOLE,0\n.equ INVARIANT_DESKTOP,1\n.equ ProfileValue,70",
        "/kernel/desktop.inc": b""".ifdef ProfileValue
.equ KernelValue,ProfileValue + 1
.else
.error "profile constants were not visible"
.endif""",
        "/userland/desktop.inc": b""".if KernelValue == 71
.equ UserValue,KernelValue + 1
.else
.error "kernel member did not run"
.endif""",
        "/active/result.inc": b".equ Selected,UserValue + 1",
        "/kernel/console.inc": b'.include "kernel/console.inc"',
        "/userland/editor.inc": b'.include "unclosed',
    }


def shadow_oracle(source, clang, directory, members):
    directory.mkdir()

    def remap(text):
        # Clang's repository cwd contains real files with some of these names.
        return re.sub(
            r'(\.include[ \t]+")([^"\n]+)(")',
            lambda match: (match[1] + "oracle/" + match[2].lstrip("/") + match[3]
                           if "/" + match[2].lstrip("/") in members else match[0]),
            text,
        )

    for name, data in members.items():
        file = directory / "oracle" / name.lstrip("/")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(remap(data.decode("ascii")), encoding="ascii")
    return clang_reference(remap(source), clang, directory)


def ensure_rejected(source, reason, **binding):
    try:
        assemble_source(source, **binding)
    except AssemblyError as error:
        if reason not in str(error):
            raise
    else:
        raise RuntimeError(f"hosted assembler failed to reject {reason}")


def check_oracles(scratch, clang):
    inactive = inactive_source()
    direct_reference = shadow_oracle(DIRECT, clang, scratch / "direct-oracle",
                                     {"/declared.inc": DIRECT_MEMBER})
    inactive_reference = shadow_oracle(inactive, clang, scratch / "inactive-oracle", {})
    if not (assemble_source(inactive) == assemble_source(inactive, include_pack=UNUSED_PACK)
            == assemble_source(DIRECT, include_file=("declared.inc", DIRECT_MEMBER.decode("ascii")))
            == inactive_reference == direct_reference):
        raise RuntimeError("inactive/direct include images differ from Clang")
    ensure_rejected(DIRECT, "no source granted")
    ensure_rejected(DIRECT, "no source granted", include_file=("wrong.inc", DIRECT_MEMBER.decode("ascii")))

    main = packed_source()
    members = pack_members()
    pack = encode_include_pack(members)
    cycle = encode_include_pack(members | {
        "/active/profile.inc": members["/active/profile.inc"].replace(
            b"INVARIANT_CONSOLE,0\n.equ INVARIANT_DESKTOP,1",
            b"INVARIANT_CONSOLE,1\n.equ INVARIANT_DESKTOP,0",
        ),
    })
    missing = encode_include_pack({name: data for name, data in members.items()
                                   if name != "/userland/desktop.inc"})
    packed_reference = shadow_oracle(main, clang, scratch / "pack-oracle", members)
    if assemble_source(main, include_pack=pack) != packed_reference or packed_reference != direct_reference:
        raise RuntimeError("nested conditional includes differ from Clang")
    ensure_rejected(main, "include cycle", include_pack=cycle)
    ensure_rejected(main, "no source granted", include_pack=missing)
    return direct_reference, pack, cycle, missing


def with_aux(source, name, status=0):
    line, expected = assemble_in_guest(source, OUTPUT, status)
    return line + b" " + name.encode("ascii"), expected


def check_native_active_includes(configuration, scratch, image, clang, timeout, evidence, *, assembler=None):
    scratch.mkdir()
    reference, pack, cycle, missing = check_oracles(scratch, clang)
    if assembler is None:
        assembler = scratch / "assembler.ivx"
        subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(assembler),
                        "--clang", clang, "--with-include"], check=True, timeout=timeout)
    tools = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", Path(assembler).read_bytes()),
    )
    target = Entry(9, 2, EntryType.FILE, OUTPUT, OLD_EXECUTABLE)
    published = replace(target, data=reference)
    direct = tools + (
        Entry(4, 1, EntryType.FILE, "inactive.asm", inactive_source().encode("ascii")),
        Entry(5, 1, EntryType.FILE, "unused.pack", UNUSED_PACK),
        Entry(6, 1, EntryType.FILE, "direct.asm", DIRECT.encode("ascii")),
        Entry(7, 1, EntryType.FILE, "declared.inc", DIRECT_MEMBER),
        Entry(8, 1, EntryType.FILE, "wrong.inc", DIRECT_MEMBER),
    )
    direct_log = run_assembly_fixture(
        configuration, scratch / "direct", image, timeout, direct + (target,), direct + (published,), 4,
        [OLD, assemble_in_guest("direct.asm", OUTPUT, 1), OLD, with_aux("direct.asm", "wrong.inc", 1), OLD,
         assemble_in_guest("inactive.asm", OUTPUT), READY, with_aux("inactive.asm", "unused.pack"), READY,
         with_aux("direct.asm", "declared.inc"), READY, with_aux("direct.asm", "wrong.inc", 1), READY],
        [READY], version=5,
    )

    packed = tools + (
        Entry(4, 1, EntryType.FILE, "profile.asm", packed_source().encode("ascii")),
        Entry(5, 1, EntryType.FILE, "selection.pack", pack),
        Entry(6, 1, EntryType.FILE, "missing.pack", missing),
        Entry(7, 1, EntryType.FILE, "cycle.pack", cycle),
    )
    example = scratch / "pack"
    pack_log = run_assembly_fixture(
        configuration, example, image, timeout, packed + (target,), packed + (published,), 2,
        [OLD, with_aux("profile.asm", "missing.pack", 1), OLD, with_aux("profile.asm", "cycle.pack", 1), OLD,
         with_aux("profile.asm", "selection.pack"), READY, with_aux("profile.asm", "missing.pack", 1), READY,
         with_aux("profile.asm", "cycle.pack", 1), READY], [READY], version=5,
    )
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-assembler-active-includes.txt").write_bytes(direct_log + pack_log)
        (evidence / "native-assembler-active-includes.asm").write_text(packed_source(), encoding="ascii")
        (evidence / "native-assembler-active-includes.pack").write_bytes(pack)
        (evidence / "native-assembler-active-includes.ivx").write_bytes(reference)
        (evidence / "native-assembler-active-includes-seed.raw").write_bytes((example / "source.raw").read_bytes())
        (evidence / "native-assembler-active-includes-export.raw").write_bytes((example / "export.raw").read_bytes())
    print("PASS native assembler resolves only active includes, shares selected constants across files, "
          "and preserves rejected output through cold boot", flush=True)
