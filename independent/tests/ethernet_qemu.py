"""Exercise guest Virtio Ethernet with a single loopback-only QEMU peer."""

import shutil
import socket
import struct
import subprocess
from time import monotonic, sleep

from build import assemble_kernel
from disk import write_disk
from run_qemu import command

GUEST = bytes.fromhex("52 54 00 12 34 77")
PEER = bytes.fromhex("02 00 00 00 00 01")
EXPERIMENTAL_TYPE = bytes.fromhex("88 b5")
FRAME_LENGTH = 60
IDLE = b"INV kernel: idle (CLI/HLT)"
VERIFIED = b"INV net: verified isolated Ethernet exchange"


def ethernet_frame(destination, source, payload):
    return (destination + source + EXPERIMENTAL_TYPE + payload).ljust(FRAME_LENGTH, b"\0")


def read_exact(peer, length):
    data = bytearray()
    while len(data) < length:
        chunk = peer.recv(length - len(data))
        if not chunk:
            raise RuntimeError("QEMU closed the Ethernet link mid-frame")
        data.extend(chunk)
    return bytes(data)


def check_ethernet(configuration, scratch, loader, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "invariant-os.img"
    write_disk(image, loader, assemble_kernel(clang, scratch, test_mode=26))
    request = ethernet_frame(PEER, GUEST, b"INVARIANT-TX-26")
    response = ethernet_frame(GUEST, PEER, b"INVARIANT-RX-26")
    serial = scratch / "serial.txt"
    # The QEMU socket backend sends a network-order length followed by the
    # Ethernet frame. It connects only to this private localhost listener.
    with socket.socket() as listener, serial.open("wb", buffering=0) as output:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(timeout)
        port = listener.getsockname()[1]
        args = command(configuration, image, scratch)
        args += [
            "-netdev", f"socket,id=inveth,connect=127.0.0.1:{port}",
            "-device", "virtio-net-pci,netdev=inveth,disable-modern=on,vectors=0,addr=06.0,"
                       "rx_queue_size=256,tx_queue_size=256,mac=52:54:00:12:34:77,romfile=",
        ]
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output,
                              stderr=subprocess.STDOUT) as process:
            try:
                peer, _ = listener.accept()
                with peer:
                    peer.settimeout(timeout)
                    frame_length, = struct.unpack(">I", read_exact(peer, 4))
                    if frame_length != len(request):
                        raise RuntimeError(f"unexpected Ethernet frame length {frame_length}")
                    if read_exact(peer, frame_length) != request:
                        raise RuntimeError("guest transmitted the wrong Ethernet frame")
                    peer.sendall(struct.pack(">I", len(response)) + response)

                    deadline = monotonic() + timeout
                    while True:
                        transcript = serial.read_bytes()
                        if VERIFIED in transcript and IDLE in transcript:
                            break
                        if (b"INV kernel error" in transcript or process.poll() is not None
                                or monotonic() >= deadline):
                            raise RuntimeError("guest did not verify the received Ethernet frame")
                        sleep(0.02)
            except (OSError, RuntimeError) as error:
                transcript = serial.read_text(encoding="utf-8", errors="replace")
                raise RuntimeError(f"{error}\n{transcript}") from error
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    if evidence:
        shutil.copyfile(serial, evidence / "ethernet-qemu.txt")
    print("PASS isolated QEMU Virtio Ethernet transmit and receive", flush=True)
