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
ECHO_VERIFIED = b"INV net: verified isolated IPv4 ICMP echo reply"
ARP_VERIFIED = b"INV net: verified ARP resolution and IPv4 echo"
UDP_VERIFIED = b"INV net: verified ARP resolution and IPv4 UDP datagram"
INIT_ERROR = b"INV kernel error: initialization failed"
GUEST_IP = bytes((192, 0, 2, 10))
PEER_IP = bytes((192, 0, 2, 20))
ECHO_DATA = b"Invariant echo!"
UDP_REQUEST = b"Invariant UDP"
UDP_REPLY = b"UDP received!"
UDP_GUEST_PORT = 49152
UDP_PEER_PORT = 49153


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
    serial = run_exchanges(configuration, scratch, image, timeout, ((request, response),), VERIFIED)
    if evidence:
        shutil.copyfile(serial, evidence / "ethernet-qemu.txt")
    print("PASS isolated QEMU Virtio Ethernet transmit and receive", flush=True)


def run_exchanges(configuration, scratch, image, timeout, exchanges, marker):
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
                    for index, (request, response) in enumerate(exchanges, 1):
                        frame_length, = struct.unpack(">I", read_exact(peer, 4))
                        if frame_length != len(request):
                            raise RuntimeError(f"unexpected Ethernet frame {index} length {frame_length}")
                        if read_exact(peer, frame_length) != request:
                            raise RuntimeError(f"guest transmitted the wrong Ethernet frame {index}")
                        peer.sendall(struct.pack(">I", len(response)) + response)

                    deadline = monotonic() + timeout
                    while True:
                        transcript = serial.read_bytes()
                        if marker in transcript and (marker == INIT_ERROR or IDLE in transcript):
                            break
                        if ((marker != INIT_ERROR and INIT_ERROR in transcript)
                                or process.poll() is not None or monotonic() >= deadline):
                            raise RuntimeError(f"guest did not report {marker!r} and reach idle")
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
    return serial


def internet_checksum(data):
    if len(data) % 2:
        data += b"\0"
    total = sum(value for value, in struct.iter_unpack("!H", data))
    while total > 0xffff:
        total = (total & 0xffff) + (total >> 16)
    return total ^ 0xffff


def ipv4_frame(source, dest, source_ip, dest_ip, payload, protocol, *, identification, ttl, padding):
    ip = bytearray(struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), identification,
                               0x4000, ttl, protocol, 0, source_ip, dest_ip))
    struct.pack_into("!H", ip, 10, internet_checksum(bytes(ip)))
    return (dest + source + b"\x08\x00" + ip + payload).ljust(FRAME_LENGTH, padding)


def echo_frame(source, dest, source_ip, dest_ip, *, reply=False):
    kind = 0 if reply else 8
    icmp = bytearray(struct.pack("!BBHHH", kind, 0, 0, 0x0123, 0x0042) + ECHO_DATA)
    struct.pack_into("!H", icmp, 2, internet_checksum(bytes(icmp)))
    return ipv4_frame(source, dest, source_ip, dest_ip, icmp, 1, identification=0x9001 if reply else 0x2631,
                      ttl=61 if reply else 64, padding=b"\xa5" if reply else b"\0")


