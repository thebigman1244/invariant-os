.equ POINTER_STATE, IPC_SLOTS + IPC_CAPACITY * 4
.equ POINTER_X, 0
.equ POINTER_Y, 4
.equ POINTER_VISIBLE, 8
.equ POINTER_BACKING, 16
.equ POINTER_WIDTH, 12
.equ POINTER_HEIGHT, 16
.if POINTER_STATE + POINTER_BACKING + POINTER_WIDTH * POINTER_HEIGHT * 4 > VOLUME_STATE
.error "console pointer backing exceeds the space below volume state"
.endif

# The hotspot starts at screen center. The arrow appears on the first motion.
console_pointer_init:
    mov eax, [r12 + CTX_FB_WIDTH]
    shr eax, 1
    mov [rbx + POINTER_STATE + POINTER_X], eax
    mov eax, [r12 + CTX_FB_HEIGHT]
    shr eax, 1
    mov [rbx + POINTER_STATE + POINTER_Y], eax
    mov byte ptr [rbx + POINTER_STATE + POINTER_VISIBLE], 0
    jmp mouse_init

# Service one bounded mouse poll per foreground character request. Mouse and
# keyboard each leave the other port's bytes queued on the shared controller.
console_pointer_poll:
    cmp byte ptr [rbx + MOUSE_READY], 1
    jne .Lpointer_done
    sub rsp, 8
    call mouse_poll
    mov rdi, rax
    call framebuffer_pointer_apply
    add rsp, 8
    ret

# Apply the signed movement from a trusted PS/2 packet.
framebuffer_pointer_apply:
    test edi, edi
    jz .Lpointer_done
    sub rsp, 24
    mov eax, edi
    movsx edi, ax
    sar eax, 16
    mov esi, [rbx + POINTER_STATE + POINTER_Y]
    sub esi, eax  # PS/2 Y grows upward.
    add edi, [rbx + POINTER_STATE + POINTER_X]

    xor eax, eax
    test edi, edi
    cmovs edi, eax
    test esi, esi
    cmovs esi, eax
    mov ecx, [r12 + CTX_FB_WIDTH]
    dec ecx
    cmp edi, ecx
    cmova edi, ecx
    mov ecx, [r12 + CTX_FB_HEIGHT]
    dec ecx
    cmp esi, ecx
    cmova esi, ecx
    cmp edi, [rbx + POINTER_STATE + POINTER_X]
    jne .Lpointer_move
    cmp esi, [rbx + POINTER_STATE + POINTER_Y]
    je .Lpointer_poll_done
.Lpointer_move:
    mov [rsp], edi
    mov [rsp + 4], esi
    call console_pointer_restore
    mov edi, [rsp]
    mov esi, [rsp + 4]
    mov [rbx + POINTER_STATE + POINTER_X], edi
    mov [rbx + POINTER_STATE + POINTER_Y], esi
    mov byte ptr [rbx + POINTER_STATE + POINTER_VISIBLE], 1
    call console_pointer_repaint
.Lpointer_poll_done:
    add rsp, 24
.Lpointer_done:
    ret

console_pointer_restore:
    xor edi, edi
    jmp .Lpointer_composite
console_pointer_repaint:
    mov edi, 1

# Restore saved pixels, or save fresh pixels and draw the visible arrow.
# Width and height below are clipped to the visible screen, excluding padding.
.Lpointer_composite:
    mov r8, [r12 + CTX_WORKSPACE]
    lea r9, [r8 + POINTER_STATE]
    cmp byte ptr [r9 + POINTER_VISIBLE], 1
    jne .Lpointer_done
    mov esi, [r12 + CTX_FB_STRIDE]
    shl esi, 2
    mov eax, [r9 + POINTER_Y]
    mov ecx, [r9 + POINTER_X]
    mov r10d, [r12 + CTX_FB_WIDTH]
    sub r10d, ecx
    jbe .Lpointer_done
    mov r11d, [r12 + CTX_FB_HEIGHT]
    sub r11d, eax
    jbe .Lpointer_done
    imul rax, rsi
    lea rdx, [rax + rcx * 4]
    add rdx, [r8 + FB_VIRTUAL_ADDRESS]
    mov eax, POINTER_WIDTH
    cmp r10d, eax
    cmova r10d, eax
    mov eax, POINTER_HEIGHT
    cmp r11d, eax
    cmova r11d, eax
    lea r8, [rip + console_pointer_bitmap]
    add r9, POINTER_BACKING

.Lpointer_row:
    xor ecx, ecx
.Lpointer_pixel:
    cmp byte ptr [r8 + rcx], '.'
    je .Lpointer_next_pixel
    test edi, edi
    jz .Lpointer_restore_pixel
    mov eax, [rdx + rcx * 4]
    mov [r9 + rcx * 4], eax
    xor eax, eax
    cmp byte ptr [r8 + rcx], '#'
    je .Lpointer_write_pixel
    mov eax, 0x00f5f5f5  # Same in both GOP byte orders.
    jmp .Lpointer_write_pixel
.Lpointer_restore_pixel:
    mov eax, [r9 + rcx * 4]
.Lpointer_write_pixel:
    mov [rdx + rcx * 4], eax
.Lpointer_next_pixel:
    inc ecx
    cmp ecx, r10d
    jb .Lpointer_pixel
    add r8, POINTER_WIDTH
    add r9, POINTER_WIDTH * 4
    add rdx, rsi
    dec r11d
    jnz .Lpointer_row
    sfence
    ret

# Each row starts at the leftmost pixel. The tip is the first bright pixel.
console_pointer_bitmap:
    .ascii "+#.........."
    .ascii "#+#........."
    .ascii "#++#........"
    .ascii "#+++#......."
    .ascii "#++++#......"
    .ascii "#+++++#....."
    .ascii "#++++++#...."
    .ascii "#+++++++#..."
    .ascii "#++++++++#.."
    .ascii "#+++++++++#."
    .ascii "#+++++######"
    .ascii "#++#++#....."
    .ascii "#+#.#++#...."
    .ascii "##..#++#...."
    .ascii ".....#++#..."
    .ascii ".....####..."
.if . - console_pointer_bitmap != POINTER_WIDTH * POINTER_HEIGHT
.error "console pointer bitmap size does not match its dimensions"
.endif
