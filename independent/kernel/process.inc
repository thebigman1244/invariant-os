.equ PROCESS_FIRST, 99072
.equ PROCESS_RECORD_SIZE, 40
.equ PROCESS_SECOND, PROCESS_FIRST + PROCESS_RECORD_SIZE
.equ PROCESS_ROOT, 0
.equ PROCESS_CODE, 8
.equ PROCESS_STACK, 16
.equ PROCESS_ID, 24
.equ PROCESS_ENTRY, 32
.equ PROCESS_RETURN_SP, PROCESS_SECOND + PROCESS_RECORD_SIZE
.equ PROCESS_OLD_RSP0, PROCESS_RETURN_SP + 8
.equ PROCESS_OLD_CR0, PROCESS_OLD_RSP0 + 8
.equ PROCESS_ACTIVE_ID, PROCESS_OLD_CR0 + 8
.equ PROCESS_TICKS_LEFT, PROCESS_ACTIVE_ID + 8
.equ PROCESS_TICK_BUDGET, 8
.equ PROCESS_TIMEOUT, 512
.equ PROCESS_TSS_SP, 102400 - 16
.equ PROCESS_USER_DATA, 0x1b
.equ PROCESS_USER_CODE, 0x23
.equ PROCESS_GATE, 0x80
.equ PROCESS_CALL_IDENTITY, 0
.equ PROCESS_CALL_EXIT, 1
.equ PROCESS_CALL_SEND, 2
.equ PROCESS_CALL_RECEIVE, 3
.equ PROCESS_BAD_CALL, -38
.equ PROCESS_BAD_ARGUMENT, -22

# Identical instructions are copied to each private code frame. The identity
# word and the stack cookie are patched separately for each address space.
process_guest_start:
    mov r8d, [rip + process_guest_id]
    mov r9d, [rsp - 4]
    cmp r9d, r8d
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_IDENTITY
    int PROCESS_GATE
    cmp rax, r8
    jne .Lprocess_guest_failed
    movabs rax, 0x100000000
    int PROCESS_GATE
    cmp rax, PROCESS_BAD_CALL
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_EXIT
    mov edi, 256
    int PROCESS_GATE
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lprocess_guest_failed
    cmp r8d, 1
    jne .Lprocess_guest_receive
    mov eax, PROCESS_CALL_RECEIVE
    mov edi, 1
    int PROCESS_GATE
    cmp rax, -13
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_SEND
    mov esi, 42
    int PROCESS_GATE
    test rax, rax
    jnz .Lprocess_guest_failed
.if INVARIANT_TEST == 4
    xor eax, eax
    mov eax, [rax + 0x100000]
.endif
.if INVARIANT_TEST == 23
    movabs rax, 0xffff800000000000
    mov eax, [rax]
.endif
.if INVARIANT_TEST == 6
    lea rax, [rsp - 8]
    jmp rax
.endif
.if INVARIANT_TEST == 8
    std  # Interrupted user flags must not affect kernel diagnostics.
.Lprocess_guest_spin:
    jmp .Lprocess_guest_spin
.endif
    jmp .Lprocess_guest_ok
.Lprocess_guest_receive:
    mov eax, PROCESS_CALL_SEND
    mov edi, 1
    mov esi, 99
    int PROCESS_GATE
    cmp rax, -13
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_RECEIVE
    int PROCESS_GATE
    cmp rax, 42
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_RECEIVE
    int PROCESS_GATE
    cmp rax, -11
    jne .Lprocess_guest_failed
.Lprocess_guest_ok:
    xor edi, edi
    jmp .Lprocess_guest_exit
.Lprocess_guest_failed:
    mov edi, 1
.Lprocess_guest_exit:
    mov eax, PROCESS_CALL_EXIT
    int PROCESS_GATE
    ud2
process_guest_id:
    .long 0
process_guest_end:

.equ PROCESS_GUEST_SIZE, process_guest_end - process_guest_start
.equ PROCESS_GUEST_ID, process_guest_id - process_guest_start

