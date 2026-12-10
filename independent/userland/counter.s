.intel_syntax noprefix
.text
.include "userland/desktop_draw.inc"

.Lcounter_image:
    .long 0x31585649, 1
    .long .Lcounter_end - .Lcounter_image
    .long .Lcounter_start - .Lcounter_image
.Lcounter_start:
    mov r15d, DESKTOP_DATA
    xor ebx, ebx                  # Count in the number panel.
    mov ebp, -1                   # Button held by the pointer.
    mov edi, DESKTOP_CANVAS_SIZE
    mov esi, edi
    mov eax, DESKTOP_CREATE_CALL
    int 0x80
    test rax, rax
    js .Lcounter_failed
    mov r12, rax
    call .Lcounter_paint

.Lcounter_poll:
    mov rdi, r12
    mov eax, DESKTOP_INPUT_CALL
    int 0x80
    test rax, rax
    js .Lcounter_failed
    jz .Lcounter_idle
    bt rax, DESKTOP_KEY_BIT
    jc .Lcounter_key
    bt rax, DESKTOP_PRESS_BIT
    jc .Lcounter_press
    bt rax, DESKTOP_RELEASE_BIT
    jnc .Lcounter_poll
    call .Lcounter_hit_button
    cmp eax, ebp
    mov ebp, -1
    jne .Lcounter_poll
    test eax, eax
    js .Lcounter_poll
    jnz .Lcounter_close
    jmp .Lcounter_increment
.Lcounter_press:
    call .Lcounter_hit_button
    mov ebp, eax
    jmp .Lcounter_poll

.Lcounter_key:
    cmp al, 27
    je .Lcounter_close
    cmp al, 13
    je .Lcounter_increment
    cmp al, 32
    jne .Lcounter_poll
.Lcounter_increment:
    cmp ebx, 9999999
    jae .Lcounter_poll
    inc ebx
    call .Lcounter_paint
    jmp .Lcounter_poll
.Lcounter_idle:
    mov edi, 2
    mov eax, DESKTOP_SLEEP_CALL
    int 0x80
    jmp .Lcounter_poll

.Lcounter_failed:
    mov edi, 1
    jmp .Lcounter_exit
.Lcounter_close:
    xor edi, edi
.Lcounter_exit:
    mov eax, DESKTOP_EXIT_CALL
    int 0x80
    ud2

# RAX contains an event. Return 0 for Add, 1 for close, or -1.
.Lcounter_hit_button:
    movzx ecx, ax
    shr eax, 16
    cmp eax, 20
    jb .Lcounter_hit_close
    cmp eax, 29
    ja .Lcounter_hit_none
    cmp ecx, 4
    jb .Lcounter_hit_none
    cmp ecx, 27
    ja .Lcounter_hit_none
    xor eax, eax
    ret
.Lcounter_hit_close:
    cmp eax, 1
    jb .Lcounter_hit_none
    cmp eax, 8
    ja .Lcounter_hit_none
    cmp ecx, 25
    jb .Lcounter_hit_none
    cmp ecx, 30
    ja .Lcounter_hit_none
    mov eax, 1
    ret
.Lcounter_hit_none:
    mov eax, -1
    ret

.Lcounter_paint:
    desktop_box 0, 0, 32, 32, DESKTOP_PAPER
    desktop_box 0, 0, 32, 10, DESKTOP_INK
    desktop_box 25, 1, 6, 8, DESKTOP_ORANGE
    desktop_label .Lcounter_title, 2, 3, DESKTOP_PAPER
    desktop_label .Lcounter_cross, 26, 3, DESKTOP_INK
    desktop_box 4, 20, 24, 10, DESKTOP_BLUE
    desktop_label .Lcounter_add, 10, 22, DESKTOP_PAPER

    test bl, 1
    jnz .Lcounter_paint_odd
    desktop_box 2, 10, 28, 8, DESKTOP_BLUE
    mov r9d, DESKTOP_PAPER
    jmp .Lcounter_number
.Lcounter_paint_odd:
    desktop_box 2, 10, 28, 8, DESKTOP_ORANGE
    mov r9d, DESKTOP_INK
.Lcounter_number:
    # Convert to decimal from the end of the scratch string and right-align.
    sub rsp, 16
    lea rdi, [rsp + 15]
    mov byte ptr [rdi], 0
    mov eax, ebx
    mov ecx, 10
    mov esi, 30
.Lcounter_digit:
    xor edx, edx
    div ecx
    add dl, '0'
    dec rdi
    mov [rdi], dl
    sub esi, 4
    test eax, eax
    jnz .Lcounter_digit
    mov edx, 12
    mov ecx, r9d
    call .Ldesktop_draw_text
    add rsp, 16

    call .Ldesktop_upload
    test rax, rax
    js .Lcounter_failed
    ret

.Lcounter_title: .asciz "Count"
.Lcounter_cross: .asciz "X"
.Lcounter_add: .asciz "Add"

desktop_drawing_functions
.Lcounter_end:
