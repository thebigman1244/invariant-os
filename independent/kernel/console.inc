# This boot option runs one trusted monitor as init under the normal scheduler.
console_boot:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    mov dword ptr [rbx + VFS_WRITE_DIRECTORY_ID], 0
    mov byte ptr [rbx + CONSOLE_ACTIVE], 1
    mov rdi, [rbx + FB_VIRTUAL_ADDRESS]
    call text_screen_init
    jc .Lconsole_start
    cmp byte ptr [rbx + KBD_READY], 1
    jne .Lconsole_start
    call console_pointer_init
.Lconsole_start:
    lea rdi, [rip + console_start]
    lea rsi, [rip + console_end]
    sub rsi, rdi
    mov r8d, IMAGE_CONSOLE
    call tasks_run
    mov byte ptr [rbx + CONSOLE_ACTIVE], 0
    mov dword ptr [rbx + VFS_WRITE_DIRECTORY_ID], 0
    jc .Lconsole_boot_failed
    call console_pointer_restore
    lea rsi, [rip + console_closed_message]
    call serial_string
    clc
    jmp .Lconsole_boot_return
.Lconsole_boot_failed:
    call console_pointer_restore
    stc
.Lconsole_boot_return:
    pop rbx
    ret

# Report the mounted volume format and the console's write eligibility.
console_volume_info:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lconsole_denied
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lconsole_denied
    xor eax, eax
    cmp qword ptr [rbx + VOLUME_STATE], 0
    je .Lconsole_volume_done
    mov eax, 1
    cmp qword ptr [rbx + VOLUME_GENERATION], 0
    je .Lconsole_volume_done
    mov r8d, 2
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lconsole_volume_check_device
    mov r8d, 4
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    jne .Lconsole_volume_v6
.Lconsole_volume_check_device:
    sub rsp, 8
    call vfs_check_generation_writer
    setnc al
    add rsp, 8
    movzx eax, al
    add eax, r8d
.Lconsole_volume_done:
    ret
.Lconsole_volume_v6:
    sub rsp, 8
    call vfs_check_scoped_writer
    lea rsp, [rsp + 8]
    mov eax, 4
    jc .Lconsole_volume_done
    mov eax, 6
    ret

# RDI and RSI name one existing document. Resolve both grants in init and
# transfer their ownership only after the editor's private pages are ready.
# Interrupts stay disabled from the syscall through the handoff.
console_launch_editor:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lconsole_denied
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lconsole_denied
    cmp qword ptr [rbx + TASKS_CONSOLE_FOREGROUND], 0
    jne .Lconsole_denied

    push rbp
    push r15
    sub rsp, 24
    mov rbp, rdi
    mov r15, rsi
    call vfs_open_path
    test rax, rax
    js .Lconsole_editor_return
    mov [rsp], rax
    mov qword ptr [rsp + 8], 0
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    jne .Lconsole_editor_find_read
    mov rdi, rbp
    mov rsi, r15
    call vfs_open_write
    cmp rax, -13
    je .Lconsole_editor_find_read
    cmp rax, -30
    je .Lconsole_editor_find_read
    test rax, rax
    js .Lconsole_editor_close
    mov [rsp + 8], rax

.Lconsole_editor_find_read:
    mov rdi, [rsp]
    call vfs_find
    test rdx, rdx
    jz .Lconsole_editor_bad_grant
    mov rbp, rdx
    xor r15d, r15d
    mov rdi, [rsp + 8]
    test rdi, rdi
    jz .Lconsole_editor_spawn
    call vfs_find
    test rdx, rdx
    jz .Lconsole_editor_bad_grant
    mov rax, [rbp + VFS_HANDLE_INDEX]
    cmp [rdx + VFS_HANDLE_INDEX], rax
    jne .Lconsole_editor_bad_grant
    mov r15, rdx

.Lconsole_editor_spawn:
    lea rdi, [rip + editor_start]
    lea rsi, [rip + editor_end]
    sub rsi, rdi
    mov edx, SERVICE_VOLUME_PID
    mov r8d, IMAGE_EDITOR
    call tasks_prepare
    test rax, rax
    js .Lconsole_editor_close

    mov rcx, [rdx + TASK_CONTEXT]
    mov rdi, [rsp]
    mov [rcx + TASK_SAVE_RDI], rdi
    mov rsi, [rsp + 8]
    mov [rcx + TASK_SAVE_RSI], rsi
    mov r8d, offset VOLUME_SECTOR_BYTES
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lconsole_editor_set_limit
    mov r8d, PAGE_SIZE
    mov edi, VOLUME_TYPED_V5_FILE_BYTES
    cmp qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_V5_SLOT_SECTORS
    cmove r8d, edi
.Lconsole_editor_set_limit:
    mov [rcx + TASK_SAVE_RDX], r8
    mov [rbp + VFS_HANDLE_OWNER], rax
    test r15, r15
    jz .Lconsole_editor_focus
    mov [r15 + VFS_HANDLE_OWNER], rax
.Lconsole_editor_focus:
    mov [rbx + TASKS_CONSOLE_FOREGROUND], rdx
    call tasks_publish
    jmp .Lconsole_editor_return

.Lconsole_editor_bad_grant:
    mov rax, SERVICE_DENIED
.Lconsole_editor_close:
    mov [rsp + 16], rax
    mov rdi, [rsp + 8]
    test rdi, rdi
    jz .Lconsole_editor_close_read
    call vfs_close
.Lconsole_editor_close_read:
    mov rdi, [rsp]
    call vfs_close
    mov rax, [rsp + 16]
.Lconsole_editor_return:
    add rsp, 24
    pop r15
    pop rbp
    ret

# The current built-in editor exclusively owns the terminal until it exits.
# Outside an editor session, console init is the sole owner.
console_check_terminal:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lconsole_terminal_denied
    mov rax, [rbx + TASKS_CONSOLE_FOREGROUND]
    test rax, rax
    jz .Lconsole_terminal_init
    cmp rax, r13
    jne .Lconsole_terminal_denied
    clc
    ret
.Lconsole_terminal_init:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lconsole_terminal_denied
    clc
    ret
.Lconsole_terminal_denied:
    stc
    ret

console_putchar:
    call console_check_terminal
    jc .Lconsole_denied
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
    call console_check_terminal
    jc .Lconsole_denied
    sub rsp, 8
    call console_pointer_poll
    add rsp, 8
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
