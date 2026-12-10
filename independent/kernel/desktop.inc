desktop_boot:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    cmp byte ptr [rbx + KBD_READY], 1
    jne .Ldesktop_unavailable
    call surface_scene_init
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    jne .Ldesktop_unavailable
    call console_pointer_init
    jc .Ldesktop_unavailable
    lea rsi, [rip + .Ldesktop_ready_message]
    call serial_string
    lea rdi, [rip + desktop_start]
    lea rsi, [rip + desktop_end]
    sub rsi, rdi
    mov r8d, IMAGE_DESKTOP
    call tasks_run
    sbb eax, eax
    sub rsp, 16
    mov [rsp], eax
    call console_pointer_restore
    mov eax, [rsp]
    add rsp, 16
    mov byte ptr [rbx + SURFACE_SCENE_ACTIVE], 0
    test eax, eax
    jnz .Ldesktop_failed
    lea rsi, [rip + .Ldesktop_closed_message]
    jmp .Ldesktop_report
.Ldesktop_unavailable:
    mov byte ptr [rbx + SURFACE_SCENE_ACTIVE], 0
    lea rsi, [rip + .Ldesktop_unavailable_message]
.Ldesktop_report:
    call serial_string
    clc
    pop rbx
    ret
.Ldesktop_failed:
    stc
    pop rbx
    ret

# Nominal elapsed seconds at the scheduler's 100 Hz PIT cadence.
# The tick counter resets when the graphical task session starts.
desktop_uptime:
    cmp byte ptr [r13 + TASK_DISPLAY_GRANTED], 1
    jne .Ldesktop_uptime_denied
    mov rax, [rbx + TASKS_TICKS]
    mov ecx, PIT_DIVISOR
    mul rcx
    mov ecx, PIT_INPUT_HZ
    div rcx
    ret
.Ldesktop_uptime_denied:
    mov rax, SERVICE_DENIED
    ret

.Ldesktop_ready_message: .asciz "INV desktop: graphical session ready\r\n"
.Ldesktop_closed_message: .asciz "INV desktop: closed\r\n"
.Ldesktop_unavailable_message: .asciz "INV desktop: unavailable (GOP and PS/2 required)\r\n"
