.equ TASKS_BASE, 106496
.equ TASKS_WORKSPACE_BYTES, 8192
.equ TASKS_ACTIVE, TASKS_BASE
.equ TASKS_CURRENT, TASKS_BASE + 8
.equ TASKS_RETURN_SP, TASKS_BASE + 16
.equ TASKS_OLD_RSP0, TASKS_BASE + 24
.equ TASKS_OLD_CR0, TASKS_BASE + 32
.equ TASKS_RESULT, TASKS_BASE + 40
.equ TASKS_FAILURE, TASKS_BASE + 48
.equ TASKS_SWITCHES, TASKS_BASE + 56
.equ TASKS_TIMER_SWITCHES, TASKS_BASE + 64
.equ TASKS_IPC_BLOCKS, TASKS_BASE + 72
.equ TASKS_IPC_WAKES, TASKS_BASE + 80
.equ TASKS_LAUNCHES, TASKS_BASE + 88
.equ TASKS_REAPS, TASKS_BASE + 96
.equ TASKS_TICKS, TASKS_BASE + 104
.equ TASKS_WATCHDOGS, TASKS_BASE + 112
.equ TASKS_IDLE_TICKS, TASKS_BASE + 120
.equ TASKS_RECORDS, TASKS_BASE + 128
.equ SERVICE_INIT_PID, 1
.equ SERVICE_VOLUME_PID, 5
.equ TASK_CAPACITY, 16
.equ TASK_STRIDE_SHIFT, 8
.equ TASK_STRIDE, 1 << TASK_STRIDE_SHIFT
.equ TASKS_VOLUME_STATUS, TASKS_RECORDS + TASK_CAPACITY * TASK_STRIDE
.equ TASKS_CONSOLE_FOREGROUND, TASKS_VOLUME_STATUS + 8
# Desktop allocates monotonically increasing app PIDs within one session.
.equ TASKS_DESKTOP_NEXT_PID, TASKS_BASE + TASKS_WORKSPACE_BYTES - 8
.equ TASK_DESKTOP_APP_LIMIT, 2
.equ TASK_EDITOR_DATA_PAGES, VM_USER_DATA_MAX_PAGES
.if TASKS_CONSOLE_FOREGROUND + 8 > TASKS_BASE + TASKS_WORKSPACE_BYTES
.error "task records exceed their workspace"
.endif

.equ TASK_PID, 0
.equ TASK_STATE, 8
.equ TASK_CONTEXT, 16
.equ TASK_ROOT, 24
.equ TASK_CODE, 32
.equ TASK_CODE_SECOND, TASK_CODE + 8
.equ TASK_USER_STACK, TASK_CODE + VM_USER_CODE_MAX_PAGES * 8
.equ TASK_KERNEL_STACK, TASK_USER_STACK + 8
.equ TASK_USER_DATA, TASK_KERNEL_STACK + 8
.equ TASK_FRAME_END, TASK_USER_DATA + VM_USER_DATA_MAX_PAGES * 8
.equ TASK_EXIT_STATUS, TASK_FRAME_END
.equ TASK_WAIT_PID, TASK_EXIT_STATUS + 8
.equ TASK_TICKS_LEFT, TASK_WAIT_PID + 8
.equ TASK_PREEMPTIONS, TASK_TICKS_LEFT + 8
.equ TASK_WAKE_TICK, TASK_PREEMPTIONS + 8
.equ TASK_NET_GRANT, TASK_WAKE_TICK + 8
.equ TASK_ROLE, TASK_NET_GRANT + 8
.equ TASK_IMAGE_ID, TASK_ROLE + 4
.equ TASK_DISPLAY_GRANTED, TASK_IMAGE_ID + 4
.equ TASK_DESKTOP_SLOT, TASK_DISPLAY_GRANTED + 4
.if TASK_DESKTOP_SLOT + 4 > TASK_STRIDE
.error "task fields exceed the record stride"
.endif

.equ TASK_UNUSED, 0
.equ TASK_RUNNABLE, 1
.equ TASK_RUNNING, 2
.equ TASK_BLOCKED_IPC, 3
.equ TASK_BLOCKED_JOIN, 4
.equ TASK_TERMINATED, 5
.equ TASK_BLOCKED_TIMER, 6
.equ TASK_PREPARED, 7
.equ TASK_SLEEP_LIMIT, 100
.equ TASK_BUDGET_TICKS, 32
.equ TASK_RECEIVER, 2

