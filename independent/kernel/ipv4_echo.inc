# Isolated IPv4/ICMP echo probe following RFC 792.
.equ ECHO_ICMP_HEADER, 8
.equ ECHO_PAYLOAD_BYTES, 15
.equ ECHO_ICMP_BYTES, ECHO_ICMP_HEADER + ECHO_PAYLOAD_BYTES
.equ ECHO_IPV4_BYTES, IPV4_HEADER_BYTES + ECHO_ICMP_BYTES
.equ ECHO_ID_SEQUENCE, 0x42002301

.if INVARIANT_TEST == 27
ipv4_echo_test:
    lea rdi, [rip + echo_static_peer_mac]
    jmp ipv4_echo_with_peer
echo_static_peer_mac: .byte 0x02, 0, 0, 0, 0, 1
ipv4_echo_test_message: .asciz "INV net: verified isolated IPv4 ICMP echo reply\r\n"
.endif

# RDI points to the six-byte destination MAC and expected reply source.
ipv4_echo_with_peer:
    push rbx
    push r13
    sub rsp, 2 * IPV4_BUFFER_BYTES + 8
    mov rbx, rsp
    lea r13, [rsp + IPV4_BUFFER_BYTES]
    mov [rsp + 2 * IPV4_BUFFER_BYTES], rdi
    mov rdi, rbx
    lea rsi, [rip + echo_request]
    mov ecx, IPV4_FRAME_BYTES
    cld
    rep movsb
    mov rsi, [rsp + 2 * IPV4_BUFFER_BYTES]
    mov rdi, rbx
    call ipv4_prepare_request
    lea rdi, [rbx + IPV4_PAYLOAD]
    mov ecx, ECHO_ICMP_BYTES
    call network_checksum
    rol ax, 8
    mov [rbx + IPV4_PAYLOAD + 2], ax

    mov rdi, rbx
    mov esi, IPV4_FRAME_BYTES
    mov rdx, r13
    mov ecx, IPV4_BUFFER_BYTES
    call virtio_net_frame_exchange
    jc .Lecho_bad
    mov edx, eax
    mov rdi, r13
    mov rsi, [rsp + 2 * IPV4_BUFFER_BYTES]
    mov ecx, ECHO_IPV4_BYTES
    mov r8d, 1
    call ipv4_validate_reply
    jc .Lecho_bad

    lea rdi, [r13 + IPV4_PAYLOAD]
    cmp word ptr [rdi], 0
    jne .Lecho_bad
    cmp dword ptr [rdi + 4], ECHO_ID_SEQUENCE
    jne .Lecho_bad
    mov ecx, ECHO_ICMP_BYTES
    call network_checksum
    test eax, eax
    jnz .Lecho_bad
    lea rsi, [rip + echo_request_payload]
    lea rdi, [r13 + IPV4_PAYLOAD + ECHO_ICMP_HEADER]
    mov ecx, ECHO_PAYLOAD_BYTES
    repe cmpsb
    jne .Lecho_bad
    clc
    jmp .Lecho_return
.Lecho_bad:
    stc
.Lecho_return:
    lea rsp, [rsp + 2 * IPV4_BUFFER_BYTES + 8]
    pop r13
    pop rbx
    ret

echo_request:
    ipv4_request_header ECHO_IPV4_BYTES, 0x2631, 1
    .byte 8, 0, 0, 0
    .long ECHO_ID_SEQUENCE
echo_request_payload:
    .ascii "Invariant echo!"
.if . - echo_request_payload != ECHO_PAYLOAD_BYTES
.error "echo fixture payload length does not match its header"
.endif
    .zero IPV4_FRAME_BYTES - (. - echo_request)