def check_ipv4_echo(configuration, scratch, loader, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "invariant-os.img"
    write_disk(image, loader, assemble_kernel(clang, scratch, test_mode=27))
    request = echo_frame(GUEST, PEER, GUEST_IP, PEER_IP)
    response = echo_frame(PEER, GUEST, PEER_IP, GUEST_IP, reply=True)
    bad_icmp = bytearray(response)
    bad_icmp[14 + 20 + 2] ^= 0x01
    bad_ip = bytearray(response)
    bad_ip[14 + 10] ^= 0x01

    for name, reply, marker in (
        ("valid", response, ECHO_VERIFIED),
        ("bad-ip-checksum", bad_ip, INIT_ERROR),
        ("bad-icmp-checksum", bad_icmp, INIT_ERROR),
    ):
        vm = scratch / name
        vm.mkdir()
        serial = run_exchanges(configuration, vm, image, timeout, ((request, reply),), marker)
        if marker == INIT_ERROR and ECHO_VERIFIED in serial.read_bytes():
            raise RuntimeError("guest accepted a reply with an invalid checksum")
        if evidence:
            shutil.copyfile(serial, evidence / f"ipv4-echo-{name}.txt")
    print("PASS isolated QEMU IPv4 ICMP echo and invalid-checksum rejection", flush=True)


def arp_frame(ethernet_destination, source, source_ip, destination, destination_ip, operation):
    packet = struct.pack("!HHBBH6s4s6s4s", 1, 0x0800, 6, 4, operation,
                         source, source_ip, destination, destination_ip)
    return (ethernet_destination + source + b"\x08\x06" + packet).ljust(FRAME_LENGTH, b"\0")


def check_arp_echo(configuration, scratch, loader, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "invariant-os.img"
    write_disk(image, loader, assemble_kernel(clang, scratch, test_mode=28))
    learned = bytes.fromhex("02 44 25 91 78 33")
    query = arp_frame(b"\xff" * 6, GUEST, GUEST_IP, b"\0" * 6, PEER_IP, 1)
    answer = arp_frame(GUEST, learned, PEER_IP, GUEST, GUEST_IP, 2)
    echo = echo_frame(GUEST, learned, GUEST_IP, PEER_IP)
    echo_reply = echo_frame(learned, GUEST, PEER_IP, GUEST_IP, reply=True)
    mismatched = bytearray(answer)
    mismatched[22] ^= 0x04  # ARP sender no longer matches the Ethernet source.

    for name, exchanges, marker in (
        ("resolved", ((query, answer), (echo, echo_reply)), ARP_VERIFIED),
        ("bad-sender", ((query, mismatched),), INIT_ERROR),
    ):
        vm = scratch / name
        vm.mkdir()
        serial = run_exchanges(configuration, vm, image, timeout, exchanges, marker)
        if marker == INIT_ERROR and ARP_VERIFIED in serial.read_bytes():
            raise RuntimeError("guest accepted an ARP reply with mismatched sender addresses")
        if evidence:
            shutil.copyfile(serial, evidence / f"arp-echo-{name}.txt")
    print("PASS isolated QEMU ARP resolution, learned IPv4 destination and invalid-sender rejection",
          flush=True)


def udp_segment(source_ip, dest_ip, source_port, dest_port, data, *, length=None):
    udp_size = 8 + len(data) if length is None else length
    segment = bytearray(struct.pack("!HHHH", source_port, dest_port, udp_size, 0) + data)
    pseudo = struct.pack("!4s4sBBH", source_ip, dest_ip, 0, 17, udp_size)
    checksum = internet_checksum(pseudo + segment[:udp_size]) or 0xffff
    struct.pack_into("!H", segment, 6, checksum)
    return segment


def check_udp(configuration, scratch, loader, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "invariant-os.img"
    write_disk(image, loader, assemble_kernel(clang, scratch, test_mode=29))
    learned = bytes.fromhex("06 39 2a c5 13 5d")
    query = arp_frame(b"\xff" * 6, GUEST, GUEST_IP, b"\0" * 6, PEER_IP, 1)
    answer = arp_frame(GUEST, learned, PEER_IP, GUEST, GUEST_IP, 2)
    outbound = udp_segment(GUEST_IP, PEER_IP, UDP_GUEST_PORT, UDP_PEER_PORT, UDP_REQUEST)
    request = ipv4_frame(GUEST, learned, GUEST_IP, PEER_IP, outbound, 17,
                         identification=0x2931, ttl=64, padding=b"\0")

    def response(segment, protocol=17):
        return ipv4_frame(learned, GUEST, PEER_IP, GUEST_IP, segment, protocol,
                          identification=0x9002, ttl=61, padding=b"\xa5")

    valid_data = udp_segment(PEER_IP, GUEST_IP, UDP_PEER_PORT, UDP_GUEST_PORT, UDP_REPLY)
    bad_checksum = valid_data.copy()
    bad_checksum[6] ^= 0x01
    zero_checksum = valid_data.copy()
    zero_checksum[6:8] = b"\0\0"
    wrong_port = udp_segment(PEER_IP, GUEST_IP, UDP_PEER_PORT, UDP_GUEST_PORT + 2, UDP_REPLY)
    short_length = udp_segment(PEER_IP, GUEST_IP, UDP_PEER_PORT, UDP_GUEST_PORT, UDP_REPLY,
                               length=len(valid_data) - 1)
    truncated = response(valid_data)[:14 + 20 + len(valid_data) - 1]
    for name, reply, marker in (
        ("resolved", response(valid_data), UDP_VERIFIED),
        ("bad-checksum", response(bad_checksum), INIT_ERROR),
        ("zero-checksum", response(zero_checksum), INIT_ERROR),
        ("wrong-port", response(wrong_port), INIT_ERROR),
        ("wrong-protocol", response(valid_data, 1), INIT_ERROR),
        ("short-udp-length", response(short_length), INIT_ERROR),
        ("truncated-ipv4", truncated, INIT_ERROR),
    ):
        vm = scratch / name
        vm.mkdir()
        serial = run_exchanges(configuration, vm, image, timeout, ((query, answer), (request, reply)), marker)
        if marker == INIT_ERROR and UDP_VERIFIED in serial.read_bytes():
            raise RuntimeError(f"guest accepted invalid UDP reply {name}")
        if evidence:
            shutil.copyfile(serial, evidence / f"ipv4-udp-{name}.txt")
    print("PASS isolated QEMU ARP resolution, UDP datagram and invalid-reply rejection", flush=True)


def check_udp_task(configuration, scratch, loader, clang, timeout, evidence):
    scratch.mkdir()
    image = scratch / "invariant-os.img"
    write_disk(image, loader, assemble_kernel(clang, scratch, test_mode=30))
    learned = bytes.fromhex("02 69 35 b1 b9 cd")
    query = arp_frame(b"\xff" * 6, GUEST, GUEST_IP, b"\0" * 6, PEER_IP, 1)
    answer = arp_frame(GUEST, learned, PEER_IP, GUEST, GUEST_IP, 2)
    data = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!?"
    outbound = udp_segment(GUEST_IP, PEER_IP, UDP_GUEST_PORT, UDP_PEER_PORT, data)
    request = ipv4_frame(GUEST, learned, GUEST_IP, PEER_IP, outbound, 17,
                         identification=0x2931, ttl=64, padding=b"\0")

    def reply(segment):
        return ipv4_frame(learned, GUEST, PEER_IP, GUEST_IP, segment, 17,
                          identification=0x9030, ttl=61, padding=b"\xa5")

    success = b"INV net: task capability delivered checked UDP payload"
    rejected = b"INV net: task capability rejected UDP reply without changing output"
    valid = udp_segment(PEER_IP, GUEST_IP, UDP_PEER_PORT, UDP_GUEST_PORT, b"UDP to task")
    bad_checksum = valid.copy()
    bad_checksum[7] ^= 1
    too_long = udp_segment(PEER_IP, GUEST_IP, UDP_PEER_PORT, UDP_GUEST_PORT, b"x" * 20)
    for name, response, marker in (("valid", valid, success), ("checksum", bad_checksum, rejected),
                                   ("capacity", too_long, rejected)):
        vm = scratch / name
        vm.mkdir()
        serial = run_exchanges(configuration, vm, image, timeout,
                               ((query, answer), (request, reply(response))), marker)
        if evidence:
            shutil.copyfile(serial, evidence / f"udp-task-{name}.txt")
    print("PASS ring-3 UDP capability ownership, spans, single use and checked reply bytes", flush=True)
