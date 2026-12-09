# Only init can open the bootstrap replacement target on a writable,
# flush-capable generation volume. The handle grants replacement only.
vfs_open_write:
    push r15
    call vfs_resolve_path
    test rax, rax
    js .Lvfs_write_open_done
    mov r15, rax
    lea rdi, [rip + root_file_name]
    call volume_find
    jc .Lvfs_try_state_name
    cmp rax, r15
    je .Lvfs_write_open_check
.Lvfs_try_state_name:
    lea rdi, [rip + state_file_name]
    call volume_find
    jc .Lvfs_write_open_denied
    cmp rax, r15
    jne .Lvfs_write_open_denied
.Lvfs_write_open_check:
    call vfs_check_writable
    jc .Lvfs_write_open_readonly
    mov rax, r15
    mov esi, VFS_RIGHT_REPLACE
    pop r15
    jmp vfs_issue_index
.Lvfs_write_open_readonly:
    mov rax, -30
    jmp .Lvfs_write_open_done
.Lvfs_write_open_denied:
    mov rax, -13
.Lvfs_write_open_done:
    pop r15
    ret

# RDI write handle, RSI user source, RDX byte count. Preflight copies the
# entire input before changing handle state or issuing any disk writes.
# After an attempt, old directory-index handles are revoked even if the
# device reports an uncertain result. Remount always revalidates the disk.
vfs_replace_file:
    push rbp
    push r14
    push r15
    test rdx, rdx
    jz .Lvfs_replace_bounds
    cmp rdx, VOLUME_SECTOR_BYTES
    ja .Lvfs_replace_bounds
    mov rbp, rdx
    call vfs_find
    test rdx, rdx
    jz .Lvfs_replace_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], VFS_RIGHT_REPLACE
    jne .Lvfs_replace_denied
    mov r15, [rdx + VFS_HANDLE_INDEX]
    call vfs_check_writable
    jc .Lvfs_replace_io
    mov r14, [rbx + VOLUME_GENERATION]
    inc r14
    js .Lvfs_replace_io
    lea rdi, [rbx + VFS_IO_BUFFER]
    mov rdx, rbp
    call copy_from_user
    jc .Lvfs_replace_fault

    call vfs_revoke_handles
    mov rdi, r15
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov rdx, rbp
    call volume_commit_file
    call vfs_remount_transaction
    jmp .Lvfs_replace_done

.Lvfs_replace_bounds:
    mov rax, -22
    jmp .Lvfs_replace_done
.Lvfs_replace_denied:
    mov rax, -13
    jmp .Lvfs_replace_done
.Lvfs_replace_fault:
    mov rax, -14
    jmp .Lvfs_replace_done
.Lvfs_replace_io:
    mov rax, -5
.Lvfs_replace_done:
    pop r15
    pop r14
    pop rbp
    ret

# RDI source and RSI length. The only initial creation grant is state.txt.
vfs_create_state:
    push rbp
    push r14
    push r15
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lvfs_replace_denied
    test rsi, rsi
    jz .Lvfs_replace_bounds
    cmp rsi, VOLUME_SECTOR_BYTES
    ja .Lvfs_replace_bounds
    mov r15, rdi
    mov rbp, rsi
    call vfs_check_writable
    jc .Lvfs_create_readonly
    lea rdi, [rip + state_file_name]
    call volume_find
    jnc .Lvfs_create_exists
    cmp qword ptr [rbx + VOLUME_STATE], VOLUME_ENTRIES + 1
    jae .Lvfs_create_full
    mov r14, [rbx + VOLUME_GENERATION]
    inc r14
    js .Lvfs_replace_io
    mov rsi, r15
    mov rdx, rbp
    lea rdi, [rbx + VFS_IO_BUFFER]
    call copy_from_user
    jc .Lvfs_replace_fault

    call vfs_revoke_handles
    lea rdi, [rip + state_file_name]
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov rdx, rbp
    call volume_commit_create
    call vfs_remount_transaction
    jmp .Lvfs_replace_done
.Lvfs_create_readonly:
    mov rax, -30
    jmp .Lvfs_replace_done
.Lvfs_create_exists:
    mov rax, -17
    jmp .Lvfs_replace_done
.Lvfs_create_full:
    mov rax, -28
    jmp .Lvfs_replace_done

vfs_revoke_handles:
    lea rdi, [rbx + VFS_HANDLE_TABLE]
    mov ecx, VFS_HANDLE_COUNT * VFS_HANDLE_STRIDE / 8
    xor eax, eax
    rep stosq
    ret

# Carry reports the disk mutation. R14 is the expected new generation
# and RBP is the submitted byte count. Always verify the new mount.
vfs_remount_transaction:
    setc al
    push rax
    mov rdi, [rbx + VB_WORKSPACE + VB_CAPACITY]
    call volume_mount
    pop rdx
    jc .Lvfs_remount_failed
    test dl, dl
    jnz .Lvfs_remount_failed
    cmp [rbx + VOLUME_GENERATION], r14
    jne .Lvfs_remount_failed
    mov rax, rbp
    ret
.Lvfs_remount_failed:
    mov rax, -5
    ret

vfs_check_writable:
    cmp qword ptr [rbx + VOLUME_GENERATION], 0
    jle .Lvfs_write_unavailable
    cmp byte ptr [rbx + VB_WORKSPACE + VB_INITIALIZED], 1
    jne .Lvfs_write_unavailable
    mov eax, [rbx + VB_WORKSPACE + VB_NEGOTIATED]
    and eax, VB_FEATURE_RO | VB_FEATURE_FLUSH
    cmp eax, VB_FEATURE_FLUSH
    jne .Lvfs_write_unavailable
    clc
    ret
.Lvfs_write_unavailable:
    stc
    ret

state_file_name: .asciz "state.txt"
    .zero 22
