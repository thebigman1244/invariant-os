# A single Ethernet exchange on the legacy Virtio PCI device at 00:06.0.
# OASIS Virtio 1.2 sections 2.7.2, 4.1.4.10, 4.1.5.1.3.1 and 5.1.6.
.equ VN_PCI_ADDRESS, 0x80003000
.equ VN_PCI_ID, 0x10001af4
.equ VN_PCI_COMMAND_IO, 1
.equ VN_PCI_COMMAND_DMA, 4
.equ VN_PCI_COMMAND_INTX_OFF, 0x400

.equ VN_DRIVER_FEATURES, 4
.equ VN_QUEUE_PFN, 8
.equ VN_QUEUE_SIZE, 12
.equ VN_QUEUE_SELECT, 14
.equ VN_QUEUE_NOTIFY, 16
.equ VN_DEVICE_STATUS, 18
.equ VN_ACKNOWLEDGE, 1
.equ VN_DRIVER, 2
.equ VN_DRIVER_OK, 4

.equ VN_RING_ENTRIES, 256
.equ VN_RING_AVAIL, 16 * VN_RING_ENTRIES
.equ VN_RING_USED, (VN_RING_AVAIL + 6 + 2 * VN_RING_ENTRIES + PAGE_SIZE - 1) & -PAGE_SIZE
.equ VN_RING_PAGES, (VN_RING_USED + 6 + 8 * VN_RING_ENTRIES + PAGE_SIZE - 1) / PAGE_SIZE
.equ VN_DESC_NEXT, 1
.equ VN_DESC_WRITE, 2
.equ VN_RESET_POLLS, 1048576
.equ VN_COMPLETION_POLLS, 16777216

.equ VN_RX_QUEUE, 0
.equ VN_TX_QUEUE, 1
.equ VN_HEADER_BYTES, 10
.equ VN_MIN_FRAME_BYTES, 14
.equ VN_MAX_FRAME_BYTES, 1514
.equ VN_RX_PACKET_CAPACITY, 1536
.equ VN_RX_HEADER, 0
.equ VN_RX_PACKET, 16
.equ VN_TX_HEADER, 2048
.equ VN_TX_PACKET, VN_TX_HEADER + 16
.if VN_RX_PACKET + VN_RX_PACKET_CAPACITY > VN_TX_HEADER || VN_TX_PACKET + VN_MAX_FRAME_BYTES > PAGE_SIZE
.error "Virtio Ethernet buffers exceed their DMA page"
.endif

# Stack scratch holds a CPU-only staging copy while the DMA pages are freed.
.equ VN_SOURCE, 0
.equ VN_DESTINATION, 8
.equ VN_TX_BYTES, 16
.equ VN_DEST_CAPACITY, 20
.equ VN_RX_BYTES, 24
.equ VN_FREE_FAILED, 28
.equ VN_RX_COPY, 32
.equ VN_LOCALS, (VN_RX_COPY + VN_MAX_FRAME_BYTES + 15) & -16

