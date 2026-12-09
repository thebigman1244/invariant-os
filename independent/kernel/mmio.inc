.equ MMIO_VIRTUAL_BASE, 0xffff800000000000
.equ MMIO_PML4_SLOT, 256
.equ MMIO_HUGE_PAGE, 0x200000
.equ MMIO_FRAMEBUFFER_LIMIT, 0x1000000

# Map the framebuffer in a kernel-only upper-half region. RDI is its physical
# address, RSI is its visible byte span. Return the virtual byte address in
# RAX, or zero. User roots omit the upper-half slot.
vm_map_framebuffer:
    test rsi, rsi
    jz .Lmmio_invalid
    cmp rsi, MMIO_FRAMEBUFFER_LIMIT
    ja .Lmmio_invalid
    cmp rdi, VM_LIMIT
    jb .Lmmio_invalid
    mov rax, rdi
    add rax, rsi
    jc .Lmmio_invalid
    shr rax, 32
    jnz .Lmmio_invalid

    push rbx
    push rbp
    push r13
    push r14
    push r15
    mov r13, rdi
    mov r14, rsi
    mov rbx, [r12 + CTX_WORKSPACE]
    mov rbx, [rbx + VM_ROOT]
    cmp qword ptr [rbx + MMIO_PML4_SLOT * 8], 0
    jne .Lmmio_failed
    call vm_zero_frame
    jc .Lmmio_failed
    mov rbp, rax
    call vm_zero_frame
    jc .Lmmio_free_pdpt
    mov r15, rax
    or rax, 3
    mov [rbp], rax

    mov rdi, r15
    mov rax, r13
    and rax, -MMIO_HUGE_PAGE
    and r13, MMIO_HUGE_PAGE - 1
    add r14, r13
    add r14, MMIO_HUGE_PAGE - 1
    shr r14, 21
    mov rcx, r14
    # Supervisor-only, writable, NX, and uncached with the boot PAT.
    or rax, 0x9b
    bts rax, 63
.Lmmio_map:
    stosq
    add rax, MMIO_HUGE_PAGE
    loop .Lmmio_map

    mov rax, rbp
    or rax, 3
    mov [rbx + MMIO_PML4_SLOT * 8], rax
    mov cr3, rbx
    movabs rax, MMIO_VIRTUAL_BASE
    add rax, r13
    jmp .Lmmio_done

.Lmmio_free_pdpt:
    mov rdi, rbp
    call frame_free
.Lmmio_failed:
    xor eax, eax
.Lmmio_done:
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret
.Lmmio_invalid:
    xor eax, eax
    ret
