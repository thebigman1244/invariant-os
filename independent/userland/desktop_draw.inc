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
    cmp ecx, '~' - ' '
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
    # ASCII 32 through 39.
    .word 0x0000, 0x2092, 0x002d, 0x5f7d, 0x2e7a, 0x52a5, 0x3aaa, 0x0012
    # ASCII 40 through 47.
    .word 0x224a, 0x2922, 0x0aa8, 0x05d0, 0x1400, 0x01c0, 0x2000, 0x12a4
    # ASCII 48 through 55.
    .word 0x7b6f, 0x749a, 0x72a3, 0x39a3, 0x49ed, 0x38cf, 0x2ace, 0x24a7
    # ASCII 56 through 63.
    .word 0x2aaa, 0x39aa, 0x0410, 0x1410, 0x4454, 0x0e38, 0x1511, 0x20a3
    # ASCII 64 through 71.
    .word 0x337a, 0x5bea, 0x3aeb, 0x624e, 0x3b6b, 0x72cf, 0x12cf, 0x6b4e
    # ASCII 72 through 79.
    .word 0x5bed, 0x7497, 0x2b24, 0x5aed, 0x7249, 0x5b7d, 0x5bfd, 0x2b6a
    # ASCII 80 through 87.
    .word 0x12eb, 0x4f6e, 0x5aeb, 0x388e, 0x2497, 0x7b6d, 0x2b6d, 0x5fed
    # ASCII 88 through 95.
    .word 0x5aad, 0x24ad, 0x72a7, 0x324b, 0x4889, 0x6926, 0x002a, 0x7000
    # ASCII 96 through 103.
    .word 0x0011, 0x6b70, 0x3b59, 0x6270, 0x6ba4, 0x63f0, 0x24d6, 0x4f70
    # ASCII 104 through 111.
    .word 0x5b59, 0x2482, 0x2b04, 0x5ae9, 0x4493, 0x5be8, 0x5b58, 0x2b50
    # ASCII 112 through 119.
    .word 0x1758, 0x4970, 0x1358, 0x38b0, 0x64ba, 0x6b68, 0x2b68, 0x7f68
    # ASCII 120 through 126.
    .word 0x5aa8, 0x2d68, 0x7538, 0x6456, 0x2492, 0x3513, 0x00c6
.endm
