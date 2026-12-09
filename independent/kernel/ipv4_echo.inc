# Isolated IPv4/ICMP echo probe with a supplied link-layer peer.
# Header and echo processing follow RFC 791 and RFC 792.
.equ ECHO_MAC_BYTES, 6
.equ ECHO_ETH_HEADER, 14
.equ ECHO_IPV4_HEADER, 20
.equ ECHO_ICMP_HEADER, 8
.equ ECHO_PAYLOAD_BYTES, 15
.equ ECHO_ICMP_BYTES, ECHO_ICMP_HEADER + ECHO_PAYLOAD_BYTES
.equ ECHO_IPV4_BYTES, ECHO_IPV4_HEADER + ECHO_ICMP_BYTES
.equ ECHO_ICMP_OFFSET, ECHO_ETH_HEADER + ECHO_IPV4_HEADER
.equ ECHO_ETH_BYTES, 60
.equ ECHO_BUFFER_BYTES, 64
.equ ECHO_GUEST_IP, 0x0a0200c0  # 192.0.2.10, in wire byte order
.equ ECHO_PEER_IP, 0x140200c0   # 192.0.2.20, in wire byte order
.equ ECHO_ID_SEQUENCE, 0x42002301

# RDI points to ECX bytes. AX returns the checksum in host numeric order.
# Include a zero low half when the final network word contains one byte.
network_checksum:
    xor eax, eax
.Lchecksum_word:
    cmp ecx, 2
    jb .Lchecksum_tail
    movzx edx, word ptr [rdi]
    rol dx, 8
    add eax, edx
    add rdi, 2
    sub ecx, 2
    jmp .Lchecksum_word
.Lchecksum_tail:
    test ecx, ecx
    jz .Lchecksum_fold
    movzx edx, byte ptr [rdi]
    shl edx, 8
    add eax, edx
.Lchecksum_fold:
    mov edx, eax
    shr edx, 16
    and eax, 0xffff
    add eax, edx
    cmp eax, 0xffff
    ja .Lchecksum_fold
    xor eax, 0xffff
    ret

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
    sub rsp, 2 * ECHO_BUFFER_BYTES + 8
    mov rbx, rsp
    lea r13, [rsp + ECHO_BUFFER_BYTES]
    mov [rsp + 2 * ECHO_BUFFER_BYTES], rdi
    mov rdi, rbx
    lea rsi, [rip + echo_request]
    mov ecx, ECHO_ETH_BYTES
    cld
    rep movsb
    mov rsi, [rsp + 2 * ECHO_BUFFER_BYTES]
    mov rdi, rbx
    mov ecx, ECHO_MAC_BYTES
    rep movsb

    lea rdi, [rbx + ECHO_ETH_HEADER]
    mov ecx, ECHO_IPV4_HEADER
    call network_checksum
    rol ax, 8
    mov [rbx + ECHO_ETH_HEADER + 10], ax
    lea rdi, [rbx + ECHO_ICMP_OFFSET]
    mov ecx, ECHO_ICMP_BYTES
    call network_checksum
    rol ax, 8
    mov [rbx + ECHO_ICMP_OFFSET + 2], ax

    mov rdi, rbx
    mov esi, ECHO_ETH_BYTES
    mov rdx, r13
    mov ecx, ECHO_BUFFER_BYTES
    call virtio_net_frame_exchange
    jc .Lecho_bad
    cmp rax, ECHO_ETH_HEADER + ECHO_IPV4_BYTES
    jb .Lecho_bad

    lea rsi, [rip + echo_guest_mac]
    mov rdi, r13
    mov ecx, ECHO_MAC_BYTES
    repe cmpsb
    jne .Lecho_bad
    mov rsi, [rsp + 2 * ECHO_BUFFER_BYTES]
    mov ecx, ECHO_MAC_BYTES
    repe cmpsb
    jne .Lecho_bad
    cmp word ptr [rdi], 0x0008
    jne .Lecho_bad
    add rdi, 2  # Skip EtherType to reach the IPv4 header.
    cmp byte ptr [rdi], 0x45
    jne .Lecho_bad
    cmp byte ptr [rdi + 9], 1
    jne .Lecho_bad
    cmp byte ptr [rdi + 8], 0
    je .Lecho_bad
    movzx eax, word ptr [rdi + 2]
    rol ax, 8
    cmp eax, ECHO_IPV4_BYTES
    jne .Lecho_bad
    movzx eax, word ptr [rdi + 6]
    rol ax, 8
    test eax, 0xbfff
    jnz .Lecho_bad
    cmp dword ptr [rdi + 12], ECHO_PEER_IP
    jne .Lecho_bad
    cmp dword ptr [rdi + 16], ECHO_GUEST_IP
    jne .Lecho_bad
    mov ecx, ECHO_IPV4_HEADER
    call network_checksum
    test eax, eax
    jnz .Lecho_bad

    lea rdi, [r13 + ECHO_ICMP_OFFSET]
    cmp word ptr [rdi], 0
    jne .Lecho_bad
    cmp dword ptr [rdi + 4], ECHO_ID_SEQUENCE
    jne .Lecho_bad
    mov ecx, ECHO_ICMP_BYTES
    call network_checksum
    test eax, eax
    jnz .Lecho_bad
    lea rsi, [rip + echo_request_payload]
    lea rdi, [r13 + ECHO_ICMP_OFFSET + ECHO_ICMP_HEADER]
    mov ecx, ECHO_PAYLOAD_BYTES
    repe cmpsb
    jne .Lecho_bad
    clc
    jmp .Lecho_return
.Lecho_bad:
    stc
.Lecho_return:
    lea rsp, [rsp + 2 * ECHO_BUFFER_BYTES + 8]
    pop r13
    pop rbx
    ret

# The ARP probe and IPv4 request represent the same station.
.macro echo_fixture_mac
    .byte 0x52, 0x54, 0, 0x12, 0x34, 0x77
.endm

echo_request:
    .zero ECHO_MAC_BYTES
echo_guest_mac:
    echo_fixture_mac
    .byte 0x08, 0
    .byte 0x45, 0, 0, ECHO_IPV4_BYTES, 0x26, 0x31, 0x40, 0, 64, 1, 0, 0
    .long ECHO_GUEST_IP, ECHO_PEER_IP
    .byte 8, 0, 0, 0
    .long ECHO_ID_SEQUENCE
echo_request_payload:
    .ascii "Invariant echo!"
.if . - echo_request_payload != ECHO_PAYLOAD_BYTES
.error "echo fixture payload length does not match its header"
.endif
    .zero ECHO_ETH_BYTES - (. - echo_request)
