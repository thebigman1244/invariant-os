.equ INPUT_FIRST_POLL, 106009

# Initial console authority belongs to native init.
keyboard_syscall_poll:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Linput_denied
.if INVARIANT_DESKTOP
    # The desktop input pump owns the active controller.
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    je .Linput_denied
.endif
    cmp byte ptr [rbx + KBD_READY], 1
    jne .Linput_unavailable
.if INVARIANT_TEST == 22
    cmp byte ptr [rbx + INPUT_FIRST_POLL], 0
    jne .Linput_poll
    mov byte ptr [rbx + INPUT_FIRST_POLL], 1
    sub rsp, 8
    lea rsi, [rip + keyboard_ready_message]
    call serial_string
    add rsp, 8
.Linput_poll:
.endif
    jmp keyboard_poll
.Linput_denied:
    mov rax, -13
    ret
.Linput_unavailable:
    mov rax, -19
    ret

keyboard_ready_message: .asciz "INV input: waiting for QEMU keyboard\r\n"

# Return one packed event. A caller with both devices enabled polls each one
# before sleeping, so neither device consumes the other's queued bytes.
mouse_syscall_poll:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Linput_denied
.if INVARIANT_TEST == 24
    cmp byte ptr [rbx + MOUSE_READY], 1
    jne .Linput_unavailable
    cmp byte ptr [rbx + MOUSE_FIRST_POLL], 0
    jne .Linput_mouse_poll
    mov byte ptr [rbx + MOUSE_FIRST_POLL], 1
    sub rsp, 8
    lea rsi, [rip + mouse_ready_message]
    call serial_string
    add rsp, 8
.Linput_mouse_poll:
    jmp mouse_poll
.else
    jmp .Linput_unavailable
.endif

.if INVARIANT_TEST == 24
mouse_ready_message: .asciz "INV input: waiting for QEMU mouse\r\n"
.endif