# At a CPL3 transition, RSP0 points to two supervisor-only metadata words
# above the five IA-32e hardware slots. All entry points clear IF by gate
# or CPU exception; these UP paths have no lock held across IRETQ.
.equ TASK_SAVE_RDI, 8 * 8
.equ TASK_SAVE_RSI, 9 * 8
.equ TASK_SAVE_RDX, 11 * 8
.equ TASK_SAVE_RAX, 14 * 8
.equ TASK_SAVE_RIP, 15 * 8
.equ TASK_SAVE_CS, 16 * 8
.equ TASK_SAVE_FLAGS, 17 * 8
.equ TASK_SAVE_RSP, 18 * 8
.equ TASK_SAVE_SS, 19 * 8
.equ TASK_SAVE_WORKSPACE, 20 * 8
.equ TASK_SAVE_HANDOFF, 21 * 8

.macro task_save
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
.endm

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
    js .Ltasks_finish
    mov [rsp], rdx
    call process_install_gate
    jc .Ltasks_finish
    lea rdi, [rbx + CPU_IDT + PROCESS_GATE * 16]
    lea rsi, [rip + task_syscall]
    xor edx, edx
    call cpu_write_gate
    mov byte ptr [rdi + 5], 0xee
    mov edi, TIMER_VECTOR
    lea rsi, [rip + task_timer_interrupt]
    call cpu_install_irq
    jc .Ltasks_finish
    mov rdx, [rsp]
    call tasks_publish
    mov qword ptr [rbx + TASKS_ACTIVE], 1
    call pic_timer_start
    xor r13d, r13d
    xor r15d, r15d
    jmp tasks_schedule

# Find a published PID. Terminated records remain visible until collected.
# Inputs: R12 handoff, RDI PID. Output: RAX record pointer or zero.
tasks_find:
    sub rsp, 8
    call tasks_find_reserved
    lea rsp, [rsp + 8]
    test rax, rax
    jz .Ltask_find_done
    cmp qword ptr [rax + TASK_STATE], TASK_PREPARED
    je .Ltask_find_missing
    ret

# Include unpublished PID reservations when preparing another task.
tasks_find_reserved:
    test rdi, rdi
    jz .Ltask_find_missing
    mov rax, [r12 + CTX_WORKSPACE]
    add rax, TASKS_RECORDS
    mov ecx, TASK_CAPACITY
.Ltask_find_next:
    cmp [rax + TASK_PID], rdi
    je .Ltask_find_done
    add rax, TASK_STRIDE
    loop .Ltask_find_next
.Ltask_find_missing:
    xor eax, eax
.Ltask_find_done:
    ret

# Retire an already-terminated record. Its allocations were freed when
# it left the CPU. RDI record, RAX status or -11 if still live.
tasks_collect:
    cmp qword ptr [rdi + TASK_STATE], TASK_TERMINATED
    jne .Ltask_collect_live
    mov rax, [rdi + TASK_EXIT_STATUS]
    mov qword ptr [rdi + TASK_PID], 0
    mov qword ptr [rdi + TASK_ROLE], 0  # Also clears the adjacent image ID.
.if INVARIANT_DESKTOP
    mov qword ptr [rdi + TASK_DISPLAY_GRANTED], 0  # Clears the slot as well.
.endif
    mov qword ptr [rdi + TASK_STATE], TASK_UNUSED
    ret
.Ltask_collect_live:
    mov rax, IPC_WOULD_BLOCK
    ret

# Immediate publication for callers with no additional launch grants.
tasks_spawn:
    sub rsp, 8
    call tasks_prepare
    lea rsp, [rsp + 8]
.if INVARIANT_TEST == 33
    jmp .Ltask_publish_prepared
tasks_spawn_volume:
    sub rsp, 8
    call tasks_prepare_volume
    lea rsp, [rsp + 8]
.Ltask_publish_prepared:
.endif
    test rax, rax
    js .Ltask_admit_rejected
    jmp tasks_publish

# Supervisor-owned source, length, PID and executable ID in RDI/RSI/RDX/R8D.
# RAX is PID or negative errno. On success RDX is the unpublished record.
# The caller holds interrupts masked through grant setup and publication.
tasks_prepare:
    test r8d, r8d
    jz .Ltask_spawn_invalid
    jmp .Ltask_spawn_admit