# Runs two finite CPL3 images with distinct, simultaneously allocated roots.
# R12 is the boot context. Interrupts must be masked. Carry denotes failure.
process_smoke:
    push rbx
    push rbp
    push r13
    call process_install_gate
    mov rbx, [r12 + CTX_WORKSPACE]
    xor ebp, ebp

    lea rdi, [rbx + PROCESS_FIRST]
    mov esi, 1
    call process_create
    jc .Lprocess_smoke_failed
    lea rdi, [rbx + PROCESS_SECOND]
    mov esi, 2
    call process_create
    jc .Lprocess_smoke_failed

    mov rax, [rbx + PROCESS_FIRST + PROCESS_ROOT]
    cmp rax, [rbx + PROCESS_SECOND + PROCESS_ROOT]
    je .Lprocess_smoke_failed
    lea rdi, [rbx + PROCESS_FIRST]
    call process_enter
.if INVARIANT_TEST == 4 || INVARIANT_TEST == 6 || INVARIANT_TEST == 23
    cmp eax, 256 + 14
.elseif INVARIANT_TEST == 8
    cmp eax, PROCESS_TIMEOUT
.else
    test eax, eax
.endif
    jne .Lprocess_smoke_failed
    lea rdi, [rbx + PROCESS_SECOND]
    call process_enter
    test eax, eax
    jz .Lprocess_smoke_cleanup
.Lprocess_smoke_failed:
    inc ebp
.Lprocess_smoke_cleanup:
    lea rdi, [rbx + PROCESS_SECOND]
    call process_destroy
    adc ebp, 0
    lea rdi, [rbx + PROCESS_FIRST]
    call process_destroy
    adc ebp, 0
    call process_restore_gate
    adc ebp, 0
    neg ebp
    pop r13
    pop rbp
    pop rbx
    ret

# Run trusted code held in a caller-owned frame. RDI is the frame, RSI the
# identity, and RDX the entry offset. RAX is the exit status, or CF is set
# on a kernel setup/cleanup failure. The caller releases its code frame.
process_exec:
    cmp rdx, PAGE_SIZE
    jae .Lprocess_exec_invalid
    cmp rdi, FRAME_MIN_ADDRESS
    jb .Lprocess_exec_invalid
    cmp rdi, FRAME_LIMIT
    jae .Lprocess_exec_invalid
    test edi, PAGE_SIZE - 1
    jnz .Lprocess_exec_invalid
    push rbx
    push rbp
    push r13
    mov rbx, [r12 + CTX_WORKSPACE]
    add rbx, PROCESS_FIRST
    mov [rbx + PROCESS_ID], rsi
    mov [rbx + PROCESS_ENTRY], rdx
    mov [rbx + PROCESS_CODE], rdi
    mov ebp, 1
    xor r13d, r13d

    call process_install_gate
    call vm_zero_frame
    jc .Lprocess_exec_cleanup
    mov [rbx + PROCESS_STACK], rax
    mov rdi, [rbx + PROCESS_CODE]
    mov rsi, rax
    xor edx, edx
    call vm_create_user
    test rax, rax
    jz .Lprocess_exec_cleanup
    mov [rbx + PROCESS_ROOT], rax

    mov rdi, rbx
    call process_enter
    mov r13d, eax
    xor ebp, ebp
.Lprocess_exec_cleanup:
    mov qword ptr [rbx + PROCESS_CODE], 0
    mov rdi, rbx
    call process_destroy
    adc ebp, 0
    call process_restore_gate
    adc ebp, 0
    mov eax, r13d
    neg ebp
    pop r13
    pop rbp
    pop rbx
    ret
.Lprocess_exec_invalid:
    stc
    ret

process_restore_gate:
    mov edi, PROCESS_GATE
    lea rsi, [rip + cpu_vector_table + PROCESS_GATE * CPU_VECTOR_STRIDE]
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
    mov [rbx + CPU_GDT + (PROCESS_USER_DATA & ~3)], rax
    movabs rax, 0x00affb000000ffff
    mov [rbx + CPU_GDT + (PROCESS_USER_CODE & ~3)], rax
    lea rdi, [rbx + CPU_IDT + PROCESS_GATE * 16]
    lea rsi, [rip + process_syscall]
    xor edx, edx
    call cpu_write_gate
    mov byte ptr [rdi + 5], 0xee  # User-callable interrupt gate
    pop rbx
    mov edi, TIMER_VECTOR
    lea rsi, [rip + process_timer_interrupt]
    jmp cpu_install_irq

