.equ INPUT_FIRST_POLL, 106009

# Initial console authority belongs to native init.
keyboard_syscall_poll:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Linput_denied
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