tasks_prepare_volume:
    mov r8d, IMAGE_VOLUME_IVX
.Ltask_spawn_admit:
    sub rsp, 8
    call launch_admit
    lea rsp, [rsp + 8]
    test rax, rax
    js .Ltask_admit_rejected
    mov rcx, rax
    test rdx, rdx
    jle .Ltask_spawn_invalid
    # The scheduler gives the init slot special shutdown and join semantics.
    cmp r9d, TASK_ROLE_INIT
    je .Ltask_spawn_init
    cmp rdx, SERVICE_INIT_PID
    je .Ltask_spawn_invalid
    jmp .Ltask_spawn_prepare
.Ltask_spawn_init:
    cmp rdx, SERVICE_INIT_PID
    jne .Ltask_spawn_invalid
.Ltask_spawn_prepare:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 32
    mov [rsp], rcx
    mov [rsp + 8], r8d
    mov [rsp + 12], r9d
    mov [rsp + 16], r10d
    mov r13, rdi
    mov r14, rsi
    mov r15, rdx
    mov rdi, r15
    call tasks_find_reserved
    test rax, rax
    jnz .Ltask_spawn_exists

    mov rbx, [r12 + CTX_WORKSPACE]
    lea rbp, [rbx + TASKS_RECORDS]
    mov ecx, TASK_CAPACITY
.Ltask_find_slot:
    cmp qword ptr [rbp + TASK_STATE], TASK_UNUSED
    je .Ltask_prepare_slot
    add rbp, TASK_STRIDE
    loop .Ltask_find_slot
    mov rax, -28
    jmp .Ltask_spawn_return
.Ltask_prepare_slot:
    mov rdi, rbp
    xor eax, eax
    mov ecx, TASK_STRIDE / 8
    rep stosq
    mov [rbp + TASK_PID], r15
    mov qword ptr [rbp + TASK_STATE], TASK_PREPARED
    mov qword ptr [rsp + 24], 0
.Ltask_alloc_code_page:
    call vm_zero_frame
    jc .Ltask_spawn_rollback
    mov rcx, [rsp + 24]
    mov [rbp + TASK_CODE + rcx * 8], rax
    inc qword ptr [rsp + 24]
    mov rdi, rax
    mov rsi, r13
    mov ecx, PAGE_SIZE
    cmp r14, rcx
    cmovb rcx, r14
    sub r14, rcx
    rep movsb
    mov r13, rsi
    test r14, r14
    jnz .Ltask_alloc_code_page
    call vm_zero_frame
    jc .Ltask_spawn_rollback
    mov [rbp + TASK_USER_STACK], rax
    call vm_zero_frame
    jc .Ltask_spawn_rollback
    mov [rbp + TASK_KERNEL_STACK], rax

    mov ecx, [rsp + 8]
    mov r14d, [rsp + 16]
    cmp ecx, IMAGE_VOLUME_IVX
    je .Ltask_alloc_data
.if INVARIANT_DESKTOP
    mov r14d, 1
    cmp ecx, IMAGE_DESKTOP
    je .Ltask_alloc_data
.endif
    mov r14d, TASK_EDITOR_DATA_PAGES
    cmp ecx, IMAGE_EDITOR
    jne .Ltask_prepare_context
.Ltask_alloc_data:
    xor r13d, r13d
.Ltask_alloc_data_page:
    call vm_zero_frame
    jc .Ltask_spawn_rollback
    mov [rbp + TASK_USER_DATA + r13 * 8], rax
    inc r13d
    cmp r13d, r14d
    jb .Ltask_alloc_data_page
