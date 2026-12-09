# Legacy Virtio PCI split ring, device 00:05.0 in the QEMU q35 profile.
# Call from the single-CPU kernel with interrupts disabled. DMA only accesses
# the reserved driver workspace, never the caller's buffer.
#
# OASIS Virtio 1.2 sections 2.7.2, 4.1.4.10, 4.1.5.1.3.1 and 5.2.
.equ VB_PCI_ADDRESS, 0x80002800
.equ VB_PCI_CONFIG_ADDRESS, 0xcf8
.equ VB_PCI_CONFIG_DATA, 0xcfc
.equ VB_PCI_ID, 0x10011af4

.equ VB_FEATURES, 0
.equ VB_DRIVER_FEATURES, 4
.equ VB_QUEUE_PFN, 8
.equ VB_QUEUE_SIZE, 12
.equ VB_QUEUE_SELECT, 14
.equ VB_QUEUE_NOTIFY, 16
.equ VB_DEVICE_STATUS, 18
.equ VB_CAPACITY_LOW, 20
.equ VB_CAPACITY_HIGH, 24
.equ VB_FEATURE_RO, 1 << 5
.equ VB_FEATURE_FLUSH, 1 << 9

.equ VB_SECTOR_SIZE, 512
.equ VB_REQUEST_READ, 0
.equ VB_REQUEST_WRITE, 1
.equ VB_REQUEST_FLUSH, 4
.equ VB_DESC_NEXT, 1
.equ VB_DESC_WRITE, 2
.equ VB_POLL_BUDGET, 1048576

.equ VB_WORKSPACE, 114688
.equ VB_RING_BYTES, 12288
.equ VB_IO_BASE, VB_RING_BYTES
.equ VB_INITIALIZED, VB_IO_BASE + 2
.equ VB_FAILED, VB_INITIALIZED + 1
.equ VB_NEGOTIATED, VB_FAILED + 1
.equ VB_CAPACITY, VB_NEGOTIATED + 4
.equ VB_QUEUE_MASK, VB_CAPACITY + 8
.equ VB_NEXT_USED, VB_QUEUE_MASK + 2
.equ VB_AVAILABLE, VB_NEXT_USED + 4
.equ VB_USED, VB_AVAILABLE + 8
.equ VB_HEADER, VB_USED + 8
.equ VB_COMPLETION, VB_HEADER + 16
.equ VB_BOUNCE, VB_RING_BYTES + 512
.equ VB_TEST_DATA, VB_BOUNCE + VB_SECTOR_SIZE

# Read a dword at an aligned PCI configuration offset in EAX.
vb_pci_read:
    or eax, VB_PCI_ADDRESS
    mov dx, VB_PCI_CONFIG_ADDRESS
    out dx, eax
    mov dx, VB_PCI_CONFIG_DATA
    in eax, dx
    ret

# Reject an enabled MSI-X interface rather than assuming the legacy layout is
# unchanged. Bound the capability traversal even for a cyclic list.
vb_check_pci:
    xor eax, eax
    call vb_pci_read
    cmp eax, VB_PCI_ID
    jne .Lvb_pci_bad
    mov eax, 8
    call vb_pci_read
    test al, al
    jnz .Lvb_pci_bad
    mov eax, 4
    call vb_pci_read
    bt eax, 20
    jnc .Lvb_pci_ok
    mov eax, 0x34
    call vb_pci_read
    mov ecx, 48
.Lvb_capability:
    test al, al
    jz .Lvb_pci_ok
    movzx eax, al
    cmp eax, 0x40
    jb .Lvb_pci_bad
    test al, 3
    jnz .Lvb_pci_bad
    call vb_pci_read
    cmp al, 0x11
    jne .Lvb_capability_next
    bt eax, 31
    jc .Lvb_pci_bad
.Lvb_capability_next:
    shr eax, 8
    loop .Lvb_capability
.Lvb_pci_bad:
    stc
    ret
.Lvb_pci_ok:
    clc
    ret

