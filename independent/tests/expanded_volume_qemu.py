"""Exercise expanded V4 volumes above the legacy eight-data-sector layout."""

import struct
import subprocess
import sys
from zlib import crc32

from directory_volume import (
    EXPANDED_DISK_SIZE,
    EXPANDED_SLOT_SECTORS,
    EXPANDED_SLOT_SIZE,
    EXPANDED_SLOT_STARTS,
    MAX_FILE_BYTES,
    MAX_NODES,
    RECORD,
    Snapshot,
    create_volume,
    expanded_slot_footer,
    recover_volume,
)
from disk import read_installed_volume
from installed_qemu import installed_session
from large_volume_qemu import file_entry, page_sized_ivx
from mkvolume import SECTOR
from run_qemu import EXPORT_EXIT_STATUS, ROOT, command

EXIT_73 = b"Exit status 0x0049"


def full_document(name, filler):
    prefix = name + b" begins.\n"
    suffix = b"\n" + name + b" ends at byte 4096.\n"
    return prefix.ljust(MAX_FILE_BYTES - len(suffix), filler) + suffix


def file_lba(image, slot, name):
    directory = slot.offset + SECTOR
    for ordinal in range(MAX_NODES):
        offset = directory + ordinal * RECORD.size
        stored, lba, *_ = RECORD.unpack_from(image, offset)
        if stored.split(b"\0", 1)[0] == name:
            return lba
    raise RuntimeError(f"missing file in expanded volume directory: {name!r}")


def require_snapshot(image, snapshot, generation):
    if len(image) != EXPANDED_DISK_SIZE or not image.startswith(b"INVSL004"):
        raise RuntimeError("expanded image did not preserve its V4 size or outer signature")
    active, recovered = recover_volume(image)
    if (active.generation != generation or active.offset not in EXPANDED_SLOT_STARTS
            or recovered != snapshot):
        raise RuntimeError(f"expanded generation {generation} did not contain the exact file snapshot")
    footer = active.offset + EXPANDED_SLOT_SIZE
    if (image[active.offset:active.offset + 8] != b"INVFS004"
            or image[footer:footer + 8] != b"INVCOM04"):
        raise RuntimeError("expanded image did not preserve its V4 payload or footer signature")
    return active


def corrupt_upper_sector(image, active):
    file_sector = file_lba(image, active, b"copy.txt") + MAX_FILE_BYTES // SECTOR - 1
    if file_sector < 32:
        raise RuntimeError("expanded fixture did not put the tested data above sector 32")
    end = active.offset + EXPANDED_SLOT_SIZE
    payload = bytearray(image[active.offset:end])
    payload[(file_sector + 1) * SECTOR - 1] ^= 1
    logical = bytearray(image)
    logical[active.offset:end] = payload
    logical[end:end + SECTOR] = expanded_slot_footer(active.generation, payload)

    # Damage an upper sector checksum while leaving the payload and footer
    # checksum otherwise valid. This exercises the upper checksum table
    # separately from the logical file CRC.
    physical = bytearray(image)
    checksum_start = end + struct.calcsize("<8sQ")
    physical[checksum_start + file_sector * 4] ^= 1
    table_end = checksum_start + EXPANDED_SLOT_SECTORS * 4
    struct.pack_into("<I", physical, table_end, crc32(physical[end:table_end]))
    return (("logical", bytes(logical)), ("physical", bytes(physical)))


