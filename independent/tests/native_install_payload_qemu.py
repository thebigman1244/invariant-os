"""Install the exact sparse payload built from the guest's EFI and IVK1 files."""

from dataclasses import replace
import shutil
import struct
import subprocess
import sys

from build import assemble, pe32_plus
from directory_volume import Entry, EntryType, Snapshot, create_volume, recover_volume
from disk import installed_gpt_geometry, open_regular_image, read_installed_volume, write_disk
from install_media import INSTALL_NAME, PAYLOAD_HEADER, encode_install_payload
from native_assembler_qemu import exit_status
from native_boot_qemu import HANDOFF_BAD, HANDOFF_OK, guest_file
from native_install import INSTALL_REJECTED_STATUS, create_install_target, installer_command
from native_install_qemu import COMPLETE, PAYLOAD_ERROR
from native_memory_qemu import run_assembly_fixture
from native_raw_loader_qemu import BOOT_FAILURES
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command


OUTPUT = "/notes/INSTALL.BIN"
PREVIOUS = b"Previous install payload.\n"
STEM = "native-install-payload"


def native_boot_artifacts(directory):
    _, chain = recover_volume((directory / "chain/export.raw").read_bytes())
    _, handoff = recover_volume((directory / "handoff/export.raw").read_bytes())
    return chain.lookup("/notes/BOOTX64.EFI").data, handoff.lookup("/notes/KERNEL.BIN").data


def package_command(efi, kernel=None, *, output=True, status=0):
    args = f"run native-disk.ivx {efi}"
    if output:
        args += f" {OUTPUT}"
    if kernel is not None:
        args += f" {kernel}"
    return args.encode("ascii"), exit_status(status)


def packaged_artifact(configuration, scratch, console, efi, kernel, packer, empty, timeout):
    reference = scratch / "reference.raw"
    write_disk(reference, efi, kernel, volume=empty)
    expected = encode_install_payload(reference)
    files = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        guest_file(3, "native-disk.ivx", packer),
        guest_file(4, "BOOTX64.EFI", efi),
        guest_file(5, "KERNEL.BIN", kernel),
        guest_file(6, "oversize.bin", kernel.ljust(4097, b"\0")),
        guest_file(7, "truncated.bin", b"IVK1" + bytes(12)),
        guest_file(8, "bad.efi", b"NZ" + efi[2:]),
    )
    target = guest_file(9, "INSTALL.BIN", PREVIOUS, parent=2)
    example = scratch / "package"
    prior = (f"cat {OUTPUT}".encode("ascii"), PREVIOUS)
    trace = run_assembly_fixture(
        configuration, example, console, timeout, files + (target,), files + (replace(target, data=expected),), 2,
        [prior, package_command("BOOTX64.EFI", output=False, status=2), prior,
         package_command("BOOTX64.EFI", status=2), prior,
         package_command("BOOTX64.EFI", "KERNEL.BIN"),
         package_command("BOOTX64.EFI", "oversize.bin", status=1),
         package_command("BOOTX64.EFI", "truncated.bin", status=1),
         package_command("bad.efi", "KERNEL.BIN", status=1)],
        [(b"ls /notes", b"INSTALL.BIN")], version=5,
    )
    export = example / "export.raw"
    _, saved = recover_volume(export.read_bytes())
    return reference, example / "source.raw", export, saved.lookup(OUTPUT).data, trace


def package_record_limits(configuration, scratch, console, efi, kernel, packer, empty, timeout):
    dense = bytearray(kernel.ljust(4096, b"\x90"))
    struct.pack_into("<I", dense, 8, len(dense))
    oversized_efi = pe32_plus(b"\x90" * (len(efi) - 1024 + 1))
    reference = scratch / "record-bound.raw"
    write_disk(reference, efi, bytes(dense), volume=empty)
    expected = encode_install_payload(reference)
    _, _, count, _, _ = PAYLOAD_HEADER.unpack_from(expected)
    if (len(efi) != 6 * 512 or len(dense) != 8 * 512 or len(oversized_efi) != 7 * 512 or count != 31):
        raise RuntimeError("installer fixture did not reach the 14-sector file bound and 31-record output")
    inputs = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        guest_file(3, "native-disk.ivx", packer),
        guest_file(4, "BOOTX64.EFI", efi),
        guest_file(5, "dense.bin", bytes(dense)),
        guest_file(6, "too-many-sectors.efi", oversized_efi),
    )
    target = guest_file(9, "INSTALL.BIN", PREVIOUS, parent=2)
    prior = (f"cat {OUTPUT}".encode("ascii"), PREVIOUS)
    reject = package_command("too-many-sectors.efi", "dense.bin", status=1)
    return run_assembly_fixture(
        configuration, scratch / "record-limits", console, timeout, inputs + (target,),
        inputs + (replace(target, data=expected),), 2,
        [reject, prior, package_command("BOOTX64.EFI", "dense.bin"), reject], [], version=5,
    )


