"""Verify the dense input bounds of the native V6 disk packager."""

from dataclasses import replace
from struct import pack
import subprocess
import sys

from build import pe32_plus
from directory_volume import Snapshot as TypedSnapshot, create_volume
from disk import write_disk
from install_media import PAYLOAD_HEADER, encode_install_payload
from native_ivko_qemu import NOTE_DIRECTORY, PRIOR, file, run, v6_session
from run_qemu import ROOT
from volume_v6 import Snapshot


TARGET = "/notes/INSTALL.BIN"
PAGE_TARGET = "/notes/page.bin"
EFI_LIMIT = 4096
KERNEL_LIMIT = 18 * 1024
PAGE_KERNEL_BYTES = 16 * 1024
MAX_RECORDS = 61
MAX_PAYLOAD_BYTES = 31744


def dense_kernel(size, *, entry=16):
    return pack("<4sIII", b"IVK1", 1, size, entry) + bytes([0x90]) * (size - 16)


def reference_payload(path, efi, kernel):
    empty_root = create_volume(TypedSnapshot((), 2, version=5))
    write_disk(path, efi, kernel, volume=empty_root)
    return encode_install_payload(path)


def check_native_disk_v6(configuration, scratch, console, clang, timeout, evidence):
    scratch.mkdir()
    tool = scratch / "native-disk.ivx"
    subprocess.run([sys.executable, ROOT / "tools/build_native_disk.py",
                    tool, "--clang", clang], check=True, timeout=timeout)

    efi = pe32_plus(bytes([0x90]) * (EFI_LIMIT - 1024))
    kernel = dense_kernel(KERNEL_LIMIT)
    page_kernel = dense_kernel(PAGE_KERNEL_BYTES)
    payload = reference_payload(scratch / "reference.raw", efi, kernel)
    page_payload = reference_payload(scratch / "page-reference.raw", efi, page_kernel)
    _, _, count, _, _ = PAYLOAD_HEADER.unpack_from(payload)
    if len(efi) != EFI_LIMIT or count != MAX_RECORDS or len(payload) != MAX_PAYLOAD_BYTES:
        raise RuntimeError("the disk packager fixture did not fill the maximum dense payload")

    invalid_kernels = {
        "large.krn": dense_kernel(KERNEL_LIMIT + 1),
        "bad-entry.krn": dense_kernel(KERNEL_LIMIT, entry=KERNEL_LIMIT),
        "bad-magic.krn": b"BAD!" + kernel[4:],
        "short-header.krn": kernel[:15],
        "short-body.krn": kernel[:-1],
        "trailing.krn": page_kernel + b"x",
    }
    files = {
        "native-disk.ivx": tool.read_bytes(),
        "max.efi": efi,
        "large.efi": pe32_plus(bytes([0x90]) * (EFI_LIMIT - 1024 + 1)),
        "max.krn": kernel,
        "page.krn": page_kernel,
        **invalid_kernels,
    }
    inputs = (NOTE_DIRECTORY, *(file(index, name, data) for index, (name, data) in enumerate(files.items(), 3)))
    target = file(len(inputs) + 2, "INSTALL.BIN", PRIOR, parent=2)
    page_target = file(target.object_id + 1, "page.bin", PRIOR, parent=2)
    chain = scratch / "bounds"
    saved, transcript = v6_session(configuration, chain, console, inputs + (target, page_target), [
        run("native-disk", "max.efi", PAGE_TARGET, "page.krn"),
        run("native-disk", "max.efi", TARGET, "max.krn"),
        run("native-disk", "large.efi", TARGET, "max.krn", status=1),
        *(run("native-disk", "max.efi", TARGET, name, status=1) for name in invalid_kernels),
        (b"run native-disk.ivx /notes/INSTALL.BIN /notes/INSTALL.BIN max.krn", b"Cannot run file"),
        (b"run native-disk.ivx max.efi /notes/INSTALL.BIN /notes/INSTALL.BIN", b"Cannot run file"),
    ], 3, timeout)
    expected = inputs + (replace(target, data=payload), replace(page_target, data=page_payload))
    if saved != Snapshot(expected, page_target.object_id + 1):
        raise RuntimeError("a dense V6 payload or unrelated file changed unexpectedly")

    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "native-disk-v6-max.bin").write_bytes(payload)
        (evidence / "native-disk-v6-max-seed.raw").write_bytes((chain / "source.raw").read_bytes())
        (evidence / "native-disk-v6-max-export.raw").write_bytes((chain / "export.raw").read_bytes())
        (evidence / "native-disk-v6-max.txt").write_bytes(transcript)
    print("PASS native V6 disk packer publishes exact 4 KiB EFI and 18 KiB kernel payload and preserves rejections",
          flush=True)
