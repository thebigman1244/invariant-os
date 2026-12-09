.equ VM_LIMIT, 0x40000000
.equ VM_PD, 98304
.equ VM_ROOT, VM_PD + 8

# Identity mapping for the initial single-CPU kernel. Leaves have no user bit.
vm_init:
    mov eax, 0x80000000
    cpuid
    cmp eax, 0x80000001
    jb .Lvm_failure
    mov eax, 0x80000001
    cpuid
    bt edx, 20
    jnc .Lvm_failure
    mov rbx, [r12 + CTX_WORKSPACE]
    lea rax, [rbx + WORKSPACE_BYTES]
    cmp rax, VM_LIMIT
    ja .Lvm_failure
    mov rax, [r12 + CTX_KERNEL]
    add rax, KERNEL_PAGES * PAGE_SIZE
    cmp rax, VM_LIMIT
    ja .Lvm_failure

    call vm_zero_frame
    jc .Lvm_failure
    mov [rbx + VM_ROOT], rax
    mov rbp, rax
    call vm_zero_frame
    jc .Lvm_failure
    mov rsi, rax
    or rax, 3
    mov [rbp], rax
    call vm_zero_frame
    jc .Lvm_failure
    mov [rbx + VM_PD], rax
    mov rdi, rax
    or rax, 3
    mov [rsi], rax
    mov ecx, 512
    movabs rax, 0x8000000000000083
.Lvm_huge:
    stosq
    add rax, 0x200000
    loop .Lvm_huge

    xor edi, edi
    xor esi, esi
    call vm_set_page
    jc .Lvm_failure
    lea rdi, [r12 + STACK_GUARD_OFFSET]
    xor esi, esi
    call vm_set_page
    jc .Lvm_failure

    mov r13, [r12 + CTX_KERNEL]
    mov r14, [r12 + CTX_READ_SIZE]
    add r14, PAGE_SIZE - 1
    and r14, -PAGE_SIZE
    add r14, r13
.Lvm_text:
    mov rdi, r13
    mov esi, 1
    call vm_set_page
    jc .Lvm_failure
    add r13, PAGE_SIZE
    cmp r13, r14
    jb .Lvm_text

    mov ecx, 0xc0000080
    rdmsr
    bts eax, 11  # EFER.NXE
    wrmsr
    mov rax, [rbx + VM_ROOT]
    mov cr3, rax
    mov rax, cr0
    bts rax, 16  # Write protect also at CPL0.
    mov cr0, rax
    clc
    ret
.Lvm_failure:
    stc
    ret

# Return one cleared physical frame from currently mapped conventional memory.
vm_zero_frame:
    push rsi
    call frame_alloc
    pop rsi
    test rax, rax
    jz .Lvm_empty
    mov rdx, rax
    mov rdi, rax
    xor eax, eax
    mov ecx, PAGE_SIZE / 8
    rep stosq
    mov rax, rdx
    clc
    ret
.Lvm_empty:
    stc
    ret

# RDI: aligned identity address. RSI: replacement leaf flags or zero (unmap).
# Bootstrap only. Split the 2 MiB leaf on first use and keep adjacent mappings.
vm_set_page:
    push rbp
    push r13
    push r14
    mov r13, rdi
    mov r14, rsi
    mov rax, [r12 + CTX_WORKSPACE]
    mov rbp, [rax + VM_PD]
    mov rdx, rdi
    shr rdx, 21
    lea rbp, [rbp + rdx*8]
    mov rax, [rbp]
    test al, 0x80
    jz .Lvm_have_pt
    call vm_zero_frame
    jc .Lvm_set_failed
    mov rdx, rax
    mov rdi, rax
    mov rax, r13
    and rax, -0x200000
    or al, 3
    bts rax, 63
    mov ecx, 512
.Lvm_split:
    stosq
    add rax, PAGE_SIZE
    loop .Lvm_split
    mov rax, rdx
    or al, 3
    mov [rbp], rax
.Lvm_have_pt:
    and rax, -PAGE_SIZE
    mov rcx, r13
    shr rcx, 12
    and ecx, 511
    xor edx, edx
    test r14, r14
    cmovnz rdx, r13
    or rdx, r14
    mov [rax + rcx*8], rdx
    clc
    jmp .Lvm_set_done
.Lvm_set_failed:
    stc
.Lvm_set_done:
    pop r14
    pop r13
    pop rbp
    ret
