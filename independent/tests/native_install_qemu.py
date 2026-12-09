"""Install with the guest EFI app and boot the result without its boot media."""

import shutil
import struct
import subprocess
import sys
from zlib import crc32

from build import assemble, pe32_plus
from disk import SECTOR_SIZE, write_disk
from install import build_installed_disk
from install_media import INSTALL_NAME, PAYLOAD_HEADER, encode_install_payload
from installed_qemu import installed_session
from native_install import INSTALL_REJECTED_STATUS, create_install_target, installer_command
from run_qemu import ROOT, image_option

PAYLOAD_ERROR = b"INV installer error: invalid installation payload"
TARGET_STATUS = b"INV installer: target status 0x"
COMPLETE = b"INV installer: native disk installation complete"


def check_native_install(configuration, scratch, clang, timeout, evidence):
    scratch.mkdir()
    qemu, firmware, variables = configuration
    firmware_options = ["--qemu", str(qemu), "--firmware-code", str(firmware),
                        "--firmware-vars", str(variables)]
    generated = scratch / "guest-installed.raw"
    native = subprocess.run([sys.executable, str(ROOT / "tools" / "native_install.py"), str(generated),
                             "--clang", clang, "--timeout", str(timeout), *firmware_options],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout + 10)
    if native.returncode != 0 or COMPLETE not in native.stdout:
        raise RuntimeError(f"native installation did not finish:\n{native.stdout.decode(errors='replace')}")
    original = generated.read_bytes()
    reference = scratch / "reference.raw"
    build_installed_disk(reference, clang)
    if original != reference.read_bytes():
        raise RuntimeError("guest installation and verified image differ")

    def launch(image):
        return [sys.executable, str(ROOT / "tools/run_qemu.py"), "--installed-disk", str(image),
                *firmware_options]

    modified = scratch / "guest-installed-saved.raw"
    cold = installed_session(launch(generated) + ["--export-installed-disk", str(modified)], [
        (b"run app.ivx", b"Exit status 0x0049"),
        (b"write /notes/welcome.txt Written after native installation", b"Saved"),
        (b"cp app.ivx /notes/installed.ivx", b"Copied"),
    ], timeout)
    reboot = installed_session(launch(modified), [
        (b"cat /notes/welcome.txt", b"Written after native installation"),
        (b"run /notes/installed.ivx", b"Exit status 0x0049"),
    ], timeout)
    if generated.read_bytes() != original or b"Exported installed disk generation 3" not in cold:
        raise RuntimeError("cold-installed disk did not export safely")

    efi = pe32_plus(assemble(ROOT / "boot" / "installer.s", clang, scratch))
    payload = encode_install_payload(reference)
    normal_media = scratch / "media.raw"
    write_disk(normal_media, efi, payload, root_name=INSTALL_NAME, exclusive=True)
    bad_crc = bytearray(payload)
    bad_crc[-1] ^= 1
    bad_bounds = bytearray(payload)
    struct.pack_into("<Q", bad_bounds, PAYLOAD_HEADER.size + 2 * (SECTOR_SIZE + 8), 1 << 48)
    struct.pack_into("<I", bad_bounds, 16, crc32(bad_bounds[PAYLOAD_HEADER.size:]))
    rejected_logs = []
    for case in ("corrupt", "bounds", "dirty", "ambiguous", "unmarked"):
        vm = scratch / case
        vm.mkdir()
        media = normal_media
        if case in ("corrupt", "bounds"):
            media = vm / "malformed-media.raw"
            write_disk(media, efi, bad_crc if case == "corrupt" else bad_bounds,
                       root_name=INSTALL_NAME, exclusive=True)
        target = vm / "target.raw"
        create_install_target(target)
        alternate = None
        if case == "dirty":
            with target.open("r+b") as image:
                image.seek(-1, 2)
                image.write(b"X")
        if case == "unmarked":
            with target.open("r+b") as image:
                image.write(bytes(SECTOR_SIZE))
        expected_disk = target.read_bytes()
        args = installer_command(configuration, media, target, vm)
        if case == "ambiguous":
            alternate = vm / "second-target.raw"
            shutil.copyfile(target, alternate)
            args.extend(["-drive", f"if=none,id=secondtarget,format=raw,file={image_option(alternate)}",
                         "-device", "virtio-blk-pci,disable-modern=on,addr=06.0,drive=secondtarget"])
        expected = PAYLOAD_ERROR
        if case not in ("corrupt", "bounds"):
            expected = TARGET_STATUS + (b"0000000000000002" if alternate else b"0000000000000001")
        result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=timeout)
        if result.returncode != INSTALL_REJECTED_STATUS or expected not in result.stdout:
            raise RuntimeError(f"installer accepted {case} target or payload:\n{result.stdout.decode(errors='replace')}")
        if target.read_bytes() != expected_disk or (alternate and alternate.read_bytes() != expected_disk):
            raise RuntimeError(f"installer wrote to a rejected {case} target")
        rejected_logs.append(result.stdout)
    if evidence:
        (evidence / "native-install.txt").write_bytes(native.stdout + cold + reboot + b"".join(rejected_logs))
        shutil.copyfile(generated, evidence / "native-installed.raw")
    print("PASS native UEFI installation, boot without media, durable state, and rejection without writes", flush=True)
