# Fixed-neighbor Ethernet and option-free IPv4 for the isolated probes.
.equ ETH_MAC_BYTES, 6
.equ ETH_HEADER_BYTES, 14
.equ IPV4_HEADER_BYTES, 20
.equ IPV4_PAYLOAD, ETH_HEADER_BYTES + IPV4_HEADER_BYTES
.equ IPV4_FRAME_BYTES, 60
.equ IPV4_BUFFER_BYTES, 64
.equ IPV4_GUEST_IP, 0x0a0200c0  # 192.0.2.10 in wire byte order
.equ IPV4_PEER_IP, 0x140200c0   # 192.0.2.20 in wire byte order

.macro network_fixture_mac
    .byte 0x52, 0x54, 0, 0x12, 0x34, 0x77
.endm

network_guest_mac:
    network_fixture_mac

# The caller fills the destination MAC and the checksum after copying.
.macro ipv4_request_header size, identification, protocol
    .zero ETH_MAC_BYTES
    network_fixture_mac
    .byte 0x08, 0
    .byte 0x45, 0, (\size >> 8), (\size & 0xff)
    .byte (\identification >> 8), (\identification & 0xff), 0x40, 0
    .byte 64, \protocol, 0, 0
    .long IPV4_GUEST_IP, IPV4_PEER_IP
.endm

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

# RDI is a writable frame template, RSI the six-byte destination MAC.
ipv4_prepare_request:
    push rdi
    cld
    mov ecx, ETH_MAC_BYTES
    rep movsb
    mov rdi, [rsp]
    add rdi, ETH_HEADER_BYTES
    mov ecx, IPV4_HEADER_BYTES
    call network_checksum
    rol ax, 8
    pop rdi
    mov [rdi + ETH_HEADER_BYTES + 10], ax
    ret

# RDI frame, RSI peer MAC, EDX received size, ECX expected IPv4 total
# length, and R8B expected transport protocol. Carry set on rejection.
ipv4_validate_reply:
    cmp ecx, IPV4_HEADER_BYTES
    jb .Lipv4_reply_bad
    lea eax, [rcx + ETH_HEADER_BYTES]
    cmp edx, eax
    jb .Lipv4_reply_bad
    mov r9d, ecx
    mov r10, rsi
    lea rsi, [rip + network_guest_mac]
    mov ecx, ETH_MAC_BYTES
    cld
    repe cmpsb
    jne .Lipv4_reply_bad
    mov rsi, r10
    mov ecx, ETH_MAC_BYTES
    repe cmpsb
    jne .Lipv4_reply_bad
    cmp word ptr [rdi], 0x0008
    jne .Lipv4_reply_bad
    add rdi, 2

    cmp byte ptr [rdi], 0x45
    jne .Lipv4_reply_bad
    cmp [rdi + 9], r8b
    jne .Lipv4_reply_bad
    cmp byte ptr [rdi + 8], 0
    je .Lipv4_reply_bad
    movzx eax, word ptr [rdi + 2]
    rol ax, 8
    cmp eax, r9d
    jne .Lipv4_reply_bad
    movzx eax, word ptr [rdi + 6]
    rol ax, 8
    test eax, 0xbfff
    jnz .Lipv4_reply_bad
    cmp dword ptr [rdi + 12], IPV4_PEER_IP
    jne .Lipv4_reply_bad
    cmp dword ptr [rdi + 16], IPV4_GUEST_IP
    jne .Lipv4_reply_bad
    sub rsp, 8
    mov ecx, IPV4_HEADER_BYTES
    call network_checksum
    add rsp, 8
    test eax, eax
    jnz .Lipv4_reply_bad
    clc
    ret
.Lipv4_reply_bad:
    stc
    ret
