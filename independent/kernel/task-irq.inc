# Timer IRQ and syscalls take the same saved frame. Interrupt gates leave
# IF clear until the scheduler returns to a selected task.
task_timer_interrupt:
.include "kernel/task-save.inc"
    mov al, 0x20
    out 0x20, al
    inc qword ptr [rbx + TASKS_TICKS]
.if INVARIANT_SURFACE_INPUT
    call surface_input_tick
.endif
    call tasks_wake_sleepers
.if INVARIANT_DESKTOP
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_DESKTOP
    je .Ltask_timer_reschedule
.endif
.if INVARIANT_CONSOLE
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Ltask_charge_tick
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_CONSOLE
    je .Ltask_timer_reschedule
    # Only the kernel-selected built-in editor receives this foreground grant.
    cmp [rbx + TASKS_CONSOLE_FOREGROUND], r13
    je .Ltask_timer_reschedule
.Ltask_charge_tick:
.endif
    dec qword ptr [r13 + TASK_TICKS_LEFT]
    jz .Ltask_watchdog
.Ltask_timer_reschedule:
    mov qword ptr [r13 + TASK_STATE], TASK_RUNNABLE
    mov r15d, 1
    jmp tasks_schedule
.Ltask_watchdog:
    inc qword ptr [rbx + TASKS_WATCHDOGS]
    mov eax, PROCESS_TIMEOUT
    jmp task_terminate

task_syscall:
.include "kernel/task-save.inc"
    mov rax, [r14 + TASK_SAVE_RAX]
    test rax, rax
    jz .Ltask_identity
    cmp rax, PROCESS_CALL_EXIT
    je .Ltask_exit
    cmp rax, PROCESS_CALL_SEND
    je .Ltask_send
    cmp rax, PROCESS_CALL_RECEIVE
    je .Ltask_receive
    cmp rax, 6
    je .Ltask_yield
    cmp rax, 7
    je .Ltask_preemptions
    cmp rax, 8
    je .Ltask_sleep
    call task_service_dispatch
    mov [r14 + TASK_SAVE_RAX], rax
    cmp qword ptr [r13 + TASK_STATE], TASK_RUNNING
    je tasks_restore
    xor r15d, r15d
    jmp tasks_schedule

.Ltask_identity:
    mov rax, [r13 + TASK_PID]
    jmp .Ltask_syscall_return
.Ltask_yield:
    mov qword ptr [r14 + TASK_SAVE_RAX], 0
    mov qword ptr [r13 + TASK_STATE], TASK_RUNNABLE
    xor r15d, r15d
    jmp tasks_schedule
.Ltask_preemptions:
    mov rax, [r13 + TASK_PREEMPTIONS]
    jmp .Ltask_syscall_return
.Ltask_sleep:
    test rdi, rdi
    jz .Ltask_bad_argument
    cmp rdi, TASK_SLEEP_LIMIT
    ja .Ltask_bad_argument
.if INVARIANT_DESKTOP
    # An app which yields for at least one tick renews its CPU budget.
    cmp byte ptr [r13 + TASK_DISPLAY_GRANTED], 1
    jne .Ltask_sleep_deadline
    mov qword ptr [r13 + TASK_TICKS_LEFT], TASK_BUDGET_TICKS
.Ltask_sleep_deadline:
.endif
    add rdi, [rbx + TASKS_TICKS]
    mov [r13 + TASK_WAKE_TICK], rdi
    mov qword ptr [r14 + TASK_SAVE_RAX], 0
    mov qword ptr [r13 + TASK_STATE], TASK_BLOCKED_TIMER
    xor r15d, r15d
    jmp tasks_schedule

.Ltask_exit:
    cmp rdi, 255
    ja .Ltask_bad_argument
    mov rax, rdi
    jmp task_terminate

.Ltask_send:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_SENDER
    jne .Ltask_denied
    mov rdx, rsi
    mov rsi, rdi
    mov edi, IPC_SEND_PID
    call ipc_send
    test rax, rax
    jnz .Ltask_syscall_return
    mov edi, TASK_RECEIVER
    call tasks_find
    test rax, rax
    jz .Ltask_sent
    cmp qword ptr [rax + TASK_STATE], TASK_BLOCKED_IPC
    jne .Ltask_sent
    cmp dword ptr [rax + TASK_ROLE], TASK_ROLE_RECEIVER
    jne .Ltask_sent
    mov rbp, rax
    mov edi, IPC_RECEIVE_PID
    mov esi, IPC_HANDLE
    call ipc_receive
    mov rdx, [rbp + TASK_CONTEXT]
    mov [rdx + TASK_SAVE_RAX], rax
    mov qword ptr [rbp + TASK_STATE], TASK_RUNNABLE
    inc qword ptr [rbx + TASKS_IPC_WAKES]
