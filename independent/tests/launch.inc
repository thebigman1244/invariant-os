launch_catalog_test:
    sub rsp, 8
    lea rdi, [rip + init_start]
    lea rsi, [rip + init_end]
    sub rsi, rdi
    mov r8d, IMAGE_SCHEDULE_INIT
    call launch_admit
    test rax, rax
    jne .Lcatalog_failed
    cmp r9d, TASK_ROLE_INIT
    jne .Lcatalog_failed

    mov edx, offset SERVICE_RECEIVER_PID
    call tasks_spawn
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lcatalog_failed

    # No shorter or shifted span may inherit this role.
    dec rsi
    call launch_admit
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lcatalog_failed
    inc rsi
    inc rdi
    call launch_admit
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lcatalog_failed
    dec rdi
    mov r8d, IMAGE_SENDER
    call launch_admit
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lcatalog_failed

    # An absent profile slot and an out-of-range ID must both fail closed.
    mov r8d, IMAGE_SURFACE_INIT
    call launch_admit
    cmp rax, LAUNCH_DENIED
    jne .Lcatalog_failed
    mov r8d, -1
    call launch_admit
    cmp rax, LAUNCH_DENIED
    jne .Lcatalog_failed

    lea rdi, [rip + native_status]
    lea rsi, [rip + native_status_end]
    sub rsi, rdi
    mov r8d, IMAGE_NATIVE_STATUS
    call launch_admit
    cmp eax, NATIVE_HEADER
    jne .Lcatalog_failed
    cmp r9d, TASK_ROLE_NONE
    jne .Lcatalog_failed

    mov edx, offset SERVICE_INIT_PID
    call tasks_spawn
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lcatalog_failed
    lea rsi, [rip + launch_catalog_test_message]
    call serial_string
    add rsp, 8
    clc
    ret
.Lcatalog_failed:
    add rsp, 8
    stc
    ret

launch_catalog_test_message:
    .asciz "INV launch: exact images and catalog roles checked\r\n"