def check_expanded_volume(configuration, scratch, console_image, clang, timeout, evidence):
    scratch.mkdir()
    high_document = full_document(b"Source high-sector document", b"Z")
    fillers = tuple(
        file_entry(index + 2, f"page{index}.txt", full_document(f"Page {index}".encode(), bytes([65 + index])))
        for index in range(5)
    )
    app = file_entry(7, "app.ivx", page_sized_ivx())
    original = file_entry(8, "original.txt", high_document)
    copied = file_entry(9, "copy.txt", high_document)
    base_tree = Snapshot(fillers + (app, original), 9, expanded=True)
    full_tree = Snapshot(fillers + (app, original, copied), 10, expanded=True)
    base = create_volume(base_tree, expanded=True)
    initial = require_snapshot(base, base_tree, 1)
    if file_lba(base, initial, b"app.ivx") < 32:
        raise RuntimeError("expanded fixture did not place the IVX app above sector 32")

    source = scratch / "expanded-source.raw"
    source.write_bytes(base)
    full = scratch / "expanded-full.raw"
    qemu, firmware, variables = configuration
    launcher = [sys.executable, str(ROOT / "tools/run_qemu.py"), "--qemu", str(qemu),
                "--firmware-code", str(firmware), "--firmware-vars", str(variables)]
    detached = launcher + ["--image", str(console_image), "--volume", str(source),
                           "--export-volume", str(full)]
    export_log = installed_session(detached, [
        (b"run app.ivx", EXIT_73),
        (b"cat original.txt", high_document),
        (b"grant /", b"Write scope: /"),
        (b"cp /original.txt /copy.txt", b"Copied"),
        (b"cat /copy.txt", high_document),
        (b"touch /overflow.txt", b"Volume is full"),
    ], timeout)
    if source.read_bytes() != base:
        raise RuntimeError("detached expanded export changed the input image")
    full_image = full.read_bytes()
    full_slot = require_snapshot(full_image, full_tree, 2)
    if file_lba(full_image, full_slot, b"copy.txt") + MAX_FILE_BYTES // SECTOR != EXPANDED_SLOT_SECTORS:
        raise RuntimeError("full-capacity copy did not reach the last V4 data sector")

    installed = scratch / "expanded-installed.raw"
    saved = scratch / "expanded-installed-saved.raw"
    reference = scratch / "expanded-reference.raw"
    subprocess.run([sys.executable, str(ROOT / "tools/install.py"), str(reference),
                    "--volume", str(full), "--clang", clang], check=True, capture_output=True, timeout=timeout)
    native = subprocess.run([sys.executable, str(ROOT / "tools/native_install.py"), str(installed),
                             "--volume", str(full), "--clang", clang, "--timeout", str(timeout),
                             "--qemu", str(qemu), "--firmware-code", str(firmware),
                             "--firmware-vars", str(variables)], capture_output=True, timeout=timeout + 10)
    if native.returncode != 0 or b"native disk installation complete" not in native.stdout:
        raise RuntimeError(f"native installer rejected the expanded volume: {native.stdout!r} {native.stderr!r}")
    installed_input = installed.read_bytes()
    if installed_input != reference.read_bytes() or read_installed_volume(installed) != full_image:
        raise RuntimeError("expanded native installer did not reproduce the prepared disk")
    replacement = b"Expanded installed replacement: " + b"R" * 480 + b"!"
    updated_original = file_entry(original.object_id, original.name, replacement)
    retained_tree = Snapshot(fillers + (app, updated_original, copied), 10, expanded=True)
    final_tree = Snapshot(fillers + (app, copied), 10, expanded=True)
    installed_log = installed_session(launcher + ["--installed-disk", str(installed),
                                                  "--export-installed-disk", str(saved)], [
        (b"run app.ivx", EXIT_73),
        (b"cat copy.txt", high_document),
        (b"grant /", b"Write scope: /"),
        (b"write /original.txt " + replacement, b"Saved"),
        (b"cat /original.txt", replacement),
        (b"rm /original.txt", b"Removed"),
        (b"cat /original.txt", b"Cannot open file"),
    ], timeout)
    if installed.read_bytes() != installed_input:
        raise RuntimeError("expanded installed export changed the input disk")
    saved_volume = read_installed_volume(saved)
    active = require_snapshot(saved_volume, final_tree, 4)
    cold = installed_session(launcher + ["--installed-disk", str(saved)], [
        (b"cat copy.txt", high_document),
        (b"run app.ivx", EXIT_73),
        (b"cat original.txt", b"Cannot open file"),
        (b"touch /readonly.txt", b"Write denied"),
    ], timeout)
    if read_installed_volume(saved) != saved_volume:
        raise RuntimeError("cold expanded boot wrote to the saved filesystem")

    fallback_log = bytearray()
    for name, damaged in corrupt_upper_sector(saved_volume, active):
        require_snapshot(damaged, retained_tree, 3)
        recovery = scratch / name
        recovery.mkdir()
        fallback_log.extend(installed_session(command(configuration, console_image, recovery,
                                                      data_fixture=damaged, data_readonly=True,
                                                      no_vga=True, export_volume=True), [
            (b"cat original.txt", replacement),
            (b"cat copy.txt", high_document),
            (b"run app.ivx", EXIT_73),
        ], timeout, status=EXPORT_EXIT_STATUS))
        if (recovery / "data.raw").read_bytes() != damaged:
            raise RuntimeError(f"expanded {name} recovery changed the read-only fixture")

    if evidence:
        (evidence / "expanded-volume.txt").write_bytes(native.stdout + export_log + installed_log + cold + fallback_log)
        (evidence / "expanded-volume-full.raw").write_bytes(full_image)
        (evidence / "expanded-volume-saved.raw").write_bytes(saved_volume)
    print("PASS expanded typed volume fills all 64 data sectors, persists installed changes and recovers "
          "upper-sector corruption", flush=True)