# Initialize queue 0. RAX returns capacity in sectors, CF reports failure.
virtio_block_init:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    add rbx, VB_WORKSPACE
    cmp byte ptr [rbx + VB_FAILED], 0
    jne .Lvb_init_failure
    cmp byte ptr [rbx + VB_INITIALIZED], 0
    jne .Lvb_init_ready
    call vb_check_pci
    jc .Lvb_init_failure
    mov eax, 0x10
    call vb_pci_read
    test al, 1
    jz .Lvb_init_failure
    and eax, -4
    cmp eax, 0x100
    jb .Lvb_init_failure
    cmp eax, 0xffe4
    ja .Lvb_init_failure
    mov [rbx + VB_IO_BASE], ax

    # Enable I/O and DMA. Disable PCI INTx and leave PCI status untouched.
    mov eax, 4
    call vb_pci_read
    or ax, 0x405
    out dx, ax
    call vb_reset
    jc .Lvb_init_fatal

    mov al, 1
    out dx, al
    mov al, 3
    out dx, al

    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_FEATURES
    in eax, dx
    and eax, VB_FEATURE_RO | VB_FEATURE_FLUSH
    mov [rbx + VB_NEGOTIATED], eax
    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_DRIVER_FEATURES
    out dx, eax

    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_QUEUE_SELECT
    xor eax, eax
    out dx, ax
    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_QUEUE_SIZE
    in ax, dx
    movzx eax, ax
    cmp eax, 4
    jb .Lvb_init_fatal
    cmp eax, 256
    ja .Lvb_init_fatal
    lea ecx, [rax - 1]
    test eax, ecx
    jnz .Lvb_init_fatal
    mov [rbx + VB_QUEUE_MASK], cx

    # Desc table: 16*n. Avail: 6+2*n. Used: align the preceding byte count.
    mov ecx, eax
    shl ecx, 4
    lea r8, [rbx + rcx]
    mov [rbx + VB_AVAILABLE], r8
    lea ecx, [rcx + rax * 2 + 6 + 4095]
    and ecx, -4096
    lea r8, [rbx + rcx]
    mov [rbx + VB_USED], r8

    mov rdi, rbx
    xor eax, eax
    mov ecx, VB_RING_BYTES / 8
    cld
    rep stosq
    mov r8, [rbx + VB_AVAILABLE]
    mov word ptr [r8], 1  # Suppress used interrupts in addition to PCI INTx.
    mov word ptr [rbx + VB_NEXT_USED], 0

    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_QUEUE_PFN
    mov rax, rbx
    shr rax, 12
    out dx, eax

    # Legacy config has no generation register. Accept two matching reads.
    mov ecx, 16
.Lvb_capacity_retry:
    call vb_read_capacity
    mov r8, rax
    call vb_read_capacity
    cmp rax, r8
    je .Lvb_capacity_stable
    loop .Lvb_capacity_retry
    jmp .Lvb_init_fatal
.Lvb_capacity_stable:
    test rax, rax
    jz .Lvb_init_fatal
    mov [rbx + VB_CAPACITY], rax
    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_DEVICE_STATUS
    mov al, 7
    out dx, al
    in al, dx
    and al, 0xc7
    cmp al, 7
    jne .Lvb_init_fatal
    mov byte ptr [rbx + VB_INITIALIZED], 1
.Lvb_init_ready:
    mov rax, [rbx + VB_CAPACITY]
    clc
    pop rbx
    ret
.Lvb_init_fatal:
    call vb_disable
.Lvb_init_failure:
    xor eax, eax
    stc
    pop rbx
    ret

vb_read_capacity:
    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_CAPACITY_LOW
    in eax, dx
    mov r9d, eax
    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_CAPACITY_HIGH
    in eax, dx
    shl rax, 32
    or rax, r9
    ret

vb_reset:
    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_DEVICE_STATUS
    xor eax, eax
    out dx, al
    mov ecx, VB_POLL_BUDGET
.Lvb_reset_wait:
    in al, dx
    test al, al
    jz .Lvb_reset_done
    pause
    loop .Lvb_reset_wait
    stc
    ret
.Lvb_reset_done:
    clc
    ret

# On timeout or a malformed completion, retire the queue for this boot.
vb_disable:
    mov byte ptr [rbx + VB_FAILED], 1
    mov byte ptr [rbx + VB_INITIALIZED], 0
    jmp vb_reset

# Read into or write from RSI, a kernel-owned 512-byte buffer. RDI is the LBA.
virtio_block_read:
    xor eax, eax
    jmp vb_submit
virtio_block_write:
    mov eax, VB_REQUEST_WRITE
    jmp vb_submit
# Flush requires the negotiated device feature.
virtio_block_flush:
    xor edi, edi
    xor esi, esi
    mov eax, VB_REQUEST_FLUSH

vb_submit:
    push rbx
    push r13
    push r14
    mov rbx, [r12 + CTX_WORKSPACE]
    add rbx, VB_WORKSPACE
    cmp byte ptr [rbx + VB_INITIALIZED], 1
    jne .Lvb_request_failed
    mov r13, rsi
    mov r14d, eax
    cmp r14d, VB_REQUEST_FLUSH
    jne .Lvb_request_range
    test dword ptr [rbx + VB_NEGOTIATED], VB_FEATURE_FLUSH
    jz .Lvb_request_failed
    jmp .Lvb_header
.Lvb_request_range:
    test r13, r13
    jz .Lvb_request_failed
    cmp rdi, [rbx + VB_CAPACITY]
    jae .Lvb_request_failed
    cmp r14d, VB_REQUEST_WRITE
    jne .Lvb_header
    test dword ptr [rbx + VB_NEGOTIATED], VB_FEATURE_RO
    jnz .Lvb_request_failed
.Lvb_header:
    mov [rbx + VB_HEADER], r14d
    mov dword ptr [rbx + VB_HEADER + 4], 0
    mov [rbx + VB_HEADER + 8], rdi
    mov byte ptr [rbx + VB_COMPLETION], 0xff
    cld
    cmp r14d, VB_REQUEST_WRITE
    jne .Lvb_chain
    mov rsi, r13
    lea rdi, [rbx + VB_BOUNCE]
    mov ecx, VB_SECTOR_SIZE / 8
    rep movsq

