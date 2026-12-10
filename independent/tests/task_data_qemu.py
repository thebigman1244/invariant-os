"""Exercise scheduled IVX1 data page access, clearing and NX enforcement."""

import struct

from installed_qemu import installed_session
from mkvolume import volume_image
from run_qemu import EXPORT_EXIT_STATUS, command

DATA_ADDRESS = 0x40004000


def executable(code):
    return struct.pack("<4sIII", b"IVX1", 1, 16 + len(code), 16) + code


def check_task_data(configuration, scratch, console_image, timeout, evidence):
    scratch.mkdir()
    load_address = b"\xbf" + struct.pack("<I", DATA_ADDRESS)  # mov edi, DATA_ADDRESS
    exit_task = b"\xb8\x01\x00\x00\x00\xcd\x80"  # mov eax, 1; int 0x80
    data_probe = executable(load_address + (
        b"\x31\xc0"                      # xor eax, eax
        b"\x48\x0b\x07"                  # or rax, [rdi]
        b"\x48\x0b\x87\xf8\x0f\x00\x00"  # or rax, [rdi + 4088]
        b"\x0f\x94\xc2"                  # setz dl
        b"\xc6\x07\x01"                  # mov byte ptr [rdi], 1
        b"\xc6\x87\xff\x0f\x00\x00\x02"  # mov byte ptr [rdi + 4095], 2
        b"\x0f\xb6\xfa"                  # movzx edi, dl
    ) + exit_task)
    nx_probe = executable(load_address + (
        b"\xc6\x07\xc3"          # mov byte ptr [rdi], 0xc3 (ret)
        b"\xff\xd7"              # call rdi
        b"\xbf\x02\x00\x00\x00"  # mov edi, 2
    ) + exit_task)
    volume = volume_image({"data.ivx": data_probe, "nx.ivx": nx_probe})
    args = command(configuration, console_image, scratch, data_fixture=volume,
                   data_readonly=True, no_vga=True, export_volume=True)
    transcript = installed_session(args, [
        (b"run data.ivx", b"Exit status 0x0001"),
        (b"run data.ivx", b"Exit status 0x0001"),
        (b"run nx.ivx", b"Exit status 0x010e"),
        (b"run data.ivx", b"Exit status 0x0001"),
    ], timeout, status=EXPORT_EXIT_STATUS)
    fault = (b"vector=0x000000000000000e error=0x0000000000000015 "
             b"rip=0x0000000040004000 cr2=0x0000000040004000")
    if fault not in transcript:
        raise RuntimeError("executing from a writable data page did not produce an NX fault")
    if evidence:
        (evidence / "task-data-nx.txt").write_bytes(transcript)
    print("PASS private IVX1 data is writable, zeroed on reuse, and non-executable", flush=True)
