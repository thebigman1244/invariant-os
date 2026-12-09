synthetic_frames_test:
    push r13
    push r14
    push r15
    mov r13d, 48
    lea r15, [rip + overlap]
    lea r14, [rip + overlap_end]
    sub r14, r15
    call frame_init
    jnc .Lsynthetic_failed
    call frame_alloc
    test rax, rax
    jnz .Lsynthetic_failed
    lea r15, [rip + overflow]
    lea r14, [rip + overflow_end]
    sub r14, r15
    call frame_init
    jnc .Lsynthetic_failed
    call frame_alloc
    test rax, rax
    jnz .Lsynthetic_failed
    lea r15, [rip + bounded]
    lea r14, [rip + bounded_end]
    sub r14, r15
    call frame_init
    jc .Lsynthetic_failed
    cmp rax, 3
    jne .Lsynthetic_failed
    call frame_alloc
    cmp rax, 0x100000
    jne .Lsynthetic_failed
    call frame_alloc
    cmp rax, 0x102000
    jne .Lsynthetic_failed
    call frame_alloc
    cmp rax, 0x3ffff000
    jne .Lsynthetic_failed
    call frame_alloc
    test rax, rax
    jnz .Lsynthetic_failed
    call frame_init
    jnc .Lsynthetic_failed
    mov edi, 0x101000
    call frame_free
    jnc .Lsynthetic_failed
    mov edi, 0x103000
    call frame_free
    jnc .Lsynthetic_failed
    mov edi, 0x102000
    call frame_free
    jc .Lsynthetic_failed
    call frame_alloc
    cmp rax, 0x102000
    jne .Lsynthetic_failed
    call frame_alloc
    test rax, rax
    jnz .Lsynthetic_failed
    mov rax, [r12 + CTX_WORKSPACE]
    mov qword ptr [rax + FRAMES_CURSOR_OFFSET], 0
    pop r15
    pop r14
    pop r13
    clc
    ret
.Lsynthetic_failed:
    pop r15
    pop r14
    pop r13
    stc
    ret
.macro desc type, base, pages, attr=0
    .long \type, 0
    .quad \base, 0, \pages, \attr, 0
.endm
overlap:
    desc 7, 0x100000, 3
    desc 2, 0x101000, 1
overlap_end:
overflow:
    desc 7, 0xfffffffffffff000, 1
overflow_end:
bounded:
    desc 7, 0x102000, 1
    desc 2, 0x101000, 1
    desc 7, 0x103000, 1, 0x8000000000000000
    desc 7, 0, 255
    desc 7, 0xff000, 2
    desc 7, 0x3ffff000, 2
    desc 7, 0x50000000, 1
bounded_end:
synthetic_frames_message: .asciz "INV kernel: synthetic frame allocator edge tests passed\r\n"