.Lvb_chain:
    lea rax, [rbx + VB_HEADER]
    mov [rbx], rax
    mov dword ptr [rbx + 8], 16
    mov word ptr [rbx + 12], VB_DESC_NEXT
    mov word ptr [rbx + 14], 1
    lea r8, [rbx + 16]
    cmp r14d, VB_REQUEST_FLUSH
    je .Lvb_status_desc
    lea rax, [rbx + VB_BOUNCE]
    mov [r8], rax
    mov dword ptr [r8 + 8], VB_SECTOR_SIZE
    mov eax, VB_DESC_NEXT
    test r14d, r14d
    jnz .Lvb_data_flags
    or eax, VB_DESC_WRITE
.Lvb_data_flags:
    mov [r8 + 12], ax
    mov word ptr [r8 + 14], 2
    add r8, 16
.Lvb_status_desc:
    lea rax, [rbx + VB_COMPLETION]
    mov [r8], rax
    mov dword ptr [r8 + 8], 1
    mov word ptr [r8 + 12], VB_DESC_WRITE
    mov word ptr [r8 + 14], 0

    mov r8, [rbx + VB_AVAILABLE]
    movzx eax, word ptr [r8 + 2]
    mov ecx, eax
    and cx, [rbx + VB_QUEUE_MASK]
    mov word ptr [r8 + 4 + rcx * 2], 0
    sfence
    inc eax
    mov [r8 + 2], ax
    sfence
    mov dx, [rbx + VB_IO_BASE]
    add dx, VB_QUEUE_NOTIFY
    xor eax, eax
    out dx, ax

    mov r8, [rbx + VB_USED]
    movzx r9d, word ptr [rbx + VB_NEXT_USED]
    mov ecx, VB_POLL_BUDGET
.Lvb_wait_completion:
    movzx eax, word ptr [r8 + 2]
    cmp eax, r9d
    jne .Lvb_used
    pause
    loop .Lvb_wait_completion
    jmp .Lvb_request_fatal
.Lvb_used:
    lfence
    lea ecx, [r9d + 1]
    cmp ax, cx
    jne .Lvb_request_fatal
    mov [rbx + VB_NEXT_USED], ax
    and r9w, [rbx + VB_QUEUE_MASK]
    cmp dword ptr [r8 + 4 + r9 * 8], 0
    jne .Lvb_request_fatal
    cmp byte ptr [rbx + VB_COMPLETION], 0
    jne .Lvb_request_failed

    mov ecx, 1
    test r14d, r14d
    jnz .Lvb_length
    add ecx, VB_SECTOR_SIZE
.Lvb_length:
    cmp [r8 + 8 + r9 * 8], ecx
    jne .Lvb_request_fatal
    test r14d, r14d
    jnz .Lvb_request_done
    lea rsi, [rbx + VB_BOUNCE]
    mov rdi, r13
    mov ecx, VB_SECTOR_SIZE / 8
    rep movsq
.Lvb_request_done:
    clc
    jmp .Lvb_request_return
.Lvb_request_fatal:
    call vb_disable
.Lvb_request_failed:
    stc
.Lvb_request_return:
    pop r14
    pop r13
    pop rbx
    ret

# Test-only. The caller supplies a disposable disk with the fixture at LBA 1.
# Writes only LBA 2, and checks the result through a fresh device request.
virtio_block_self_test:
    push rbx
    push r13
    push r14
    call virtio_block_init
    jc .Lvb_test_failed
    cmp rax, 3
    jb .Lvb_test_failed
    mov r14, rax
    mov rbx, [r12 + CTX_WORKSPACE]
    lea r13, [rbx + VB_WORKSPACE + VB_TEST_DATA]
    mov rdi, r14
    mov rsi, r13
    call virtio_block_read
    jnc .Lvb_test_failed
    mov edi, 1
    mov rsi, r13
    call virtio_block_read
    jc .Lvb_test_failed

    xor ecx, ecx
.Lvb_test_input:
    mov eax, ecx
    xor al, 0x5a
    cmp [r13 + rcx], al
    jne .Lvb_test_failed
    mov eax, ecx
    xor al, 0xa5
    mov [r13 + rcx], al
    inc ecx
    cmp ecx, VB_SECTOR_SIZE
    jb .Lvb_test_input

    mov edi, 2
    mov rsi, r13
    call virtio_block_write
    jc .Lvb_test_failed
    call virtio_block_flush
    jc .Lvb_test_failed

    mov rdi, r13
    xor eax, eax
    mov ecx, VB_SECTOR_SIZE / 8
    rep stosq
    mov edi, 2
    mov rsi, r13
    call virtio_block_read
    jc .Lvb_test_failed
    xor ecx, ecx
.Lvb_test_output:
    mov eax, ecx
    xor al, 0xa5
    cmp [r13 + rcx], al
    jne .Lvb_test_failed
    inc ecx
    cmp ecx, VB_SECTOR_SIZE
    jb .Lvb_test_output
    clc
    jmp .Lvb_test_return
.Lvb_test_failed:
    stc
.Lvb_test_return:
    pop r14
    pop r13
    pop rbx
    ret
