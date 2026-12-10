# Pick the next runnable slot after the previous task. R15 is nonzero
# only for a timer-triggered scheduling attempt. Blocked tasks are skipped.
tasks_schedule:
    lea rdx, [rbx + TASKS_RECORDS]
    mov ecx, TASK_CAPACITY - 1
    test r13, r13
    jz .Ltask_pick_next
    mov rcx, r13
    sub rcx, rdx
    shr rcx, TASK_STRIDE_SHIFT
.Ltask_pick_next:
    xor r8d, r8d
.Ltask_pick_loop:
    inc ecx
    and ecx, TASK_CAPACITY - 1
    mov rdi, rcx
    shl rdi, TASK_STRIDE_SHIFT
    add rdi, rdx
    cmp qword ptr [rdi + TASK_STATE], TASK_RUNNABLE
    je .Ltask_pick_found
    inc r8d
    cmp r8d, TASK_CAPACITY
    jb .Ltask_pick_loop
    jmp .Ltask_no_runnable
.Ltask_pick_found:
    test r13, r13
    jz .Ltask_dispatch
    cmp r13, rdi
    je .Ltask_dispatch
    inc qword ptr [rbx + TASKS_SWITCHES]
    test r15, r15
    jz .Ltask_dispatch
    inc qword ptr [rbx + TASKS_TIMER_SWITCHES]
    inc qword ptr [r13 + TASK_PREEMPTIONS]

.Ltask_dispatch:
    mov qword ptr [rdi + TASK_STATE], TASK_RUNNING
    mov [rbx + TASKS_CURRENT], rdi
    mov rax, [rdi + TASK_ROOT]
    mov cr3, rax
    mov rsp, [rdi + TASK_CONTEXT]
    lea rax, [rsp + TASK_SAVE_WORKSPACE]
    mov [rbx + CPU_TSS + CPU_TSS_RSP0], rax
tasks_restore:
    pop r15
    pop r14
    pop r13
    pop r12
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rbp
    pop rdx
    pop rcx
    pop rbx
    pop rax
    iretq

.Ltask_no_runnable:
    lea rdi, [rbx + TASKS_RECORDS]
    mov ecx, TASK_CAPACITY
.Ltask_check_sleeping:
    cmp qword ptr [rdi + TASK_STATE], TASK_BLOCKED_TIMER
    je .Ltask_idle
    add rdi, TASK_STRIDE
    loop .Ltask_check_sleeping

    # This boot workload has no external wake sources. If any task stays
    # blocked, report a deadlock instead of waiting forever inside HLT.
    lea rdi, [rbx + TASKS_RECORDS]
    mov ecx, TASK_CAPACITY
.Ltask_check_blocked:
    cmp qword ptr [rdi + TASK_STATE], TASK_BLOCKED_IPC
    je .Ltask_deadlock
    cmp qword ptr [rdi + TASK_STATE], TASK_BLOCKED_JOIN
    je .Ltask_deadlock
    add rdi, TASK_STRIDE
    loop .Ltask_check_blocked
    jmp tasks_finish
.Ltask_deadlock:
    inc qword ptr [rbx + TASKS_FAILURE]
    lea rsi, [rip + task_deadlock_message]
    call serial_string
    jmp tasks_finish

.Ltask_idle:
    # User IRQ handlers use metadata on a CPL3 interrupt frame. While
    # idle, use the boot stack, kernel page tables, and a CPL0 IRQ gate.
    mov rax, [rbx + VM_ROOT]
    mov cr3, rax
    mov rsp, [rbx + TASKS_RETURN_SP]
    mov edi, TIMER_VECTOR
    lea rsi, [rip + task_idle_interrupt]
    call cpu_install_irq
    jc .Ltask_idle_failed
.Ltask_idle_wait:
    sti
    hlt
    cli
.if INVARIANT_SURFACE_INPUT
    call surface_input_tick
.endif
    call tasks_wake_sleepers
    test eax, eax
    jz .Ltask_idle_wait
    mov edi, TIMER_VECTOR
    lea rsi, [rip + task_timer_interrupt]
    call cpu_install_irq
    jc .Ltask_idle_failed
    xor r15d, r15d
    jmp tasks_schedule
.Ltask_idle_failed:
    inc qword ptr [rbx + TASKS_FAILURE]

tasks_finish:
    mov al, 0xff
    out 0x21, al
    mov rax, [rbx + VM_ROOT]
    mov cr3, rax
    mov rsp, [rbx + TASKS_RETURN_SP]
    mov rax, [rbx + TASKS_OLD_CR0]
    mov cr0, rax
    mov rax, [rbx + TASKS_OLD_RSP0]
    mov [rbx + CPU_TSS + CPU_TSS_RSP0], rax
    mov qword ptr [rbx + TASKS_CURRENT], 0
    mov qword ptr [rbx + TASKS_ACTIVE], 0
    mov eax, CPU_DATA_SELECTOR
    mov ds, ax
    mov es, ax
    mov ss, ax
    call process_restore_gate
    adc qword ptr [rbx + TASKS_FAILURE], 0
    mov edi, TIMER_VECTOR
    lea rsi, [rip + cpu_vector_timer]
    call cpu_install_irq
    adc qword ptr [rbx + TASKS_FAILURE], 0
    lea r13, [rbx + TASKS_RECORDS]
    mov ebp, TASK_CAPACITY
.Ltask_cleanup_next:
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
    mov qword ptr [r13 + TASK_PID], 0
    mov qword ptr [r13 + TASK_ROLE], 0
.if INVARIANT_DESKTOP
    mov qword ptr [r13 + TASK_DISPLAY_GRANTED], 0
.endif
    mov qword ptr [r13 + TASK_STATE], TASK_UNUSED
    add r13, TASK_STRIDE
    dec ebp
    jnz .Ltask_cleanup_next
    call ipc_reset
    mov rax, [rbx + TASKS_RESULT]
    or rax, [rbx + TASKS_FAILURE]
    add rsp, 8
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    neg rax
    ret

# Update sleeping tasks after advancing the shared tick count. A signed
# delta supports counter wrap because every requested delay is short.
# RAX returns the number of tasks made runnable.
tasks_wake_sleepers:
    lea rdi, [rbx + TASKS_RECORDS]
    mov ecx, TASK_CAPACITY
    xor eax, eax
.Ltask_wake_next:
    cmp qword ptr [rdi + TASK_STATE], TASK_BLOCKED_TIMER
    jne .Ltask_wake_skip
    mov rdx, [rbx + TASKS_TICKS]
    sub rdx, [rdi + TASK_WAKE_TICK]
    js .Ltask_wake_skip
    mov qword ptr [rdi + TASK_STATE], TASK_RUNNABLE
    inc eax
.Ltask_wake_skip:
    add rdi, TASK_STRIDE
    loop .Ltask_wake_next
    ret

# IRQ0 while the kernel is halted on its boot stack. RBX is the trusted
# scheduler workspace. The CPL0 frame contains no task metadata.
task_idle_interrupt:
    push rax
    mov al, 0x20
    out 0x20, al
    inc qword ptr [rbx + TASKS_TICKS]
    inc qword ptr [rbx + TASKS_IDLE_TICKS]
    pop rax
    iretq
