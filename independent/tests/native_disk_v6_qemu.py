"""Verify the dense input bounds of the native V6 disk packager."""

from dataclasses import replace
from struct import pack
import subprocess
import sys

from build import pe32_plus
from directory_volume import Snapshot as TypedSnapshot, create_volume
from disk import write_disk
from install_media import PAYLOAD_HEADER, PAYLOAD_RECORD, encode_install_payload
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from run_qemu import ROOT
from volume_v6 import Snapshot


TARGET = "/notes/INSTALL.BIN"
EFI_LIMIT = 4096
KERNEL_LIMIT = 8192
FILE_RECORDS = 24
FIXED_RECORDS = 17


def dense_kernel(size, *, entry=16):
    return pack("<4sIII", b"IVK1", 1, size, entry) + bytes([0x90]) * (size - 16)


def check_native_disk_v6(configuration, scratch, console, clang, timeout, evidence):
    scratch.mkdir()
    tool = scratch / "native-disk.ivx"
    subprocess.run([sys.executable, ROOT / "tools/build_native_disk.py",
                    tool, "--clang", clang], check=True, timeout=timeout)

    efi = pe32_plus(bytes([0x90]) * (EFI_LIMIT - 1024))
    kernel = dense_kernel(KERNEL_LIMIT)
    expected_disk = scratch / "reference.raw"
    empty_root = create_volume(TypedSnapshot((), 2, version=5))
    write_disk(expected_disk, efi, kernel, volume=empty_root)
    payload = encode_install_payload(expected_disk)
    _, _, count, _, _ = PAYLOAD_HEADER.unpack_from(payload)
    if (len(efi) != EFI_LIMIT or count != FIXED_RECORDS + FILE_RECORDS
            or len(payload) != PAYLOAD_HEADER.size + count * PAYLOAD_RECORD.size):
        raise RuntimeError("the disk packager fixture did not fill the maximum dense payload")

    inputs = (
        NOTE_DIRECTORY, file(3, "native-disk.ivx", tool.read_bytes()),
        file(4, "max.efi", efi), file(5, "max.krn", kernel),
        file(6, "large.efi", pe32_plus(bytes([0x90]) * (EFI_LIMIT - 1024 + 1))),
        file(7, "large.krn", dense_kernel(KERNEL_LIMIT + 1)),
        file(8, "bad-entry.krn", dense_kernel(KERNEL_LIMIT, entry=KERNEL_LIMIT)),
    )
    target = file(9, "INSTALL.BIN", PRIOR, parent=2)
    chain = scratch / "bounds"
    saved, transcript = v6_session(configuration, chain, console, inputs + (target,), [
        run("native-disk", "max.efi", TARGET, "max.krn"),
        run("native-disk", "large.efi", TARGET, "max.krn", status=1),
        run("native-disk", "max.efi", TARGET, "large.krn", status=1),
        run("native-disk", "max.efi", TARGET, "bad-entry.krn", status=1),
        (b"run native-disk.ivx /notes/INSTALL.BIN /notes/INSTALL.BIN max.krn", b"Cannot run file"),
        (b"run native-disk.ivx max.efi /notes/INSTALL.BIN /notes/INSTALL.BIN", b"Cannot run file"),
    ], 2, timeout)
    if saved != Snapshot(inputs + (replace(target, data=payload),), 10):
        raise RuntimeError("the dense V6 payload or unrelated files changed unexpectedly")

    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-disk-v6-max.bin").write_bytes(payload)
        (evidence / "native-disk-v6-max-seed.raw").write_bytes((chain / "source.raw").read_bytes())
        (evidence / "native-disk-v6-max-export.raw").write_bytes((chain / "export.raw").read_bytes())
        (evidence / "native-disk-v6-max.txt").write_bytes(transcript)
    print("PASS native V6 disk packer publishes exact 4 KiB EFI and 8 KiB kernel payload and preserves rejections",
          flush=True)
