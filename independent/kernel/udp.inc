# Bounded IPv4 UDP exchange with the ARP-resolved fixture peer (RFC 768).
.equ UDP_PROTOCOL, 17
.equ UDP_HEADER_BYTES, 8
.equ UDP_PSEUDO_BYTES, 12
.equ UDP_DATA_LIMIT, 64
.equ UDP_IPV4_MIN, IPV4_HEADER_BYTES + UDP_HEADER_BYTES + 1
.equ UDP_ETH_MIN, ETH_HEADER_BYTES + UDP_IPV4_MIN
.equ UDP_DATA, IPV4_PAYLOAD + UDP_HEADER_BYTES
.equ UDP_FRAME_BUFFER, 112
.equ UDP_GUEST_PORT, 49152
.equ UDP_PEER_PORT, 49153
.equ UDP_MAC, 2 * UDP_FRAME_BUFFER
.equ UDP_TX_SOURCE, UDP_MAC + 8
.equ UDP_RX_CAPACITY, UDP_TX_SOURCE + 8
.equ UDP_LOCAL_BYTES, UDP_RX_CAPACITY + 16
.if UDP_DATA + UDP_DATA_LIMIT > UDP_FRAME_BUFFER
.error "UDP exchange frame buffer is too small"
.endif

# RDI/ESI: trusted outgoing payload. RDX/ECX: trusted output and capacity.
# Success returns the reply length; carry leaves the output unchanged.
udp_roundtrip:
    test esi, esi
    jz .Ludp_invalid
    cmp esi, UDP_DATA_LIMIT
    ja .Ludp_invalid
    test ecx, ecx
    jz .Ludp_invalid
    cmp ecx, UDP_DATA_LIMIT
    ja .Ludp_invalid
    push rbp
    push rbx
    push r13
    push r14
    push r15
    sub rsp, UDP_LOCAL_BYTES
    mov rbx, rsp
    lea r13, [rsp + UDP_FRAME_BUFFER]
    mov r14d, esi
    mov r15, rdx
    mov [rsp + UDP_TX_SOURCE], rdi
    mov [rsp + UDP_RX_CAPACITY], ecx
    lea rdi, [rsp + UDP_MAC]
    call arp_resolve_peer
    jc .Ludp_bad

    mov rdi, rbx
    xor eax, eax
    mov ecx, UDP_FRAME_BUFFER / 8
    cld
    rep stosq
    mov rdi, rbx
    lea rsi, [rip + udp_request_header]
    mov ecx, UDP_DATA
    rep movsb
    mov rsi, [rsp + UDP_TX_SOURCE]
    mov ecx, r14d
    rep movsb
    lea eax, [r14 + IPV4_HEADER_BYTES + UDP_HEADER_BYTES]
    rol ax, 8
    mov [rbx + ETH_HEADER_BYTES + 2], ax
    lea eax, [r14 + UDP_HEADER_BYTES]
    rol ax, 8
    mov [rbx + IPV4_PAYLOAD + 4], ax
    mov rdi, rbx
    lea rsi, [rsp + UDP_MAC]
    call ipv4_prepare_request
    lea rdi, [rbx + ETH_HEADER_BYTES]
    lea ecx, [r14 + UDP_HEADER_BYTES]
    call udp_checksum
    # The wire value 0xffff represents a computed zero checksum.
    mov edx, 0xffff
    test eax, eax
    cmovz eax, edx
    rol ax, 8
    mov [rbx + IPV4_PAYLOAD + 6], ax

    mov rdi, rbx
    lea esi, [r14 + UDP_DATA]
    mov eax, IPV4_FRAME_BYTES
    cmp esi, eax
    cmovb esi, eax
    mov rdx, r13
    mov ecx, UDP_FRAME_BUFFER
    call virtio_net_frame_exchange
    jc .Ludp_bad
    cmp eax, UDP_ETH_MIN
    jb .Ludp_bad
    mov edx, eax
    movzx ecx, word ptr [r13 + ETH_HEADER_BYTES + 2]
    rol cx, 8
    cmp ecx, UDP_IPV4_MIN
    jb .Ludp_bad
    lea ebp, [rcx - IPV4_HEADER_BYTES - UDP_HEADER_BYTES]
    cmp ebp, [rsp + UDP_RX_CAPACITY]
    ja .Ludp_bad
    mov rdi, r13
    lea rsi, [rsp + UDP_MAC]
    mov r8d, UDP_PROTOCOL
    call ipv4_validate_reply
    jc .Ludp_bad

    lea rdi, [r13 + IPV4_PAYLOAD]
    cmp word ptr [rdi], (UDP_PEER_PORT << 8) & 0xffff | (UDP_PEER_PORT >> 8)
    jne .Ludp_bad
    cmp word ptr [rdi + 2], (UDP_GUEST_PORT << 8) & 0xffff | (UDP_GUEST_PORT >> 8)
    jne .Ludp_bad
    lea ecx, [rbp + UDP_HEADER_BYTES]
    movzx eax, word ptr [rdi + 4]
    rol ax, 8
    cmp eax, ecx
    jne .Ludp_bad
    cmp word ptr [rdi + 6], 0
    je .Ludp_bad
    lea rdi, [r13 + ETH_HEADER_BYTES]
    call udp_checksum
    test eax, eax
    jnz .Ludp_bad
    lea rsi, [r13 + UDP_DATA]
    mov rdi, r15
    mov ecx, ebp
    rep movsb
    mov eax, ebp
    clc
    jmp .Ludp_return
