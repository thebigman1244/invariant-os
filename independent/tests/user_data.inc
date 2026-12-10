# Run with the boot root active after the scheduler has reclaimed its tasks.
user_data_test:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 32
    xor r14d, r14d
    xor r15d, r15d
    mov rbx, [r12 + CTX_WORKSPACE]
    lea rbp, [rbx + VFS_IO_BUFFER]
    mov rax, [rbx + VFS_NEXT_HANDLE]
    mov [rsp + 24], rax
    call frame_owned
    mov [rsp], rax
    call .Ldata_test_rollback
    jc .Ldata_test_failed

    mov rax, [rbx + TASKS_LAUNCHES]
    mov [rsp + 8], rax
    mov edi, 7
    call .Ldata_test_prepare
    cmp rax, 7
    jne .Ldata_test_failed
    mov r14, rdx
    cmp qword ptr [r14 + TASK_STATE], TASK_PREPARED
    jne .Ldata_test_failed
    mov edi, 7
    call tasks_find
    test rax, rax
    jnz .Ldata_test_failed
    mov edi, 7
    call tasks_find_reserved
    cmp rax, r14
    jne .Ldata_test_failed

    call frame_owned
    mov [rsp + 16], rax
    mov edi, 7
    call .Ldata_test_prepare
    cmp rax, -17
    jne .Ldata_test_failed
    call frame_owned
    cmp rax, [rsp + 16]
    jne .Ldata_test_failed

    # Issue representative VFS grants and populate the same saved arguments
    # the scoped console launcher installs before it publishes the task.
    mov r13, r14
    xor eax, eax
    mov esi, offset VFS_RIGHT_READ
    mov r8d, TASK_SAVE_RDI
    call .Ldata_test_grant
    jc .Ldata_test_failed
    mov eax, 1
    mov esi, offset VFS_RIGHT_TYPED_REPLACE
    mov r8d, TASK_SAVE_RSI
    call .Ldata_test_grant
    jc .Ldata_test_failed
    mov eax, 2
    mov esi, offset VFS_RIGHT_READ
    mov r8d, TASK_SAVE_RDX
    call .Ldata_test_grant
    jc .Ldata_test_failed

    mov rax, [rbx + TASKS_LAUNCHES]
    cmp rax, [rsp + 8]
    jne .Ldata_test_failed
    cmp qword ptr [r14 + TASK_STATE], TASK_PREPARED
    jne .Ldata_test_failed
    mov eax, 7
    mov rdx, r14
    call tasks_publish
    jc .Ldata_test_failed
    cmp rax, 7
    jne .Ldata_test_failed
    cmp rdx, r14
    jne .Ldata_test_failed
    call tasks_publish
    jnc .Ldata_test_failed
    mov rax, [rsp + 8]
    inc rax
    cmp [rbx + TASKS_LAUNCHES], rax
    jne .Ldata_test_failed
    cmp qword ptr [r14 + TASK_STATE], TASK_RUNNABLE
    jne .Ldata_test_failed
    mov edi, 7
    call tasks_find
    cmp rax, r14
    jne .Ldata_test_failed
    mov rcx, [r14 + TASK_CONTEXT]
    mov rdi, [rcx + TASK_SAVE_RSI]
    call vfs_find
    test rdx, rdx
    jz .Ldata_test_failed
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], offset VFS_RIGHT_TYPED_REPLACE
    jne .Ldata_test_failed
    lea rsi, [rip + .Ldata_test_publication_pass]
    call serial_string

    mov edi, 8
    call .Ldata_test_spawn
    cmp eax, 8
    jne .Ldata_test_failed
    mov r15, rdx
    call frame_owned
    sub rax, [rsp]
    cmp rax, 16                   # Three backing frames, one data, four tables per task.
    jne .Ldata_test_failed

    mov r13, r14
    call .Ldata_test_mapping
    jc .Ldata_test_failed
    mov r13, r15
    call .Ldata_test_mapping
    jc .Ldata_test_failed
    mov rax, [r14 + TASK_USER_DATA]
    cmp rax, [r15 + TASK_USER_DATA]
    je .Ldata_test_failed

    # Copy a full aligned page through each direction. Its two ends differ.
    mov rdi, rbp
    movabs rax, 0x0123456789abcdef
    mov ecx, PAGE_SIZE / 8
    rep stosq
    mov byte ptr [rbp + PAGE_SIZE - 1], 0x5a
    mov r13, r14
    mov rsi, rbp
    mov edi, VM_USER_DATA
    mov edx, PAGE_SIZE
    call copy_to_user
    jc .Ldata_test_failed
    mov rsi, rbp
    mov rdi, [r14 + TASK_USER_DATA]
    mov ecx, PAGE_SIZE / 8
    repe cmpsq
    jne .Ldata_test_failed

    mov byte ptr [rbp], 0
    mov byte ptr [rbp + PAGE_SIZE - 1], 0
    mov rdi, rbp
    mov esi, VM_USER_DATA
    call copy_from_user
    jc .Ldata_test_failed
    cmp byte ptr [rbp], 0xef
    jne .Ldata_test_failed
    cmp byte ptr [rbp + PAGE_SIZE - 1], 0x5a
    jne .Ldata_test_failed
    mov r13, r15
    call .Ldata_test_mapping       # Task two must still see an all-zero private page.
    jc .Ldata_test_failed

    # Reject spans across the end without copying their valid prefix.
    mov r13, r14
    mov word ptr [rbp], 0xa54b
    mov rdi, rbp
    mov esi, VM_USER_DATA + PAGE_SIZE - 1
    mov edx, 2
    call copy_from_user
    jnc .Ldata_test_failed
    cmp word ptr [rbp], 0xa54b
    jne .Ldata_test_failed
    mov rsi, rbp
    mov edi, VM_USER_DATA + PAGE_SIZE - 1
    mov byte ptr [rbp], 0x7e
    call copy_to_user
    jnc .Ldata_test_failed
    mov rax, [r14 + TASK_USER_DATA]
    cmp byte ptr [rax + PAGE_SIZE - 1], 0x5a
    jne .Ldata_test_failed

    # Reject an unused data slot and the guard directly below the data range.
    mov rdi, rbp
    mov esi, VM_USER_DATA + PAGE_SIZE
    mov edx, 1
    call copy_from_user
    jnc .Ldata_test_failed
    mov rsi, rbp
    mov edi, VM_USER_DATA - 1
    call copy_to_user
    jnc .Ldata_test_failed
    mov edi, VM_USER_CODE
    call copy_to_user
    jnc .Ldata_test_failed
    mov rdi, rbp
    mov esi, VM_USER_DATA
    mov rdx, -1
    call copy_from_user
    jnc .Ldata_test_failed

    mov rdi, r14
    xor r14d, r14d
    call .Ldata_test_release
    jc .Ldata_test_failed
    mov rdi, r15
    xor r15d, r15d
    call .Ldata_test_release
    jc .Ldata_test_failed
    call frame_owned
    cmp rax, [rsp]
    jne .Ldata_test_failed

    mov edi, 7
    call .Ldata_test_spawn
    cmp eax, 7
    jne .Ldata_test_failed
    mov r14, rdx
    mov r13, r14
    call .Ldata_test_mapping
    jc .Ldata_test_failed
    mov rdi, r14
    xor r14d, r14d
    call .Ldata_test_release
    jc .Ldata_test_failed
    call frame_owned
    cmp rax, [rsp]
    jne .Ldata_test_failed

    lea rsi, [rip + .Ldata_test_pass]
    call serial_string
    clc
    jmp .Ldata_test_done