# RDI points to an empty record, RSI gives its identity. Records own their
# backing frames immediately, so the caller can unwind partial construction.
process_create:
    push rbx
    mov rbx, rdi
    mov [rbx + PROCESS_ID], rsi
    mov qword ptr [rbx + PROCESS_ENTRY], 0
    lea rdi, [rip + process_guest_start]
    mov esi, offset PROCESS_GUEST_SIZE
    mov r8d, IMAGE_PROCESS_PROBE
    call launch_admit
    test rax, rax
    js .Lprocess_create_failed
    cmp rsi, PAGE_SIZE
    ja .Lprocess_create_failed
    call vm_zero_frame
    jc .Lprocess_create_failed
    mov [rbx + PROCESS_CODE], rax
    mov rdi, rax
    lea rsi, [rip + process_guest_start]
    mov ecx, offset PROCESS_GUEST_SIZE
    rep movsb
    mov edx, [rbx + PROCESS_ID]
    mov [rax + PROCESS_GUEST_ID], edx

    call vm_zero_frame
    jc .Lprocess_create_failed
    mov [rbx + PROCESS_STACK], rax
    mov edx, [rbx + PROCESS_ID]
    mov [rax + PAGE_SIZE - 4], edx
    mov rdi, [rbx + PROCESS_CODE]
    mov rsi, rax
    xor edx, edx
    call vm_create_user
    test rax, rax
    jz .Lprocess_create_failed
    mov [rbx + PROCESS_ROOT], rax
    clc
    pop rbx
    ret
.Lprocess_create_failed:
    stc
    pop rbx
    ret

process_destroy:
    push rbx
    push rbp
    sub rsp, 8
    mov rbx, rdi
    xor ebp, ebp
    mov rdi, [rbx + PROCESS_ROOT]
    mov qword ptr [rbx + PROCESS_ROOT], 0
    test rdi, rdi
    jz .Lprocess_free_stack
    call vm_destroy_user
    adc ebp, 0
.Lprocess_free_stack:
    mov rdi, [rbx + PROCESS_STACK]
    mov qword ptr [rbx + PROCESS_STACK], 0
    test rdi, rdi
    jz .Lprocess_free_code
    call frame_free
    adc ebp, 0
.Lprocess_free_code:
    mov rdi, [rbx + PROCESS_CODE]
    mov qword ptr [rbx + PROCESS_CODE], 0
    test rdi, rdi
    jz .Lprocess_destroy_done
    call frame_free
    adc ebp, 0
.Lprocess_destroy_done:
    mov qword ptr [rbx + PROCESS_ID], 0
    mov qword ptr [rbx + PROCESS_ENTRY], 0
    add rsp, 8
    neg ebp
    pop rbp
    pop rbx
    ret

# RDI points to a validated record. Save kernel state before dropping to CPL3.
process_enter:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov rbx, [r12 + CTX_WORKSPACE]
    mov [rbx + PROCESS_RETURN_SP], rsp
    mov rax, [rbx + CPU_TSS + CPU_TSS_RSP0]
    mov [rbx + PROCESS_OLD_RSP0], rax
    lea rax, [rbx + PROCESS_TSS_SP]
    mov [rax], rbx
    mov [rax + 8], r12
    mov [rbx + CPU_TSS + CPU_TSS_RSP0], rax
    mov rax, [rdi + PROCESS_ID]
    mov [rbx + PROCESS_ACTIVE_ID], rax
    mov qword ptr [rbx + PROCESS_TICKS_LEFT], PROCESS_TICK_BUDGET

    mov rax, cr0
    mov [rbx + PROCESS_OLD_CR0], rax
    or eax, 8  # Block FPU/vector use until there is per-process state.
    mov cr0, rax
    xor eax, eax
    xor edx, edx
    mov ecx, 0xc0000100
    wrmsr
    inc ecx
    wrmsr

    mov rax, [rdi + PROCESS_ROOT]
    mov cr3, rax
    push PROCESS_USER_DATA
    push VM_USER_STACK_TOP
    push 0x202  # Permit IRQ0, with I/O privileges still disabled.
    push PROCESS_USER_CODE
    mov rdx, [rdi + PROCESS_ENTRY]
    add rdx, VM_USER_CODE
    push rdx
    mov al, 0xfe
    out 0x21, al
    mov eax, PROCESS_USER_DATA
    mov ds, ax
    mov es, ax
    xor eax, eax
    xor ebx, ebx
    xor ebp, ebp
    xor ecx, ecx
    xor edx, edx
    xor esi, esi
    xor edi, edi
    xor r8d, r8d
    xor r9d, r9d
    xor r10d, r10d
    xor r11d, r11d
    xor r12d, r12d
    xor r13d, r13d
    xor r14d, r14d
    xor r15d, r15d
    iretq

