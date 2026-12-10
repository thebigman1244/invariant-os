# Install the scheduled ring-3 entry points and launch the kernel-owned
# program in RDI (RSI length, R8D catalog ID). Clear carry only if init exits
# successfully and all tasks have been reclaimed. Preserve the boot caller.
tasks_run:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 8
    mov r14, rdi
    mov r15, rsi
    mov [rsp], r8d
    mov rbx, [r12 + CTX_WORKSPACE]
    lea rdi, [rbx + TASKS_BASE]
    xor eax, eax
    mov ecx, TASKS_WORKSPACE_BYTES / 8
    cld
    rep stosq
    mov [rbx + TASKS_RETURN_SP], rsp
    mov qword ptr [rbx + TASKS_RESULT], -1
    mov qword ptr [rbx + TASKS_VOLUME_STATUS], -1
    mov rax, [rbx + CPU_TSS + CPU_TSS_RSP0]
    mov [rbx + TASKS_OLD_RSP0], rax
    mov rax, cr0
    mov [rbx + TASKS_OLD_CR0], rax
    or eax, 8  # No user FPU state yet. #NM is contained as a task fault.
    mov cr0, rax
    xor eax, eax
    xor edx, edx
    mov ecx, 0xc0000100  # FS and GS state stay disabled for this bootstrap.
    wrmsr
    inc ecx
    wrmsr
    call ipc_reset

    mov rdi, r14
    mov rsi, r15
    mov edx, SERVICE_INIT_PID
    mov r8d, [rsp]
    call tasks_prepare
    test rax, rax
    js tasks_finish
    mov [rsp], rdx
    call process_install_gate
    jc tasks_finish
    lea rdi, [rbx + CPU_IDT + PROCESS_GATE * 16]
    lea rsi, [rip + task_syscall]
    xor edx, edx
    call cpu_write_gate
    mov byte ptr [rdi + 5], 0xee
    mov edi, TIMER_VECTOR
    lea rsi, [rip + task_timer_interrupt]
    call cpu_install_irq
    jc tasks_finish
    mov rdx, [rsp]
    call tasks_publish
    mov qword ptr [rbx + TASKS_ACTIVE], 1
    call pic_timer_start
    xor r13d, r13d
    xor r15d, r15d
    jmp tasks_schedule