.Ldata_test_failed:
    mov rdi, r14
    call .Ldata_test_release
    mov rdi, r15
    call .Ldata_test_release
    stc
.Ldata_test_done:
    mov rax, [rsp + 24]
    mov [rbx + VFS_NEXT_HANDLE], rax
    lea rsp, [rsp + 32]
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# Temporarily expose only the six highest available frames. Launch gets
# through the backing frames and two table frames before its next allocation
# fails. Restore the allocator's eligibility word and cursor before returning.
.Ldata_test_rollback:
    sub rsp, 40
    call frame_owned
    mov [rsp], rax
    mov rax, [rbx + TASKS_LAUNCHES]
    mov [rsp + 8], rax
    mov rax, [rbx + FRAMES_CURSOR_OFFSET]
    mov [rsp + 16], rax
    mov edx, FRAME_BITMAP_WORDS - 1
    mov r9d, 6
.Ldata_test_rollback_word:
    mov rax, [rbx + FRAMES_BUSY_OFFSET + rdx * 8]
    not rax
    and rax, [rbx + FRAMES_ELIGIBLE_OFFSET + rdx * 8]
.Ldata_test_rollback_bit:
    bsr rcx, rax
    jz .Ldata_test_rollback_previous
    dec r9d
    jz .Ldata_test_rollback_cap
    btr rax, rcx
    jmp .Ldata_test_rollback_bit
.Ldata_test_rollback_previous:
    dec edx
    jns .Ldata_test_rollback_word
    jmp .Ldata_test_rollback_failed
