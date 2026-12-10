.equ SCHEDULER, 98432
.equ SCHED_CONTEXTS, 0
.equ SCHED_ACTIVE, 24
.equ SCHED_TICKS, 32
.equ SCHED_WORKER_A, 40
.equ SCHED_WORKER_B, 48
.equ SCHED_STACK_A, 56
.equ SCHED_STACK_B, 64
.equ TIMER_VECTOR, 32
.equ PIT_INPUT_HZ, 1193182
.equ PIT_DIVISOR, 11932

# Boot context and two kernel threads. These threads use integer registers
# only. The timer switches contexts regardless of whether the workers yield.
scheduler_run:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    add rbx, SCHEDULER
    call vm_zero_frame
    jc .Lsched_failed
    mov [rbx + SCHED_STACK_A], rax
    call vm_zero_frame
    jc .Lsched_cleanup
    mov [rbx + SCHED_STACK_B], rax

    mov rdi, [rbx + SCHED_STACK_A]
    lea rsi, [rip + scheduler_worker_a]
    call scheduler_seed
    mov [rbx + SCHED_CONTEXTS + 8], rax
    mov rdi, [rbx + SCHED_STACK_B]
    lea rsi, [rip + scheduler_worker_b]
    call scheduler_seed
    mov [rbx + SCHED_CONTEXTS + 16], rax

    mov edi, TIMER_VECTOR
    lea rsi, [rip + timer_interrupt]
    call cpu_install_irq
    jc .Lsched_cleanup
    call pic_timer_start

.Lsched_wait:
    sti
    hlt
    cli
    cmp qword ptr [rbx + SCHED_TICKS], 9
    jb .Lsched_wait
    mov al, 0xff
    out 0x21, al
    cmp qword ptr [rbx + SCHED_WORKER_A], 0
    je .Lsched_cleanup
    cmp qword ptr [rbx + SCHED_WORKER_B], 0
    je .Lsched_cleanup
    call scheduler_release
    lea rsi, [rip + scheduler_message]
    call serial_string
    mov rax, [rbx + SCHED_TICKS]
    call serial_hex64
    call print_newline
    clc
    pop rbx
    ret
.Lsched_cleanup:
    call scheduler_release
.Lsched_failed:
    stc
    pop rbx
    ret

scheduler_seed:
    lea rdx, [rdi + PAGE_SIZE]
    lea rax, [rdx - 20 * 8]
    # Match the interrupt save order, followed by the five IA-32e IRETQ fields.
    mov [rax + 13 * 8], rbx
    mov [rax + 3 * 8], r12
    mov [rax + 15 * 8], rsi
    mov qword ptr [rax + 16 * 8], CPU_CODE_SELECTOR
    mov qword ptr [rax + 17 * 8], 0x202
    mov [rax + 18 * 8], rdx
    mov qword ptr [rax + 19 * 8], CPU_DATA_SELECTOR
    ret

scheduler_release:
    mov rdi, [rbx + SCHED_STACK_B]
    test rdi, rdi
    jz .Lsched_release_a
    call frame_free
.Lsched_release_a:
    mov rdi, [rbx + SCHED_STACK_A]
    call frame_free
    ret

scheduler_worker_a:
    inc qword ptr [rbx + SCHED_WORKER_A]
    jmp scheduler_worker_a
scheduler_worker_b:
    inc qword ptr [rbx + SCHED_WORKER_B]
    jmp scheduler_worker_b

pic_timer_start:
    # Initialize both cascaded 8259 PICs and leave only IRQ0 unmasked.
    mov al, 0x11
    out 0x20, al
    out 0xa0, al
    mov al, 0x20
    out 0x21, al
    mov al, 0x28
    out 0xa1, al
    mov al, 4
    out 0x21, al
    mov al, 2
    out 0xa1, al
    mov al, 1
    out 0x21, al
    out 0xa1, al
    mov al, 0xff
    out 0xa1, al
    mov al, 0x34
    out 0x43, al
    mov eax, PIT_DIVISOR
    out 0x40, al
    mov al, ah
    out 0x40, al
    mov al, 0xfe
    out 0x21, al
    ret

timer_interrupt:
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

    mov al, 0x20
    out 0x20, al
    mov rbx, [r12 + CTX_WORKSPACE]
    add rbx, SCHEDULER
    inc qword ptr [rbx + SCHED_TICKS]
    mov rcx, [rbx + SCHED_ACTIVE]
    mov [rbx + rcx*8 + SCHED_CONTEXTS], rsp
    inc ecx
    xor eax, eax
    cmp ecx, 3
    cmove ecx, eax
    mov [rbx + SCHED_ACTIVE], rcx
    mov rsp, [rbx + rcx*8 + SCHED_CONTEXTS]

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

scheduler_message: .asciz "INV kernel: PIT preempted two kernel threads; ticks 0x"
