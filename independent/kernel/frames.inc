.equ FRAME_MIN_ADDRESS, 0x100000
.equ FRAME_LIMIT, 0x40000000
.equ FRAME_FIRST_PAGE, FRAME_MIN_ADDRESS / PAGE_SIZE
.equ FRAME_BITMAP_BYTES, FRAME_LIMIT / PAGE_SIZE / 8
.equ FRAME_BITMAP_WORDS, FRAME_BITMAP_BYTES / 8
.equ FRAMES_ELIGIBLE_OFFSET, 16384
.equ FRAMES_BUSY_OFFSET, FRAMES_ELIGIBLE_OFFSET + FRAME_BITMAP_BYTES
.equ FRAMES_CURSOR_OFFSET, FRAMES_BUSY_OFFSET + FRAME_BITMAP_BYTES
.equ FRAMES_OWNED_OFFSET, FRAMES_CURSOR_OFFSET + 8

# Single-CPU initialization. R12 is the handoff record. R13 is the descriptor
# stride, R14 the map length, and R15 its base. Returns eligible pages in RAX
# with carry clear, or carry set on an invalid map or repeated initialization.
frame_init:
    mov rdx, [r12 + CTX_WORKSPACE]
    cmp qword ptr [rdx + FRAMES_CURSOR_OFFSET], 0
    jne .Lframes_invalid
    cmp r13, 40
    jb .Lframes_invalid
    test r14, r14
    jz .Lframes_invalid
    cmp r14, MAP_CAPACITY
    ja .Lframes_invalid
    mov rax, r15
    add rax, r14
    jc .Lframes_invalid
    mov rax, r14
    xor edx, edx
    div r13
    test rdx, rdx
    jnz .Lframes_invalid

    mov rdx, [r12 + CTX_WORKSPACE]
    lea r8, [rdx + FRAMES_ELIGIBLE_OFFSET]
    lea r9, [rdx + FRAMES_BUSY_OFFSET]
    mov rdi, r8
    xor eax, eax
    mov ecx, 2 * FRAME_BITMAP_WORDS
    cld
    rep stosq
    mov r10, r15
    mov r11, r14
    xor esi, esi

.Lframes_descriptor:
    mov rdi, [r10 + 8]
    test edi, PAGE_SIZE - 1
    jnz .Lframes_invalid
    mov rax, [r10 + 24]
    test rax, rax
    jz .Lframes_invalid
    mov rcx, rax
    shr rcx, 52
    jnz .Lframes_invalid
    shl rax, 12
    add rax, rdi
    jc .Lframes_invalid
    cmp rdi, FRAME_LIMIT
    jae .Lframes_next_descriptor
    mov edx, FRAME_LIMIT
    cmp rax, rdx
    cmova rax, rdx
    shr rdi, 12
    shr rax, 12
    mov rcx, rdi

    # The busy bitmap tracks every seen frame during initialization. Overlap
    # between two descriptors below FRAME_LIMIT invalidates the entire map.
.Lframes_seen:
    bts qword ptr [r9], rcx
    jc .Lframes_invalid
    inc rcx
    cmp rcx, rax
    jb .Lframes_seen

    cmp dword ptr [r10], 7  # EfiConventionalMemory
    jne .Lframes_next_descriptor
    test byte ptr [r10 + 39], 0x80  # EFI_MEMORY_RUNTIME
    jnz .Lframes_next_descriptor
    mov edx, FRAME_FIRST_PAGE
    cmp rdi, rdx
    cmovb rdi, rdx
    cmp rdi, rax
    jae .Lframes_next_descriptor
    mov rdx, rax
    sub rdx, rdi
    add rsi, rdx
.Lframes_mark_eligible:
    bts qword ptr [r8], rdi
    inc rdi
    cmp rdi, rax
    jb .Lframes_mark_eligible

.Lframes_next_descriptor:
    add r10, r13
    sub r11, r13
    jnz .Lframes_descriptor

    mov rdi, r9
    xor eax, eax
    mov ecx, FRAME_BITMAP_WORDS
    rep stosq
    mov rax, [r12 + CTX_WORKSPACE]
    mov qword ptr [rax + FRAMES_CURSOR_OFFSET], FRAME_FIRST_PAGE / 64
    mov qword ptr [rax + FRAMES_OWNED_OFFSET], 0
    mov rax, rsi
    clc
    ret

.Lframes_invalid:
    xor eax, eax
    stc
    ret