# RDI/ESI is a trusted kernel frame and RDX/ECX a trusted output buffer.
# Returns the received byte count in RAX with carry clear. Failure sets
# carry, returns zero, and leaves the caller's destination unchanged.
# Call with interrupts masked. An unconfirmed reset retains the DMA pages.
virtio_net_frame_exchange:
    cmp esi, VN_MIN_FRAME_BYTES
    jb .Lvn_bad_arguments
    cmp esi, VN_MAX_FRAME_BYTES
    ja .Lvn_bad_arguments
    cmp ecx, VN_MIN_FRAME_BYTES
    jb .Lvn_bad_arguments
    test rdi, rdi
    jz .Lvn_bad_arguments
    test rdx, rdx
    jz .Lvn_bad_arguments
    mov eax, esi
    add rax, rdi
    jc .Lvn_bad_arguments
    mov eax, ecx
    add rax, rdx
    jc .Lvn_bad_arguments

    push rbp
    push rbx
    push r13
    push r14
    push r15
    sub rsp, VN_LOCALS
    mov [rsp + VN_SOURCE], rdi
    mov [rsp + VN_DESTINATION], rdx
    mov [rsp + VN_TX_BYTES], esi
    mov [rsp + VN_DEST_CAPACITY], ecx
    mov dword ptr [rsp + VN_RX_BYTES], 0
    mov byte ptr [rsp + VN_FREE_FAILED], 0
    xor r13d, r13d
    xor r14d, r14d
    xor r15d, r15d

    call vn_find_device
    jc .Lvn_failed
    mov ebx, eax
    mov eax, 4
    call vn_pci_read
    mov bp, ax
    or ax, VN_PCI_COMMAND_IO | VN_PCI_COMMAND_INTX_OFF
    and ax, ~VN_PCI_COMMAND_DMA
    out dx, ax
    call vn_reset
    jc .Lvn_stop_without_free

    mov al, VN_ACKNOWLEDGE
    out dx, al
    mov al, VN_ACKNOWLEDGE | VN_DRIVER
    out dx, al
    mov dx, bx
    add dx, VN_DRIVER_FEATURES
    xor eax, eax
    out dx, eax   # No offloads, mergeable RX buffers, EVENT_IDX or ANY_LAYOUT.

    call vn_alloc_ring
    jc .Lvn_cleanup
    mov r13, rax
    call vn_alloc_ring
    jc .Lvn_cleanup
    mov r14, rax
    call vm_zero_frame
    jc .Lvn_cleanup
    mov r15, rax

    mov rdi, r13
    mov eax, VN_RX_QUEUE
    call vn_configure_queue
    jc .Lvn_cleanup
    mov rdi, r14
    mov eax, VN_TX_QUEUE
    call vn_configure_queue
    jc .Lvn_cleanup

    mov rsi, [rsp + VN_SOURCE]
    lea rdi, [r15 + VN_TX_PACKET]
    mov ecx, [rsp + VN_TX_BYTES]
    cld
    rep movsb

    mov rdi, r13
    lea rsi, [r15 + VN_RX_HEADER]
    mov edx, VN_DESC_WRITE
    mov ecx, VN_RX_PACKET_CAPACITY
    call vn_publish_chain
    mov rdi, r14
    lea rsi, [r15 + VN_TX_HEADER]
    xor edx, edx
    mov ecx, [rsp + VN_TX_BYTES]
    call vn_publish_chain

    mov eax, 4
    call vn_pci_read
    or ax, VN_PCI_COMMAND_DMA
    out dx, ax
    in ax, dx
    test ax, VN_PCI_COMMAND_DMA
    jz .Lvn_cleanup
    mov dx, bx
    add dx, VN_DEVICE_STATUS
    mov al, VN_ACKNOWLEDGE | VN_DRIVER | VN_DRIVER_OK
    out dx, al
    in al, dx
    cmp al, VN_ACKNOWLEDGE | VN_DRIVER | VN_DRIVER_OK
    jne .Lvn_cleanup

    mov dx, bx
    add dx, VN_QUEUE_NOTIFY
    mov ax, VN_RX_QUEUE
    out dx, ax
    mov ax, VN_TX_QUEUE
    out dx, ax

    mov rdi, r14
    call vn_wait_used
    jc .Lvn_cleanup         # Legacy TX used length has no reliable meaning.
    mov rdi, r13
    call vn_wait_used
    jc .Lvn_cleanup
    mov eax, [r13 + VN_RING_USED + 8]
    sub eax, VN_HEADER_BYTES
    jc .Lvn_cleanup
    cmp eax, VN_MIN_FRAME_BYTES
    jb .Lvn_cleanup
    cmp eax, VN_MAX_FRAME_BYTES
    ja .Lvn_cleanup
    cmp eax, [rsp + VN_DEST_CAPACITY]
    ja .Lvn_cleanup
    cmp word ptr [r15 + VN_RX_HEADER], 0  # No checksum flags or segmentation.
    jne .Lvn_cleanup
    mov [rsp + VN_RX_BYTES], eax

.Lvn_cleanup:
    call vn_reset
    jc .Lvn_stop_without_free
    call vn_disable_dma
    jc .Lvn_failed
    test r15, r15
    jz .Lvn_free_tx
    lea rsi, [r15 + VN_RX_PACKET]
    lea rdi, [rsp + VN_RX_COPY]
    mov ecx, [rsp + VN_RX_BYTES]
    rep movsb
    mov rdi, r15
    call frame_free
    setc al
    or [rsp + VN_FREE_FAILED], al
.Lvn_free_tx:
    test r14, r14
    jz .Lvn_free_rx
    mov rdi, r14
    call vn_free_ring
    setc al
    or [rsp + VN_FREE_FAILED], al
.Lvn_free_rx:
    test r13, r13
    jz .Lvn_check_result
    mov rdi, r13
    call vn_free_ring
    setc al
    or [rsp + VN_FREE_FAILED], al
