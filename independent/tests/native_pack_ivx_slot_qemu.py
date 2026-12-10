"""Verify the bounded native IVX1 include-slot writer in QEMU."""

from dataclasses import replace
from struct import pack_into
import subprocess
import sys

from language.compiler import compile_source
from language.include_pack import MEMBER_LIMIT, PACK_LIMIT, encode_include_pack
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from run_qemu import ROOT
from volume_v6 import Snapshot


def check_native_pack_ivx_slot(configuration, scratch, console, clang, timeout, evidence):
    scratch.mkdir()
    tool_path = scratch / "pack-slot.ivx"
    subprocess.run([sys.executable, ROOT / "tools/build_native_pack_ivx_slot.py",
                    tool_path, "--clang", clang], check=True, timeout=timeout)

    source = (ROOT / "userland/status.iv").read_text(encoding="ascii")
    status = compile_source(source)
    long_path = "/" + "/".join(("m" * 31,) * 8)
    members = {
        "/a.bin": b"",
        "/b.bin": b"",
        "/status.ivx": b"",
        "/z.bin": b"unchanged tail",
        long_path: b"long path",
        **{f"/data-{index:02}.bin": bytes([index]) for index in range(MEMBER_LIMIT - 5)},
    }
    padding = PACK_LIMIT - len(encode_include_pack(members)) - len(status)
    members["/b.bin"] = b"b" * padding
    exact_seed = encode_include_pack(members)
    expected = encode_include_pack({**members, "/status.ivx": status})
    if len(expected) != PACK_LIMIT:
        raise RuntimeError("the IVX slot fixture does not reach the exact pack limit")

    canonical = encode_include_pack({"/a.bin": b"", "/b.bin": b"", "/status.ivx": b""})
    count = bytearray(canonical)
    pack_into("<H", count, 8, MEMBER_LIMIT + 1)
    invalid = {
        "oversized.pack": encode_include_pack({**members, "/b.bin": members["/b.bin"] + b"b"}),
        "reversed.pack": canonical.replace(b"/a.bin", b"/z.bin").replace(b"/b.bin", b"/a.bin"),
        "duplicate.pack": canonical.replace(b"/b.bin", b"/a.bin"),
        "traversal.pack": canonical.replace(b"/a.bin", b"/../xx"),
        "count.pack": bytes(count),
    }
    inputs = (
        NOTE_DIRECTORY, file(3, "pack-slot.ivx", tool_path.read_bytes()),
        file(4, "exact.pack", exact_seed), file(5, "status.ivx", status, parent=2),
        *(file(index, name, data) for index, (name, data) in enumerate(invalid.items(), 6)),
    )
    target = file(6 + len(invalid), "packed.inc", PRIOR, parent=2)
    path = "/notes/packed.inc"
    ivx = "/notes/status.ivx"
    chain = scratch / "bounds"
    snapshot, transcript = v6_session(configuration, chain, console, inputs + (target,), [
        run("pack-slot", "exact.pack", path, ivx),
        *(run("pack-slot", name, path, ivx, status=1) for name in invalid),
    ], 2, timeout)
    if snapshot != Snapshot(inputs + (replace(target, data=expected),), target.object_id + 1):
        raise RuntimeError("the exact-limit pack or unrelated V6 data changed unexpectedly")
    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-pack-ivx-slot-bounds.txt").write_bytes(transcript)
        (evidence / "native-pack-ivx-slot-bounds-seed.raw").write_bytes((chain / "source.raw").read_bytes())
        (evidence / "native-pack-ivx-slot-bounds-export.raw").write_bytes((chain / "export.raw").read_bytes())
        (evidence / "native-pack-ivx-slot-max.pack").write_bytes(expected)
    print("PASS native IVX slot packs exact 16 KiB and rejects invalid directory bounds and paths", flush=True)
