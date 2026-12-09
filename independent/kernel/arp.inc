# RFC 826 resolution for an isolated Ethernet/IPv4 peer. Learn one MAC for
# the pending echo exchange. No address cache or unsolicited learning.
.equ ARP_ETHERTYPE_OFFSET, 12
.equ ARP_SOURCE_MAC, 6
.equ ARP_HARDWARE_PROTOCOL, 14
.equ ARP_LENGTHS_OPCODE, 18
.equ ARP_SENDER_MAC, 22
.equ ARP_SENDER_IP, 28
.equ ARP_TARGET_MAC, 32
.equ ARP_TARGET_IP, 38
.equ ARP_WIRE_BYTES, 42
.equ ARP_FRAME_BYTES, 60
.equ ARP_BUFFER_BYTES, 64

.if INVARIANT_TEST == 28
arp_echo_test:
    sub rsp, 8
    mov rdi, rsp
    call arp_resolve_peer
    jc .Larp_echo_return
    mov rdi, rsp
    call ipv4_echo_with_peer
.Larp_echo_return:
    lea rsp, [rsp + 8]
    ret
arp_echo_test_message: .asciz "INV net: verified ARP resolution and IPv4 echo\r\n"
.endif

# RDI points to six writable bytes. Publish the MAC only after all checks.
arp_resolve_peer:
    sub rsp, ARP_BUFFER_BYTES + 8
    mov [rsp + ARP_BUFFER_BYTES], rdi
    lea rdi, [rip + arp_request]
    mov esi, ARP_FRAME_BYTES
    mov rdx, rsp
    mov ecx, ARP_BUFFER_BYTES
    call virtio_net_frame_exchange
    jc .Larp_bad
    cmp eax, ARP_WIRE_BYTES
    jb .Larp_bad

    cmp word ptr [rsp + ARP_ETHERTYPE_OFFSET], 0x0608   # ARP 0x0806
    jne .Larp_bad
    cmp dword ptr [rsp + ARP_HARDWARE_PROTOCOL], 0x00080100  # Ethernet, IPv4
    jne .Larp_bad
    cmp dword ptr [rsp + ARP_LENGTHS_OPCODE], 0x02000406  # 6, 4, reply
    jne .Larp_bad
    cmp dword ptr [rsp + ARP_SENDER_IP], IPV4_PEER_IP
    jne .Larp_bad
    cmp dword ptr [rsp + ARP_TARGET_IP], IPV4_GUEST_IP
    jne .Larp_bad
    test byte ptr [rsp + ARP_SENDER_MAC], 1
    jnz .Larp_bad
    mov eax, [rsp + ARP_SENDER_MAC]
    movzx edx, word ptr [rsp + ARP_SENDER_MAC + 4]
    or eax, edx
    jz .Larp_bad

    cld
    mov rdi, rsp
    lea rsi, [rip + network_guest_mac]
    mov ecx, ETH_MAC_BYTES
    repe cmpsb
    jne .Larp_bad
    lea rdi, [rsp + ARP_TARGET_MAC]
    lea rsi, [rip + network_guest_mac]
    mov ecx, ETH_MAC_BYTES
    repe cmpsb
    jne .Larp_bad
    lea rdi, [rsp + ARP_SOURCE_MAC]
    lea rsi, [rsp + ARP_SENDER_MAC]
    mov ecx, ETH_MAC_BYTES
    repe cmpsb
    jne .Larp_bad

    mov rdi, [rsp + ARP_BUFFER_BYTES]
    lea rsi, [rsp + ARP_SENDER_MAC]
    mov ecx, ETH_MAC_BYTES
    rep movsb
    clc
    jmp .Larp_return
.Larp_bad:
    stc
.Larp_return:
    lea rsp, [rsp + ARP_BUFFER_BYTES + 8]
    ret

arp_request:
    .fill ETH_MAC_BYTES, 1, 0xff
    network_fixture_mac
    .byte 0x08, 0x06
    .byte 0, 1, 0x08, 0, 6, 4, 0, 1
    network_fixture_mac
    .long IPV4_GUEST_IP
    .zero ETH_MAC_BYTES
    .long IPV4_PEER_IP
.if . - arp_request != ARP_WIRE_BYTES
.error "ARP address fields do not match their wire length"
.endif
    .zero ARP_FRAME_BYTES - (. - arp_request)