.Lvn_check_result:
    cmp byte ptr [rsp + VN_FREE_FAILED], 0
    jne .Lvn_failed
    mov eax, [rsp + VN_RX_BYTES]
    test eax, eax
    jz .Lvn_failed
    mov ecx, eax
    lea rsi, [rsp + VN_RX_COPY]
    mov rdi, [rsp + VN_DESTINATION]
    rep movsb
    clc
    jmp .Lvn_return
.Lvn_stop_without_free:
    call vn_disable_dma
.Lvn_failed:
    xor eax, eax
    stc
.Lvn_return:
    lea rsp, [rsp + VN_LOCALS]
    pop r15
    pop r14
    pop r13
    pop rbx
    pop rbp
    ret
.Lvn_bad_arguments:
    xor eax, eax
    stc
    ret

# Read a dword at an aligned configuration offset in EAX.
vn_pci_read:
    or eax, VN_PCI_ADDRESS
    mov dx, VB_PCI_CONFIG_ADDRESS
    out dx, eax
    mov dx, VB_PCI_CONFIG_DATA
    in eax, dx
    ret

# Require a transitional Ethernet function and BAR0 I/O with MSI-X disabled.
vn_find_device:
    xor eax, eax
    call vn_pci_read
    cmp eax, VN_PCI_ID
    jne .Lvn_pci_bad
    mov eax, 8
    call vn_pci_read
    and eax, 0xffff00ff
    cmp eax, 0x02000000
    jne .Lvn_pci_bad
    mov eax, 4
    call vn_pci_read
    bt eax, 20
    jnc .Lvn_pci_bar
    mov eax, 0x34
    call vn_pci_read
    mov ecx, 48
.Lvn_pci_cap:
    test al, al
    jz .Lvn_pci_bar
    movzx eax, al
    cmp eax, 0x40
    jb .Lvn_pci_bad
    test al, 3
    jnz .Lvn_pci_bad
    call vn_pci_read
    cmp al, 0x11
    jne .Lvn_pci_next_cap
    bt eax, 31
    jc .Lvn_pci_bad
.Lvn_pci_next_cap:
    shr eax, 8
    loop .Lvn_pci_cap
    jmp .Lvn_pci_bad
.Lvn_pci_bar:
    mov eax, 0x10
    call vn_pci_read
    test al, 1
    jz .Lvn_pci_bad
    and eax, -4
    cmp eax, 0x100
    jb .Lvn_pci_bad
    cmp eax, 0xffe0
    ja .Lvn_pci_bad
    clc
    ret
.Lvn_pci_bad:
    stc
    ret

vn_reset:
    mov dx, bx
    add dx, VN_DEVICE_STATUS
    xor eax, eax
    out dx, al
    mov ecx, VN_RESET_POLLS
.Lvn_reset_poll:
    in al, dx
    test al, al
    jz .Lvn_reset_done
    pause
    loop .Lvn_reset_poll
    stc
    ret
.Lvn_reset_done:
    clc
    ret

# Drop bus mastering even if firmware enabled it before the fixture.
vn_disable_dma:
    mov eax, 4
    call vn_pci_read
    mov ax, bp
    and ax, ~VN_PCI_COMMAND_DMA
    out dx, ax
    in ax, dx
    bt ax, 2
    ret

# A size-256 legacy ring spans three adjacent pages. Fail closed if the
# allocator returns an interrupted physical run. Nothing is published yet.
vn_alloc_ring:
    push rbx
    push rbp
    sub rsp, 8
    call vm_zero_frame
    jc .Lvn_alloc_failed
    mov rbx, rax
    mov ebp, 1
.Lvn_alloc_next:
    call vm_zero_frame
    jc .Lvn_release_partial
    mov ecx, ebp
    shl rcx, 12
    add rcx, rbx
    cmp rax, rcx
    jne .Lvn_release_other
    inc ebp
    cmp ebp, VN_RING_PAGES
    jb .Lvn_alloc_next
    mov rax, rbx
    clc
    jmp .Lvn_alloc_return
.Lvn_release_other:
    mov rdi, rax
    call frame_free
.Lvn_release_partial:
    mov rdi, rbx
    mov esi, ebp
    call vn_free_pages
.Lvn_alloc_failed:
    stc
.Lvn_alloc_return:
    lea rsp, [rsp + 8]
    pop rbp
    pop rbx
    ret