# Returns the physical address of an owned frame, or zero when none are
# available. Call with interrupts disabled. Mapping and zeroing are separate.
frame_alloc:
    mov r8, [r12 + CTX_WORKSPACE]
    mov rdx, [r8 + FRAMES_CURSOR_OFFSET]
    test rdx, rdx
    jz .Lframes_exhausted

.Lframes_search:
    cmp rdx, FRAME_BITMAP_WORDS
    jae .Lframes_save_exhausted
    mov rax, [r8 + rdx * 8 + FRAMES_BUSY_OFFSET]
    not rax
    and rax, [r8 + rdx * 8 + FRAMES_ELIGIBLE_OFFSET]
    jnz .Lframes_claim
    inc rdx
    jmp .Lframes_search

.Lframes_claim:
    bsf rcx, rax
    bts qword ptr [r8 + rdx * 8 + FRAMES_BUSY_OFFSET], rcx
    inc qword ptr [r8 + FRAMES_OWNED_OFFSET]
    mov [r8 + FRAMES_CURSOR_OFFSET], rdx
    shl rdx, 6
    lea rax, [rdx + rcx]
    shl rax, 12
    ret

.Lframes_save_exhausted:
    mov [r8 + FRAMES_CURSOR_OFFSET], rdx
.Lframes_exhausted:
    xor eax, eax
    ret

# RDI is a physical frame address returned by frame_alloc. Carry denotes a
# rejected unaligned, reserved, out-of-range, or already-released address.
frame_free:
    test edi, PAGE_SIZE - 1
    jnz .Lframes_reject_free
    cmp rdi, FRAME_MIN_ADDRESS
    jb .Lframes_reject_free
    cmp rdi, FRAME_LIMIT
    jae .Lframes_reject_free
    mov r8, [r12 + CTX_WORKSPACE]
    mov rdx, [r8 + FRAMES_CURSOR_OFFSET]
    test rdx, rdx
    jz .Lframes_reject_free
    mov rax, rdi
    shr rax, 12
    bt qword ptr [r8 + FRAMES_ELIGIBLE_OFFSET], rax
    jnc .Lframes_reject_free
    btr qword ptr [r8 + FRAMES_BUSY_OFFSET], rax
    jnc .Lframes_reject_free
    dec qword ptr [r8 + FRAMES_OWNED_OFFSET]
    shr rax, 6
    cmp rax, rdx
    jae .Lframes_freed
    mov [r8 + FRAMES_CURSOR_OFFSET], rax
.Lframes_freed:
    clc
    ret
.Lframes_reject_free:
    stc
    ret

# Count owned frames while interrupts are disabled.
frame_owned:
    mov rax, [r12 + CTX_WORKSPACE]
    mov rax, [rax + FRAMES_OWNED_OFFSET]
    ret

# Checks the active allocator through its public calls. Requires an identity
# map for eligible frames. Carry set is a fatal bootstrap consistency failure.
frame_self_test:
    push rbx
    push rbp
    sub rsp, 8
    call frame_alloc
    test rax, rax
    jz .Lframes_test_failed
    mov rbx, rax
    call frame_alloc
    test rax, rax
    jz .Lframes_test_failed
    cmp rax, rbx
    je .Lframes_test_failed
    mov rbp, rax
    mov qword ptr [rbx], 0x49564631
    mov qword ptr [rbp], 0x49564632
    cmp qword ptr [rbx], 0x49564631
    jne .Lframes_test_failed
    cmp qword ptr [rbp], 0x49564632
    jne .Lframes_test_failed

    lea rdi, [rbx + 1]
    call frame_free
    jnc .Lframes_test_failed
    mov edi, FRAME_MIN_ADDRESS - PAGE_SIZE
    call frame_free
    jnc .Lframes_test_failed
    mov edi, FRAME_LIMIT
    call frame_free
    jnc .Lframes_test_failed
    mov rdi, rbx
    call frame_free
    jc .Lframes_test_failed
    call frame_free
    jnc .Lframes_test_failed
    call frame_alloc
    cmp rax, rbx
    jne .Lframes_test_failed
    mov qword ptr [rbx], 0
    mov qword ptr [rbp], 0
    mov rdi, rbx
    call frame_free
    jc .Lframes_test_failed
    mov rdi, rbp
    call frame_free
    jc .Lframes_test_failed
    add rsp, 8
    pop rbp
    pop rbx
    clc
    ret
.Lframes_test_failed:
    add rsp, 8
    pop rbp
    pop rbx
    stc
    ret