.Ludp_bad:
    stc
.Ludp_return:
    lea rsp, [rsp + UDP_LOCAL_BYTES]
    pop r15
    pop r14
    pop r13
    pop rbx
    pop rbp
    ret
.Ludp_invalid:
    stc
    ret

# RDI points to the IPv4 header, ECX is the already-bounded UDP length.
# Copy the IPv4 pseudo-header and UDP segment into one checksum span.
udp_checksum:
    sub rsp, 88
    mov rax, [rdi + 12]
    mov [rsp], rax
    mov word ptr [rsp + 8], UDP_PROTOCOL << 8
    mov ax, [rdi + IPV4_HEADER_BYTES + 4]
    mov [rsp + 10], ax
    lea rsi, [rdi + IPV4_HEADER_BYTES]
    lea rdi, [rsp + UDP_PSEUDO_BYTES]
    mov r8d, ecx
    cld
    rep movsb
    mov rdi, rsp
    lea ecx, [r8 + UDP_PSEUDO_BYTES]
    call network_checksum
    lea rsp, [rsp + 88]
    ret

udp_request_header:
    ipv4_request_header 0, 0x2931, UDP_PROTOCOL
    .byte UDP_GUEST_PORT >> 8, UDP_GUEST_PORT & 0xff
    .byte UDP_PEER_PORT >> 8, UDP_PEER_PORT & 0xff, 0, 0, 0, 0
.if . - udp_request_header != UDP_DATA
.error "UDP header template has an unexpected size"
.endif

.if INVARIANT_TEST == 29
udp_test_request: .ascii "Invariant UDP"
udp_test_request_end:
udp_test_reply: .ascii "UDP received!"
udp_test_reply_end:
.equ UDP_TEST_REQUEST_BYTES, udp_test_request_end - udp_test_request
.equ UDP_TEST_REPLY_BYTES, udp_test_reply_end - udp_test_reply

udp_test:
    sub rsp, 24
    lea rdi, [rip + udp_test_request]
    mov esi, offset UDP_TEST_REQUEST_BYTES
    mov rdx, rsp
    mov ecx, offset UDP_TEST_REPLY_BYTES
    call udp_roundtrip
    jc .Ludp_test_bad
    cmp eax, offset UDP_TEST_REPLY_BYTES
    jne .Ludp_test_bad
    mov rdi, rsp
    lea rsi, [rip + udp_test_reply]
    mov ecx, eax
    repe cmpsb
    jne .Ludp_test_bad
    clc
    jmp .Ludp_test_return
.Ludp_test_bad:
    stc
.Ludp_test_return:
    lea rsp, [rsp + 24]
    ret
udp_test_message: .asciz "INV net: verified ARP resolution and IPv4 UDP datagram\r\n"
.endif