vn_free_ring:
    mov esi, VN_RING_PAGES
vn_free_pages:
    push rbx
    push rbp
    sub rsp, 8
    mov byte ptr [rsp], 0
    mov rbx, rdi
    mov ebp, esi
.Lvn_free_page:
    dec ebp
    mov edi, ebp
    shl rdi, 12
    add rdi, rbx
    call frame_free
    setc al
    or [rsp], al
    test ebp, ebp
    jnz .Lvn_free_page
    shr byte ptr [rsp], 1
    lea rsp, [rsp + 8]
    pop rbp
    pop rbx
    ret

# AX identifies a queue. RDI is its identity-mapped split ring.
vn_configure_queue:
    mov dx, bx
    add dx, VN_QUEUE_SELECT
    out dx, ax
    mov dx, bx
    add dx, VN_QUEUE_SIZE
    in ax, dx
    cmp ax, VN_RING_ENTRIES
    jne .Lvn_queue_bad
    mov dx, bx
    add dx, VN_QUEUE_PFN
    in eax, dx
    test eax, eax
    jnz .Lvn_queue_bad
    mov rax, rdi
    shr rax, 12
    out dx, eax
    clc
    ret
.Lvn_queue_bad:
    stc
    ret

# A chain starts with the 10-byte legacy header. Frame data is a second
# descriptor. RDI is the ring, RSI the header address, EDX its WRITE flag,
# and ECX the capacity of the packet buffer starting at RSI+16.
vn_publish_chain:
    mov [rdi], rsi
    mov dword ptr [rdi + 8], VN_HEADER_BYTES
    mov eax, edx
    or eax, (1 << 16) | VN_DESC_NEXT
    mov [rdi + 12], eax
    add rsi, 16
    mov [rdi + 16], rsi
    mov [rdi + 24], ecx
    mov [rdi + 28], edx
    mov word ptr [rdi + VN_RING_AVAIL], 1  # Suppress used interrupts.
    sfence
    mov word ptr [rdi + VN_RING_AVAIL + 2], 1
    mfence
    ret

# Only one chain with head descriptor 0 was submitted.
vn_wait_used:
    mov ecx, VN_COMPLETION_POLLS
.Lvn_used_poll:
    movzx eax, word ptr [rdi + VN_RING_USED + 2]
    test eax, eax
    jnz .Lvn_used_seen
    pause
    loop .Lvn_used_poll
    stc
    ret
.Lvn_used_seen:
    cmp eax, 1
    jne .Lvn_used_bad
    lfence
    cmp dword ptr [rdi + VN_RING_USED + 4], 0
    jne .Lvn_used_bad
    clc
    ret
.Lvn_used_bad:
    stc
    ret

.if INVARIANT_TEST == 26
.equ VN_FRAME_BYTES, 60

# Profile 26 expects both an exact transmit frame and an exact peer reply.
virtio_net_exchange:
    sub rsp, 72
    lea rdi, [rip + vn_transmit_frame]
    mov esi, VN_FRAME_BYTES
    mov rdx, rsp
    mov ecx, VN_FRAME_BYTES
    call virtio_net_frame_exchange
    jc .Lvn_fixture_failed
    cmp eax, VN_FRAME_BYTES
    jne .Lvn_fixture_failed
    lea rsi, [rip + vn_receive_frame]
    mov rdi, rsp
    mov ecx, VN_FRAME_BYTES
    repe cmpsb
    jne .Lvn_fixture_failed
    clc
    jmp .Lvn_fixture_return
.Lvn_fixture_failed:
    stc
.Lvn_fixture_return:
    lea rsp, [rsp + 72]
    ret

vn_transmit_frame:
    .byte 0x02, 0x00, 0x00, 0x00, 0x00, 0x01
    .byte 0x52, 0x54, 0x00, 0x12, 0x34, 0x77
    .byte 0x88, 0xb5
    .ascii "INVARIANT-TX-26"
    .zero VN_FRAME_BYTES - (. - vn_transmit_frame)
vn_receive_frame:
    .byte 0x52, 0x54, 0x00, 0x12, 0x34, 0x77
    .byte 0x02, 0x00, 0x00, 0x00, 0x00, 0x01
    .byte 0x88, 0xb5
    .ascii "INVARIANT-RX-26"
    .zero VN_FRAME_BYTES - (. - vn_receive_frame)
virtio_net_test_message: .asciz "INV net: verified isolated Ethernet exchange\r\n"
.endif
