.equ HEAP_NEXT, 98320
.equ HEAP_LIMIT, HEAP_NEXT + 8

heap_init:
    call vm_zero_frame
    jc .Lheap_init_done
    mov rdx, [r12 + CTX_WORKSPACE]
    mov [rdx + HEAP_NEXT], rax
    add rax, PAGE_SIZE
    mov [rdx + HEAP_LIMIT], rax
    clc
.Lheap_init_done:
    ret

# RDI: nonzero byte count. Returns a 16-byte-aligned range or zero.
# Early permanent allocations share one frame and have no free operation.
heap_alloc:
    xor eax, eax
    test rdi, rdi
    jz .Lheap_done
    add rdi, 15
    jc .Lheap_done
    and rdi, -16
    mov rdx, [r12 + CTX_WORKSPACE]
    mov rcx, [rdx + HEAP_NEXT]
    add rdi, rcx
    jc .Lheap_done
    cmp rdi, [rdx + HEAP_LIMIT]
    ja .Lheap_done
    mov [rdx + HEAP_NEXT], rdi
    mov rax, rcx
.Lheap_done:
    ret

heap_selftest:
    mov edi, 1
    call heap_alloc
    test rax, rax
    jz .Lheap_fail
    test al, 15
    jnz .Lheap_fail
    mov rbx, rax
    mov edi, PAGE_SIZE
    call heap_alloc
    test rax, rax
    jnz .Lheap_fail
    mov edi, 16
    call heap_alloc
    sub rax, rbx
    cmp rax, 16
    jne .Lheap_fail
    mov rdx, [r12 + CTX_WORKSPACE]
    mov [rdx + HEAP_NEXT], rbx
    clc
    ret
.Lheap_fail:
    stc
    ret