# Returning calls preserve every GPR except RAX. RSP0 metadata is supplied
# by the kernel and follows the five hardware-pushed qwords.
process_syscall:
    push rcx
    mov rcx, [rsp + 48]
    cmp rax, PROCESS_CALL_IDENTITY
    je .Lprocess_identity
    cmp rax, PROCESS_CALL_SEND
    je .Lprocess_ipc
    cmp rax, PROCESS_CALL_RECEIVE
    je .Lprocess_ipc
    cmp rax, PROCESS_CALL_EXIT
    jne .Lprocess_unknown
    cmp rdi, 255
    jbe .Lprocess_exit
    mov rax, PROCESS_BAD_ARGUMENT
    jmp .Lprocess_syscall_return
.Lprocess_identity:
    mov rax, [rcx + PROCESS_ACTIVE_ID]
    jmp .Lprocess_syscall_return
.Lprocess_ipc:
    push rdi
    push rsi
    push rdx
    push r8
    push r9
    push r10
    push r11
    push r12
    mov r12, [rsp + 120]
    mov rdx, rsi
    mov rsi, rdi
    mov rdi, [rcx + PROCESS_ACTIVE_ID]
    cmp rax, PROCESS_CALL_SEND
    jne .Lprocess_ipc_receive
    call ipc_send
    jmp .Lprocess_ipc_done
.Lprocess_ipc_receive:
    call ipc_receive
.Lprocess_ipc_done:
    pop r12
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdx
    pop rsi
    pop rdi
    jmp .Lprocess_syscall_return
.Lprocess_unknown:
    mov rax, PROCESS_BAD_CALL
.Lprocess_syscall_return:
    pop rcx
    iretq

.Lprocess_exit:
    cld
    mov r12, [rsp + 56]
    jmp process_resume_kernel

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

# IRQ0 runs with IF clear on the task's trusted TSS stack.
process_timer_interrupt:
    push rax
    push rcx
    mov al, 0x20
    out 0x20, al
    mov rcx, [rsp + 56]
    dec qword ptr [rcx + PROCESS_TICKS_LEFT]
    jz .Lprocess_timed_out
    pop rcx
    pop rax
    iretq
.Lprocess_timed_out:
    cld
    mov r12, [rsp + 64]
    mov edi, PROCESS_TIMEOUT
    push rcx
    push rdi
    sub rsp, 8
    lea rsi, [rip + process_timeout_message]
    call serial_string
    add rsp, 8
    pop rdi
    pop rcx

process_resume_kernel:
    mov al, 0xff
    out 0x21, al
    mov rax, [rcx + VM_ROOT]
    mov cr3, rax
    mov rax, [rcx + PROCESS_OLD_CR0]
    mov cr0, rax
    mov rax, [rcx + PROCESS_OLD_RSP0]
    mov [rcx + CPU_TSS + CPU_TSS_RSP0], rax
    mov qword ptr [rcx + PROCESS_ACTIVE_ID], 0
    mov eax, CPU_DATA_SELECTOR
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov eax, edi
    mov rsp, [rcx + PROCESS_RETURN_SP]
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

process_fault_message: .asciz "INV process: terminated on vector=0x"
process_timeout_message: .asciz "INV process: terminated at PIT tick budget\r\n"
