# R12 is the normalized frame, and this vector arrived through the active
# task's ring-0 stack. Complete the process with an internal fault status.
process_fault:
    mov rcx, [r12 + 56]
    cmp qword ptr [rcx + TASKS_ACTIVE], 0
    jne task_fault
    lea rsi, [rip + process_fault_message]
    call serial_string
    call cpu_report_fault
    mov edi, [r12]
    add edi, 256
    mov rcx, [r12 + 56]
    mov r12, [r12 + 64]
    jmp process_resume_kernel
