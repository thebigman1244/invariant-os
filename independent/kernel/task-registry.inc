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
    mov [rbp + rcx * 8 + TASK_CODE], rax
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
    mov [rbp + r13 * 8 + TASK_USER_DATA], rax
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
    cmovnz rcx, rax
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