.Ltask_sent:
    xor eax, eax
    jmp .Ltask_syscall_return

.Ltask_receive:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_RECEIVER
    jne .Ltask_denied
    mov rsi, rdi
    mov edi, IPC_RECEIVE_PID
    call ipc_receive
    cmp rax, IPC_WOULD_BLOCK
    jne .Ltask_syscall_return
    mov qword ptr [r13 + TASK_STATE], TASK_BLOCKED_IPC
    inc qword ptr [rbx + TASKS_IPC_BLOCKS]
    xor r15d, r15d
    jmp tasks_schedule
.Ltask_denied:
    mov rax, IPC_DENIED
    jmp .Ltask_syscall_return
.Ltask_bad_argument:
    mov rax, PROCESS_BAD_ARGUMENT
.Ltask_syscall_return:
    mov [r14 + TASK_SAVE_RAX], rax
    jmp tasks_restore

# Entered from the existing CPL3-only fault path with R12 pointing to
# the normalized exception frame. Faulting code only terminates itself.
task_fault:
    lea rsi, [rip + process_fault_message]
    call serial_string
    call cpu_report_fault
    mov eax, [r12]
    add eax, 256
    mov rbx, [r12 + 56]
    mov r12, [r12 + 64]
    mov r13, [rbx + TASKS_CURRENT]

# Switch to the boot context before releasing the exiting task's pages.
# A terminated record remains eligible for a join until the status is collected.
task_terminate:
.if INVARIANT_CONSOLE
    cmp [rbx + TASKS_CONSOLE_FOREGROUND], r13
    jne .Ltask_terminal_released
    mov qword ptr [rbx + TASKS_CONSOLE_FOREGROUND], 0
.Ltask_terminal_released:
.endif
    mov [r13 + TASK_EXIT_STATUS], rax
    cmp qword ptr [r13 + TASK_PID], SERVICE_VOLUME_PID
    jne .Ltask_exit_recorded
    mov [rbx + TASKS_VOLUME_STATUS], rax
.Ltask_exit_recorded:
    mov qword ptr [r13 + TASK_STATE], TASK_TERMINATED
    cmp qword ptr [r13 + TASK_PID], 1
    jne .Ltask_reap
    mov [rbx + TASKS_RESULT], rax
.Ltask_reap:
    mov rax, [rbx + VM_ROOT]
    mov cr3, rax
    mov rsp, [rbx + TASKS_RETURN_SP]
.if INVARIANT_DESKTOP
    # A failed launcher must not leave sleeping applications behind.
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_DESKTOP
    je tasks_finish
.endif
    mov rdi, [r13 + TASK_PID]
    call vfs_release_owner
.if INVARIANT_TEST == 30
    mov qword ptr [r13 + TASK_NET_GRANT], 0
.endif
.if INVARIANT_SURFACES
    mov rdi, r13
    call surface_release_owner
    adc qword ptr [rbx + TASKS_FAILURE], 0
.endif
    mov rdi, r13
    call tasks_release_resources
    adc qword ptr [rbx + TASKS_FAILURE], 0
    inc qword ptr [rbx + TASKS_REAPS]
    mov edi, 1
    call tasks_find
    test rax, rax
    jz .Ltask_exit_dispatch
    cmp qword ptr [rax + TASK_STATE], TASK_BLOCKED_JOIN
    jne .Ltask_exit_dispatch
    mov rcx, [r13 + TASK_PID]
    cmp [rax + TASK_WAIT_PID], rcx
    jne .Ltask_exit_dispatch
    mov rbp, rax
    mov rdi, r13
    call tasks_collect
    mov rdx, [rbp + TASK_CONTEXT]
    mov [rdx + TASK_SAVE_RAX], rax
    mov qword ptr [rbp + TASK_WAIT_PID], 0
    mov qword ptr [rbp + TASK_STATE], TASK_RUNNABLE
.Ltask_exit_dispatch:
    xor r15d, r15d
    jmp tasks_schedule

task_deadlock_message: .asciz "INV tasks error: no runnable task can wake blocked services\r\n"
