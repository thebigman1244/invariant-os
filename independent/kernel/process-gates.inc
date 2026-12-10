process_restore_gate:
    mov edi, PROCESS_GATE
    lea rsi, [rip + cpu_vector_syscall]
    jmp cpu_install_irq

process_install_gate:
    push rbx
    # Disable firmware fast system-call entry points before entering CPL3.
    mov ecx, 0xc0000080
    rdmsr
    and eax, -2
    wrmsr
    mov eax, 1
    cpuid
    bt edx, 11
    jnc .Lprocess_set_gate
    mov ecx, 0x174
    xor eax, eax
    xor edx, edx
    wrmsr
.Lprocess_set_gate:
    mov rbx, [r12 + CTX_WORKSPACE]
    movabs rax, 0x00cff3000000ffff
    mov [rbx + CPU_GDT + (PROCESS_USER_DATA & PROCESS_SELECTOR_MASK)], rax
    movabs rax, 0x00affb000000ffff
    mov [rbx + CPU_GDT + (PROCESS_USER_CODE & PROCESS_SELECTOR_MASK)], rax
    lea rdi, [rbx + CPU_IDT + PROCESS_GATE * 16]
    lea rsi, [rip + process_syscall]
    xor edx, edx
    call cpu_write_gate
    mov byte ptr [rdi + 5], 0xee  # User-callable interrupt gate
    pop rbx
    mov edi, TIMER_VECTOR
    lea rsi, [rip + process_timer_interrupt]
    jmp cpu_install_irq