.Ldata_test_rollback_cap:
    lea rdi, [rbx + FRAMES_ELIGIBLE_OFFSET + rdx * 8]
    mov [rsp + 24], rdi
    mov rax, [rdi]
    mov [rsp + 32], rax
    mov rax, -1
    shl rax, cl
    and [rdi], rax
    mov [rbx + FRAMES_CURSOR_OFFSET], rdx
    mov edi, 7
    call .Ldata_test_spawn
    mov rdi, [rsp + 24]
    mov rcx, [rsp + 32]
    mov [rdi], rcx
    mov rcx, [rsp + 16]
    mov [rbx + FRAMES_CURSOR_OFFSET], rcx
    cmp rax, -12
    jne .Ldata_test_rollback_failed
    call frame_owned
    cmp rax, [rsp]
    jne .Ldata_test_rollback_failed
    mov rax, [rbx + TASKS_LAUNCHES]
    cmp rax, [rsp + 8]
    jne .Ldata_test_rollback_failed
    cmp qword ptr [rbx + TASKS_FAILURE], 0
    jne .Ldata_test_rollback_failed
    lea rdi, [rbx + TASKS_RECORDS]
    cmp qword ptr [rdi + TASK_STATE], TASK_UNUSED
    jne .Ldata_test_rollback_failed
    cmp qword ptr [rdi + TASK_PID], 0
    jne .Ldata_test_rollback_failed
    add rdi, TASK_ROOT
    xor eax, eax
    mov ecx, (TASK_FRAME_END - TASK_ROOT) / 8
    repe scasq
    jne .Ldata_test_rollback_failed
    clc
    jmp .Ldata_test_rollback_return
.Ldata_test_rollback_failed:
    stc
.Ldata_test_rollback_return:
    lea rsp, [rsp + 40]
    ret

.Ldata_test_prepare:
    mov edx, edi
    lea rdi, [rip + native_status]
    lea rsi, [rip + native_status_end]
    sub rsi, rdi
    jmp tasks_prepare_volume

# R13 prepared task, RAX mock directory index, RSI rights, R8 saved register.
.Ldata_test_grant:
    sub rsp, 24
    mov [rsp], rax
    mov [rsp + 8], rsi
    mov [rsp + 16], r8
    call vfs_issue_index
    test rax, rax
    jle .Ldata_test_grant_failed
    mov rcx, [r13 + TASK_CONTEXT]
    mov r8, [rsp + 16]
    mov [rcx + r8], rax
    mov rdi, rax
    call vfs_find
    test rdx, rdx
    jz .Ldata_test_grant_failed
    mov rax, [rsp]
    cmp [rdx + VFS_HANDLE_INDEX], rax
    jne .Ldata_test_grant_failed
    mov rax, [rsp + 8]
    cmp [rdx + VFS_HANDLE_RIGHTS], rax
    jne .Ldata_test_grant_failed
    clc
    jmp .Ldata_test_grant_return
.Ldata_test_grant_failed:
    stc
.Ldata_test_grant_return:
    lea rsp, [rsp + 24]
    ret

.Ldata_test_spawn:
    mov edx, edi
    lea rdi, [rip + native_status]
    lea rsi, [rip + native_status_end]
    sub rsi, rdi
    jmp tasks_spawn_volume

# R13 is the task. Check its private page-table leaves without activating it.
.Ldata_test_mapping:
    mov rax, [r13 + TASK_ROOT]
    mov rax, [rax]
    and rax, -PAGE_SIZE
    mov rax, [rax + 8]
    and rax, -PAGE_SIZE
    mov rax, [rax]
    and rax, -PAGE_SIZE
    mov rcx, [r13 + TASK_CODE]
    or cl, 5
    cmp [rax], rcx
    jne .Ldata_test_mapping_failed
    cmp qword ptr [rax + 8], 0
    jne .Ldata_test_mapping_failed
    cmp qword ptr [rax + 3 * 8], 0
    jne .Ldata_test_mapping_failed
    mov rdi, [r13 + TASK_USER_DATA]
    test rdi, rdi
    jz .Ldata_test_mapping_failed
    mov rcx, rdi
    or cl, 7
    bts rcx, 63
    cmp [rax + VM_USER_DATA_PTE * 8], rcx
    jne .Ldata_test_mapping_failed
    lea rdi, [rax + (VM_USER_DATA_PTE + 1) * 8]
    mov ecx, VM_USER_DATA_MAX_PAGES - 1
    xor eax, eax
    repe scasq
    jne .Ldata_test_mapping_failed
    mov rdi, [r13 + TASK_USER_DATA]
    mov ecx, PAGE_SIZE / 8
    repe scasq
    jne .Ldata_test_mapping_failed
    clc
    ret
.Ldata_test_mapping_failed:
    stc
    ret

.Ldata_test_release:
    test rdi, rdi
    jz .Ldata_test_release_none
    sub rsp, 8
    mov [rsp], rdi
    mov rdi, [rdi + TASK_PID]
    call vfs_release_owner
    mov rdi, [rsp]
    call tasks_release_resources
    mov rdi, [rsp]
    mov qword ptr [rdi + TASK_PID], 0
    mov qword ptr [rdi + TASK_STATE], TASK_UNUSED
    lea rsp, [rsp + 8]
    ret
.Ldata_test_release_none:
    clc
    ret

.Ldata_test_publication_pass: .asciz "INV task: prepared publication and grants checked\r\n"
.Ldata_test_pass: .asciz "INV task: private NX data pages checked\r\n"
