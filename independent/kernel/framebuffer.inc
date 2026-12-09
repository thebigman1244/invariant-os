# R12 is the handoff; RDI points to the first framebuffer byte in a
# supervisor mapping. Carry means unavailable. Writes only visible pixels.
framebuffer_draw:
    cmp qword ptr [r12 + CTX_FB_BASE], 0
    je .Lframebuffer_unavailable
    test rdi, rdi
    jz .Lframebuffer_unavailable
    test dil, 3
    jnz .Lframebuffer_unavailable
    mov r8d, [r12 + CTX_FB_WIDTH]
    cmp r8d, 3
    jb .Lframebuffer_unavailable
    cmp r8d, FB_MAX_WIDTH
    ja .Lframebuffer_unavailable
    mov r9d, [r12 + CTX_FB_HEIGHT]
    cmp r9d, 4
    jb .Lframebuffer_unavailable
    cmp r9d, FB_MAX_HEIGHT
    ja .Lframebuffer_unavailable
    mov ecx, [r12 + CTX_FB_STRIDE]
    cmp ecx, r8d
    jb .Lframebuffer_unavailable
    cmp ecx, FB_MAX_STRIDE
    ja .Lframebuffer_unavailable
    cmp dword ptr [r12 + CTX_FB_FORMAT], 1
    ja .Lframebuffer_unavailable
    mov eax, ecx
    imul rax, r9
    shl rax, 2
    cmp rax, FB_MAX_BYTES
    ja .Lframebuffer_unavailable
    cmp rax, [r12 + CTX_FB_SIZE]
    jne .Lframebuffer_unavailable
    add rax, rdi
    jc .Lframebuffer_unavailable

    push rbx
    push rbp
    push r13
    push r14
    push r15
    cld
    mov r13, rdi
    lea r14, [rcx * 4]
    mov eax, r8d
    xor edx, edx
    mov ecx, 3
    div ecx
    mov r10d, eax
    mov ebx, r8d
    sub ebx, eax
    sub ebx, eax

    lea ebp, [r9d + r9d * 2]
    shr ebp, 2
    mov r15d, r9d
    sub r15d, ebp
    mov edx, 0x000000ff  # Red in RGB byte order.
    mov esi, 0x0000ff00
    mov r8d, 0x00ff0000
    cmp dword ptr [r12 + CTX_FB_FORMAT], 0
    je .Lframebuffer_color_rows
    xchg edx, r8d
.Lframebuffer_color_rows:
    call framebuffer_draw_rows

    mov ebp, r15d
    mov edx, 0x00ffffff
    mov esi, 0x00808080
    xor r8d, r8d
    call framebuffer_draw_rows
    sfence
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    clc
    ret

.Lframebuffer_unavailable:
    stc
    ret

# EBP rows, R13 row start, R14 pitch in bytes. Write bands whose widths are
# R10D, R10D, EBX with pixels EDX, ESI, R8D, then advance to the next row.
framebuffer_draw_rows:
    mov rdi, r13
    mov ecx, r10d
    mov eax, edx
    rep stosd
    mov ecx, r10d
    mov eax, esi
    rep stosd
    mov ecx, ebx
    mov eax, r8d
    rep stosd
    add r13, r14
    dec ebp
    jnz framebuffer_draw_rows
    ret
