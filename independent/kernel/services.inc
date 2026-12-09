.equ SERVICE_SPAWN, 4
.equ SERVICE_WAIT, 5
.equ ROOT_READ_SYSCALL, 9
.equ ROOT_OPEN_SYSCALL, 10
.equ ROOT_CLOSE_SYSCALL, 11
.equ ROOT_OPEN_PATH_SYSCALL, 12
.equ SERVICE_INIT_PID, 1
.equ SERVICE_RECEIVER_PID, 2
.equ SERVICE_SENDER_PID, 3
.equ SERVICE_FAULT_PID, 4
.equ SERVICE_BAD_CALL, -38
.equ SERVICE_DENIED, -13
.equ SERVICE_NO_CHILD, -10
.equ SERVICE_NOT_FOUND, -2

# Only init can launch or reap. It selects a built-in service by number, so
# the kernel never accepts user addresses or arbitrary task identities.
task_service_dispatch:
    cmp rax, SERVICE_SPAWN
    je .Lservice_spawn
    cmp rax, SERVICE_WAIT
    je .Lservice_wait
    cmp rax, ROOT_READ_SYSCALL
    je vfs_read_byte
    cmp rax, ROOT_OPEN_SYSCALL
    je vfs_open_root
    cmp rax, ROOT_CLOSE_SYSCALL
    je vfs_close
    cmp rax, ROOT_OPEN_PATH_SYSCALL
    je vfs_open_path
    mov rax, SERVICE_BAD_CALL
    ret
.Lservice_spawn:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lservice_denied
    cmp rdi, 1
    je .Lservice_receiver
    cmp rdi, 2
    je .Lservice_sender
    cmp rdi, 3
    je .Lservice_fault
    mov rax, SERVICE_NOT_FOUND
    ret
.Lservice_receiver:
    lea rdi, [rip + receiver_start]
    lea rsi, [rip + receiver_end]
    mov edx, SERVICE_RECEIVER_PID
    jmp .Lservice_launch
.Lservice_sender:
    lea rdi, [rip + sender_start]
    lea rsi, [rip + sender_end]
    mov edx, SERVICE_SENDER_PID
    jmp .Lservice_launch
.Lservice_fault:
    lea rdi, [rip + fault_service_start]
    lea rsi, [rip + fault_service_end]
    mov edx, SERVICE_FAULT_PID
.Lservice_launch:
    sub rsi, rdi
    jmp tasks_spawn

.Lservice_wait:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lservice_denied
    cmp rdi, SERVICE_RECEIVER_PID
    jb .Lservice_no_child
    cmp rdi, SERVICE_FAULT_PID
    ja .Lservice_no_child
    sub rsp, 8
    call tasks_find
    add rsp, 8
    test rax, rax
    jz .Lservice_no_child
    cmp qword ptr [rax + TASK_STATE], TASK_TERMINATED
    jne .Lservice_wait_running
    mov rdi, rax
    jmp tasks_collect
.Lservice_wait_running:
    mov rdi, [rax + TASK_PID]
    mov [r13 + TASK_WAIT_PID], rdi
    mov qword ptr [r13 + TASK_STATE], TASK_BLOCKED_JOIN
    xor eax, eax
    ret

.Lservice_denied:
    mov rax, SERVICE_DENIED
    ret
.Lservice_no_child:
    mov rax, SERVICE_NO_CHILD
    ret
