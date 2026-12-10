.equ DESKTOP_CANVAS_SIZE, 32
.equ DESKTOP_DATA, 0x40004000
.equ DESKTOP_INK, 0x192836
.equ DESKTOP_PAPER, 0xf5e9d4
.equ DESKTOP_BLUE, 0x365a79
.equ DESKTOP_ORANGE, 0xe89459

.equ DESKTOP_EXIT_CALL, 1
.equ DESKTOP_SLEEP_CALL, 8
.equ DESKTOP_CREATE_CALL, 31
.equ DESKTOP_UPLOAD_CALL, 32
.equ DESKTOP_PRESENT_CALL, 33
.equ DESKTOP_INPUT_CALL, 37
.equ DESKTOP_PRESS_BIT, 36
.equ DESKTOP_RELEASE_BIT, 37
.equ DESKTOP_KEY_BIT, 39

.macro desktop_box x, y, width, height, color
    mov edi, \x
    mov esi, \y
    mov edx, \width
    mov ecx, \height
    mov r8d, \color
    call .Ldesktop_draw_box
.endm

.macro desktop_label text, x, y, color
    lea rdi, [rip + \text]
    mov esi, \x
    mov edx, \y
    mov ecx, \color
    call .Ldesktop_draw_text
.endm

.macro desktop_drawing_functions
# R15 points to the private 32 by 32 pixel canvas. UI rectangles are fixed
# in the caller. The largest upload spans exactly one mapped data page.
.Ldesktop_draw_box:
    shl esi, 5
    add esi, edi
    lea r9, [r15 + rsi * 4]
    mov r10d, ecx
    mov eax, r8d
.Ldesktop_box_row:
    mov rdi, r9
    mov ecx, edx
    rep stosd
    add r9, DESKTOP_CANVAS_SIZE * 4
    dec r10d
    jne .Ldesktop_box_row
    ret

# RDI string, ESI/EDX origin, ECX color. A 3 by 5 glyph packs the left
# pixel of each row first, with one pixel of space between characters.
.Ldesktop_draw_text:
    push rbx
    push rbp
    shl edx, 5
    add edx, esi
    lea rbx, [r15 + rdx * 4]
    mov rbp, rdi
    mov eax, ecx
    lea r11, [rip + .Ldesktop_glyphs]
.Ldesktop_text_char:
    movzx ecx, byte ptr [rbp]
    test cl, cl
    jz .Ldesktop_text_done
    sub ecx, 32
    cmp ecx, 'z' - ' '
    ja .Ldesktop_text_next
    movzx r10d, word ptr [r11 + rcx * 2]
    mov rdi, rbx
    mov esi, 5
.Ldesktop_text_row:
    mov ecx, 3
.Ldesktop_text_column:
    shr r10d, 1
    jnc .Ldesktop_text_skip
    mov [rdi], eax
.Ldesktop_text_skip:
    add rdi, 4
    loop .Ldesktop_text_column
    add rdi, (DESKTOP_CANVAS_SIZE - 3) * 4
    dec esi
    jne .Ldesktop_text_row
.Ldesktop_text_next:
    inc rbp
    add rbx, 16
    jmp .Ldesktop_text_char
.Ldesktop_text_done:
    pop rbp
    pop rbx
    ret

# Present only after writing every row to the caller's own surface.
# R12 owns the handle, and R15 holds the page-aligned canvas.
.Ldesktop_upload:
    mov r8, r15
    xor edx, edx
.Ldesktop_upload_row:
    mov rdi, r12
    xor esi, esi
    mov r10d, DESKTOP_CANVAS_SIZE
    mov eax, DESKTOP_UPLOAD_CALL
    int 0x80
    test rax, rax
    js .Ldesktop_upload_done
    add r8, DESKTOP_CANVAS_SIZE * 4
    inc edx
    cmp edx, DESKTOP_CANVAS_SIZE
    jb .Ldesktop_upload_row
    mov rdi, r12
    mov eax, DESKTOP_PRESENT_CALL
    int 0x80
.Ldesktop_upload_done:
    ret

.Ldesktop_glyphs:
    # ASCII 32 through 47.
    .word 0, 0, 0, 0, 0, 0, 0, 0
    .word 0, 0, 0, 0, 0, 0, 0, 0
    # ASCII 48 through 63.
    .word 0x7b6f, 0x749a, 0x72a3, 0x39a3, 0x49ed, 0x38cf, 0x2ace, 0x24a7
    .word 0x2aaa, 0x39aa, 0, 0, 0, 0, 0, 0
    # ASCII 64 through 79.
    .word 0, 0x5bea, 0, 0x624e, 0x3b6b, 0, 0, 0
    .word 0, 0, 0, 0, 0, 0, 0x5bfd, 0
    # ASCII 80 through 95.
    .word 0, 0x4f6e, 0, 0, 0, 0, 0, 0
    .word 0x5aad, 0, 0, 0, 0, 0, 0, 0
    # ASCII 96 through 111.
    .word 0, 0x6b70, 0, 0, 0x6ba4, 0x63f0, 0, 0
    .word 0, 0x2482, 0, 0, 0, 0, 0x5b58, 0x2b50
    # ASCII 112 through 122.
    .word 0x1758, 0, 0, 0x38b0, 0x64ba, 0x6b68, 0, 0
    .word 0, 0, 0
.endm
