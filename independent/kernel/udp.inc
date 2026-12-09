# One IPv4 UDP datagram against the ARP-resolved fixture peer (RFC 768).
.equ UDP_PROTOCOL, 17
.equ UDP_HEADER_BYTES, 8
.equ UDP_PSEUDO_BYTES, 12
.equ UDP_PAYLOAD_BYTES, 13
.equ UDP_BYTES, UDP_HEADER_BYTES + UDP_PAYLOAD_BYTES
.equ UDP_IPV4_BYTES, IPV4_HEADER_BYTES + UDP_BYTES
.equ UDP_GUEST_PORT, 49152
.equ UDP_PEER_PORT, 49153
.equ UDP_MAC, 2 * IPV4_BUFFER_BYTES

udp_test:
    push rbx
    push r13
    sub rsp, UDP_MAC + 8
    mov rbx, rsp
    lea r13, [rsp + IPV4_BUFFER_BYTES]
    lea rdi, [rsp + UDP_MAC]
    call arp_resolve_peer
    jc .Ludp_bad

    mov rdi, rbx
    lea rsi, [rip + udp_request]
    mov ecx, IPV4_FRAME_BYTES
    cld
    rep movsb
    mov rdi, rbx
    lea rsi, [rsp + UDP_MAC]
    call ipv4_prepare_request
    lea rdi, [rbx + ETH_HEADER_BYTES]
    call udp_checksum
    # The wire value 0xffff represents a computed zero checksum.
    mov edx, 0xffff
    test eax, eax
    cmovz eax, edx
    rol ax, 8
    mov [rbx + IPV4_PAYLOAD + 6], ax

    mov rdi, rbx
    mov esi, IPV4_FRAME_BYTES
    mov rdx, r13
    mov ecx, IPV4_BUFFER_BYTES
    call virtio_net_frame_exchange
    jc .Ludp_bad
    mov edx, eax
    mov rdi, r13
    lea rsi, [rsp + UDP_MAC]
    mov ecx, UDP_IPV4_BYTES
    mov r8d, UDP_PROTOCOL
    call ipv4_validate_reply
    jc .Ludp_bad

    lea rdi, [r13 + IPV4_PAYLOAD]
    movzx eax, word ptr [rdi]
    rol ax, 8
    cmp eax, UDP_PEER_PORT
    jne .Ludp_bad
    movzx eax, word ptr [rdi + 2]
    rol ax, 8
    cmp eax, UDP_GUEST_PORT
    jne .Ludp_bad
    cmp word ptr [rdi + 4], UDP_BYTES << 8
    jne .Ludp_bad
    cmp word ptr [rdi + 6], 0  # This probe requires a transmitted checksum.
    je .Ludp_bad
    lea rdi, [r13 + ETH_HEADER_BYTES]
    call udp_checksum
    test eax, eax
    jnz .Ludp_bad
    lea rdi, [r13 + IPV4_PAYLOAD + UDP_HEADER_BYTES]
    lea rsi, [rip + udp_reply_payload]
    mov ecx, UDP_PAYLOAD_BYTES
    repe cmpsb
    jne .Ludp_bad
    clc
    jmp .Ludp_return
.Ludp_bad:
    stc
.Ludp_return:
    lea rsp, [rsp + UDP_MAC + 8]
    pop r13
    pop rbx
    ret

# RDI points to a complete fixed-length IPv4/UDP datagram. Prefix the UDP
# bytes with the actual IPv4 endpoints, protocol and the checked UDP length.
udp_checksum:
    sub rsp, 40
    mov rax, [rdi + 12]
    mov [rsp], rax
    mov word ptr [rsp + 8], UDP_PROTOCOL << 8
    mov ax, [rdi + IPV4_HEADER_BYTES + 4]
    mov [rsp + 10], ax
    lea rsi, [rdi + IPV4_HEADER_BYTES]
    lea rdi, [rsp + UDP_PSEUDO_BYTES]
    mov ecx, UDP_BYTES
    cld
    rep movsb
    mov rdi, rsp
    mov ecx, UDP_PSEUDO_BYTES + UDP_BYTES
    call network_checksum
    lea rsp, [rsp + 40]
    ret

udp_request:
    ipv4_request_header UDP_IPV4_BYTES, 0x2931, UDP_PROTOCOL
    .byte (UDP_GUEST_PORT >> 8), (UDP_GUEST_PORT & 0xff)
    .byte (UDP_PEER_PORT >> 8), (UDP_PEER_PORT & 0xff)
    .byte (UDP_BYTES >> 8), (UDP_BYTES & 0xff), 0, 0
udp_request_payload:
    .ascii "Invariant UDP"
.if . - udp_request_payload != UDP_PAYLOAD_BYTES
.error "UDP request payload length does not match its header"
.endif
    .zero IPV4_FRAME_BYTES - (. - udp_request)
udp_reply_payload:
    .ascii "UDP received!"
.if . - udp_reply_payload != UDP_PAYLOAD_BYTES
.error "UDP reply payload length does not match its header"
.endif
udp_test_message: .asciz "INV net: verified ARP resolution and IPv4 UDP datagram\r\n"
