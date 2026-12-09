# Poll both sides of the controller queue. The host injects mouse and keyboard
# input only after the mouse driver reports that the hardware is ready.
.Linit_mouse_check:
    mov r9d, 50
    xor r8d, r8d
    lea r11, [rip + .Linit_mouse_expected]
.Linit_mouse_next:
    mov eax, MOUSE_POLL_SYSCALL
    int 0x80
    test rax, rax
    js .Linit_mouse_bad
    jz .Linit_mouse_keyboard
    cmp r11, 0
    je .Linit_mouse_bad
    cmp rax, [r11]
    jne .Linit_mouse_bad
    add r11, 8
    lea rcx, [rip + .Linit_mouse_end]
    cmp r11, rcx
    jne .Linit_mouse_keyboard
    xor r11d, r11d
.Linit_mouse_keyboard:
    mov eax, INIT_SYS_KEYBOARD_POLL
    int 0x80
    test rax, rax
    js .Linit_mouse_bad
    jz .Linit_mouse_progress
    cmp eax, 'a'
    jne .Linit_mouse_bad
    test r8d, r8d
    jnz .Linit_mouse_bad
    mov r8d, 1
.Linit_mouse_progress:
    test r11, r11
    jnz .Linit_mouse_sleep
    test r8d, r8d
    jnz .Linit_mouse_done
.Linit_mouse_sleep:
    mov eax, INIT_SYS_SLEEP
    mov edi, 1
    int 0x80
    test rax, rax
    jz .Linit_mouse_next
.Linit_mouse_bad:
    mov eax, 1
    ret
.Linit_mouse_done:
    xor eax, eax
    ret
.Linit_mouse_expected:
    .quad 0x00000009ffe9ffef  # left down, dx=-17, dy=-23
    .quad 0x00000008000c0009  # left up, dx=9, dy=12
.Linit_mouse_end:
