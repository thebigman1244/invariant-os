    push rax
    push rbx
    push rcx
    push rdx
    push rbp
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    push r12
    push r13
    push r14
    push r15
    cld
    mov r14, rsp
    mov rbx, [rsp + TASK_SAVE_WORKSPACE]
    mov r12, [rsp + TASK_SAVE_HANDOFF]
    mov r13, [rbx + TASKS_CURRENT]
    mov [r13 + TASK_CONTEXT], rsp