.Ltask_prepare_context:
    mov rax, [rbp + TASK_KERNEL_STACK]
    lea rdx, [rax + PAGE_SIZE - 16 - TASK_SAVE_WORKSPACE]
    mov [rbp + TASK_CONTEXT], rdx
    mov [rdx + TASK_SAVE_WORKSPACE], rbx
    mov [rdx + TASK_SAVE_HANDOFF], r12
    mov qword ptr [rdx + TASK_SAVE_SS], PROCESS_USER_DATA
    mov qword ptr [rdx + TASK_SAVE_RSP], VM_USER_STACK_TOP
    mov qword ptr [rdx + TASK_SAVE_FLAGS], 0x202
    mov qword ptr [rdx + TASK_SAVE_CS], PROCESS_USER_CODE
    mov ecx, VM_USER_CODE
    mov eax, VM_USER_CODE_EXT
    cmp qword ptr [rbp + TASK_CODE_SECOND], 0
    cmovne rcx, rax
    add rcx, [rsp]
    mov [rdx + TASK_SAVE_RIP], rcx
    lea rdi, [rbp + TASK_CODE]
    mov rsi, [rbp + TASK_USER_STACK]
    lea rdx, [rbp + TASK_USER_DATA]
    call vm_create_user_code_pages
    test rax, rax
    jz .Ltask_spawn_rollback
    mov [rbp + TASK_ROOT], rax
    mov qword ptr [rbp + TASK_TICKS_LEFT], TASK_BUDGET_TICKS
    mov ecx, [rsp + 8]
    mov [rbp + TASK_IMAGE_ID], ecx
.if INVARIANT_DESKTOP
    cmp ecx, IMAGE_DESKTOP
    sete byte ptr [rbp + TASK_DISPLAY_GRANTED]
.endif
    mov ecx, [rsp + 12]
    mov [rbp + TASK_ROLE], ecx
    mov rax, r15
    mov rdx, rbp
    jmp .Ltask_spawn_return
.Ltask_spawn_rollback:
    mov rdi, rbp
    call tasks_release_resources
    adc qword ptr [rbx + TASKS_FAILURE], 0
    mov qword ptr [rbp + TASK_PID], 0
    mov qword ptr [rbp + TASK_STATE], TASK_UNUSED
    mov rax, -12
    jmp .Ltask_spawn_return
.Ltask_spawn_exists:
    mov rax, -17
.Ltask_spawn_return:
    add rsp, 32
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret
.Ltask_spawn_invalid:
    mov rax, PROCESS_BAD_ARGUMENT
.Ltask_admit_rejected:
    ret

# Publish RDX after installing all launch grants. The first publication of
# a successfully prepared record cannot fail in the same interrupt-masked
# sequence. Carry reports API misuse only. Preserve RAX and RDX.
tasks_publish:
    cmp qword ptr [rdx + TASK_STATE], TASK_PREPARED
    jne .Ltask_publish_invalid
    mov rcx, [r12 + CTX_WORKSPACE]
    inc qword ptr [rcx + TASKS_LAUNCHES]
    mov qword ptr [rdx + TASK_STATE], TASK_RUNNABLE
    clc
    ret
.Ltask_publish_invalid:
    stc
    ret

# RDI record. The CPU must be on a different address space and stack.
# Clear each allocation slot as it is released. CF denotes corruption.
tasks_release_resources:
    push rbp
    push r13
    push r14
    mov r13, rdi
    xor ebp, ebp
    xor edi, edi
    xchg rdi, [r13 + TASK_ROOT]
    test rdi, rdi
    jz .Ltask_release_frames
    call vm_destroy_user
    adc ebp, 0
.Ltask_release_frames:
    mov r14d, TASK_CODE
.Ltask_release_next:
    xor edi, edi
    xchg rdi, [r13 + r14]
    test rdi, rdi
    jz .Ltask_release_skip
    call frame_free
    adc ebp, 0
.Ltask_release_skip:
    add r14d, 8
    cmp r14d, TASK_FRAME_END
    jb .Ltask_release_next
    neg ebp
    pop r14
    pop r13
    pop rbp
    ret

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
.Ltask_restore:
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
    jmp .Ltasks_finish
.Ltask_deadlock:
    inc qword ptr [rbx + TASKS_FAILURE]
    lea rsi, [rip + task_deadlock_message]
    call serial_string
    jmp .Ltasks_finish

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

.Ltasks_finish:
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
    lea rsi, [rip + cpu_vector_table + TIMER_VECTOR * CPU_VECTOR_STRIDE]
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

# Timer IRQ and syscalls take the same saved frame. Interrupt gates leave
# IF clear until the scheduler returns to a selected task.
task_timer_interrupt:
    task_save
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
    task_save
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
    je .Ltask_restore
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
    jmp .Ltask_restore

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
    je .Ltasks_finish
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

.purgem task_save
