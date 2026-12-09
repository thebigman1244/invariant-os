# This boot option runs one trusted monitor as init under the normal scheduler.
console_boot:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    mov byte ptr [rbx + CONSOLE_ACTIVE], 1
    mov rdi, [rbx + FB_VIRTUAL_ADDRESS]
    call text_screen_init
    lea rdi, [rip + console_start]
    lea rsi, [rip + console_end]
    sub rsi, rdi
    call tasks_run
    mov byte ptr [rbx + CONSOLE_ACTIVE], 0
    jc .Lconsole_boot_return
    lea rsi, [rip + console_closed_message]
    call serial_string
    clc
.Lconsole_boot_return:
    pop rbx
    ret

# Report the mounted volume format and the console's write eligibility.
console_volume_info:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lconsole_denied
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lconsole_denied
    xor eax, eax
    cmp qword ptr [rbx + VOLUME_STATE], 0
    je .Lconsole_volume_done
    mov eax, 1
    cmp qword ptr [rbx + VOLUME_GENERATION], 0
    je .Lconsole_volume_done
    sub rsp, 8
    call vfs_check_writable
    setnc al
    add rsp, 8
    movzx eax, al
    add eax, 2
.Lconsole_volume_done:
    ret

console_putchar:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lconsole_denied
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lconsole_denied
    cmp rdi, 126
    ja .Lconsole_invalid
    cmp edi, 32
    jae .Lconsole_write
    cmp edi, 8
    je .Lconsole_write
    cmp edi, 10
    je .Lconsole_write
    cmp edi, 13
    jne .Lconsole_invalid
.Lconsole_write:
    sub rsp, 8
    mov eax, edi
    call serial_byte
    cmp edi, 10
    jne .Lconsole_mirror
    mov edi, 13
    call text_screen_putchar
    mov edi, 10
.Lconsole_mirror:
    call text_screen_putchar
    add rsp, 8
    xor eax, eax
    ret

console_getchar:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lconsole_denied
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lconsole_denied
    mov dx, 0x3fd
    in al, dx
    test al, 1
    jz .Lconsole_keyboard
    mov dx, 0x3f8
    in al, dx
    movzx eax, al
    ret
.Lconsole_keyboard:
    jmp keyboard_poll
.Lconsole_denied:
    mov rax, -13
    ret
.Lconsole_invalid:
    mov rax, -22
    ret

console_closed_message: .asciz "INV console: closed\r\n"