def install_and_cold_boot(configuration, scratch, export, reference, empty, clang, timeout):
    qemu, firmware, variables = configuration
    target = scratch / "installed.raw"
    install = subprocess.run(
        [sys.executable, str(ROOT / "tools/native_install.py"), "--payload-volume", str(export), OUTPUT,
         str(target), "--clang", clang, "--timeout", str(timeout),
         "--qemu", str(qemu), "--firmware-code", str(firmware), "--firmware-vars", str(variables)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout + 10,
    )
    if install.returncode or COMPLETE not in install.stdout:
        raise RuntimeError(f"CLI did not install the guest-exported payload: {install.stdout!r}")
    installed = target.read_bytes()
    if installed != reference.read_bytes() or read_installed_volume(target) != empty:
        raise RuntimeError("installed target differs from the independent disk layout or empty V5 root")
    with open_regular_image(target) as image:
        if installed_gpt_geometry(image) != (2, len(empty)):
            raise RuntimeError("installed target did not contain both expected V5 GPT copies")

    cold = scratch / "cold-boot"
    cold.mkdir()
    boot = subprocess.run(
        command(configuration, target, cold, no_vga=True, installed_disk=True, data_readonly=True),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
    )
    if boot.returncode != EXPORT_EXIT_STATUS or any(marker in boot.stdout for marker in (*BOOT_FAILURES, HANDOFF_BAD)):
        raise RuntimeError(f"cold boot of installed guest artifacts failed: {boot.stdout!r}")
    cursor = 0
    for marker in (b"INV loader: UEFI x86-64 entry", b"INV loader: KERNEL.BIN validated", HANDOFF_OK):
        position = boot.stdout.find(marker, cursor)
        if position < 0:
            raise RuntimeError(f"cold boot did not reach {marker!r}: {boot.stdout!r}")
        cursor = position + len(marker)
    if target.read_bytes() != installed:
        raise RuntimeError("read-only cold boot changed installed bytes")
    return target, install.stdout + boot.stdout


def reject_corrupt_payload(configuration, scratch, payload, clang, timeout):
    scratch.mkdir()
    installer = pe32_plus(assemble(ROOT / "boot/installer.s", clang, scratch))
    broken = bytearray(payload)
    broken[-1] ^= 1
    media = scratch / "corrupt-media.raw"
    write_disk(media, installer, broken, root_name=INSTALL_NAME, exclusive=True)
    target = scratch / "untouched.raw"
    create_install_target(target)
    original = target.read_bytes()
    failure = subprocess.run(
        installer_command(configuration, media, target, scratch),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
    )
    if (failure.returncode != INSTALL_REJECTED_STATUS or PAYLOAD_ERROR not in failure.stdout
            or target.read_bytes() != original):
        raise RuntimeError(f"installer did not reject corrupt payload without writing target: {failure.stdout!r}")
    return failure.stdout


def check_native_install_payload(configuration, scratch, console_image, clang, timeout, evidence, *, boot_artifacts=None):
    scratch.mkdir()
    efi, kernel = native_boot_artifacts(scratch.parent / "native-boot") if boot_artifacts is None else boot_artifacts
    tool = scratch / "native-disk.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_disk.py"), str(tool), "--clang", clang],
                    check=True, timeout=timeout)
    packer = tool.read_bytes()
    empty = create_volume(Snapshot((), 2, version=5))
    reference, seed, export, payload, package_trace = packaged_artifact(
        configuration, scratch, console_image, efi, kernel, packer, empty, timeout)
    limit_trace = package_record_limits(configuration, scratch, console_image, efi, kernel, packer, empty, timeout)
    original_export = export.read_bytes()
    installed, install_trace = install_and_cold_boot(configuration, scratch, export, reference, empty, clang, timeout)
    if export.read_bytes() != original_export:
        raise RuntimeError("installer CLI changed the guest export used as its payload source")
    reject_trace = reject_corrupt_payload(configuration, scratch / "rejected", payload, clang, timeout)

    if evidence:
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / tool.name).write_bytes(packer)
        (evidence / f"{STEM}.bin").write_bytes(payload)
        (evidence / f"{STEM}-seed.raw").write_bytes(seed.read_bytes())
        (evidence / f"{STEM}-export.raw").write_bytes(original_export)
        shutil.copyfile(installed, evidence / f"{STEM}-installed.raw")
        (evidence / f"{STEM}.txt").write_bytes(package_trace + limit_trace + install_trace + reject_trace)
    print("PASS guest-built sparse install payload reproduces the disk layout, boots without transport media, "
          "and rejects corruption without writing the target", flush=True)
