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
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    je .Lvfs_write_unavailable

vfs_check_generation_writer:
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
.equ STATE_FILE_NAME_LENGTH, . - state_file_name - 1
    .zero VOLUME_NAME_BYTES - STATE_FILE_NAME_LENGTH - 1

# Rename takes counted names in RDI/RSI and RDX/R10. Remove takes one
# counted name in RDI/RSI. Resolve permissions and collisions before I/O.
vfs_rename_state:
    mov r8d, 1
    jmp .Lvfs_state_mutation
vfs_remove_state:
    xor r8d, r8d
.Lvfs_state_mutation:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lvfs_state_denied
    push rbp
    push r14
    push r15
    sub rsp, 16
    mov [rsp], r8
    mov rbp, rdx
    mov r15, r10
    call vfs_state_name
    jc .Lvfs_state_return
    mov [rsp + 8], rax
    cmp qword ptr [rsp], 0
    je .Lvfs_state_remove_only
    mov rdi, rbp
    mov rsi, r15
    call vfs_state_name
    jc .Lvfs_state_return
    mov r15, rax
    jmp .Lvfs_state_resolve
.Lvfs_state_remove_only:
    xor r15d, r15d
.Lvfs_state_resolve:
    mov rdi, [rsp + 8]
    call volume_find
    jc .Lvfs_state_missing
    mov rbp, rax
    test r15, r15
    jz .Lvfs_state_check_writable
    mov rdi, r15
    call volume_find
    jnc .Lvfs_state_exists
.Lvfs_state_check_writable:
    call vfs_check_writable
    jc .Lvfs_state_readonly
    mov r14, [rbx + VOLUME_GENERATION]
    inc r14
    js .Lvfs_state_io

    call vfs_revoke_handles
    mov rdi, rbp
    xor ebp, ebp
    test r15, r15
    jz .Lvfs_state_remove
    mov rsi, r15
    call volume_commit_rename
    jmp .Lvfs_state_verify
.Lvfs_state_remove:
    call volume_commit_remove
.Lvfs_state_verify:
    call vfs_remount_transaction
    jmp .Lvfs_state_return
.Lvfs_state_missing:
    mov rax, -2
    jmp .Lvfs_state_return
.Lvfs_state_exists:
    mov rax, -17
    jmp .Lvfs_state_return
.Lvfs_state_readonly:
    mov rax, -30
    jmp .Lvfs_state_return
.Lvfs_state_io:
    mov rax, -5
.Lvfs_state_return:
    add rsp, 16
    pop r15
    pop r14
    pop rbp
    ret
.Lvfs_state_denied:
    mov rax, -13
    ret

# Return the canonical padded kernel name or an errno with carry set.
# Counted matching rejects embedded NULs, prefixes, and suffixes.
vfs_state_name:
    test rsi, rsi
    jz .Lvfs_state_name_bounds
    cmp rsi, VOLUME_NAME_BYTES - 1
    ja .Lvfs_state_name_bounds
    sub rsp, 40
    mov rdx, rsi
    mov rsi, rdi
    mov rdi, rsp
    call copy_from_user
    jc .Lvfs_state_name_fault
    lea rax, [rip + state_file_name]
    cmp rdx, offset STATE_FILE_NAME_LENGTH
    je .Lvfs_state_compare
    lea rax, [rip + state_backup_file_name]
    cmp rdx, offset STATE_BACKUP_NAME_LENGTH
    jne .Lvfs_state_name_denied
.Lvfs_state_compare:
    mov rsi, rax
    mov rdi, rsp
    mov rcx, rdx
    repe cmpsb
    jne .Lvfs_state_name_denied
    add rsp, 40
    clc
    ret
.Lvfs_state_name_denied:
    mov rax, -13
    jmp .Lvfs_state_name_reject
.Lvfs_state_name_fault:
    mov rax, -14
.Lvfs_state_name_reject:
    add rsp, 40
    stc
    ret
.Lvfs_state_name_bounds:
    mov rax, -22
    stc
    ret

state_backup_file_name: .asciz "state-backup.txt"
.equ STATE_BACKUP_NAME_LENGTH, . - state_backup_file_name - 1
    .zero VOLUME_NAME_BYTES - STATE_BACKUP_NAME_LENGTH - 1

.equ VFS_MKDIR_OBJECT, VOLUME_TYPED_PATH_BYTES
.equ VFS_MKDIR_PARENT, VFS_MKDIR_OBJECT + 4
.equ VFS_MKDIR_LOCALS, VOLUME_TYPED_PATH_BYTES + 16

# RDI/RSI is the counted absolute path of a new typed directory.
vfs_mkdir:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lvfs_mkdir_denied
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lvfs_mkdir_denied
    push rbp
    push r14
    push r15
    sub rsp, VFS_MKDIR_LOCALS
    mov rdx, rsp
    call vfs_read_typed_path
    test rax, rax
    js .Lvfs_mkdir_return
    jz .Lvfs_mkdir_invalid
    lea rbp, [rax - 1]  # All but the final component name the parent.
    mov r15, rbp
    shl r15, 5
    add r15, rsp

    cmp qword ptr [rbx + VOLUME_STATE], 0
    je .Lvfs_mkdir_unmounted
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_mkdir_readonly
    call vfs_check_generation_writer
    jc .Lvfs_mkdir_readonly
    mov rdi, rsp
    mov rsi, rbp
    call volume_typed_resolve
    test rax, rax
    js .Lvfs_mkdir_return
    mov ebp, VOLUME_ROOT_ID
    jz .Lvfs_mkdir_check_child
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_DIRECTORY
    jne .Lvfs_mkdir_not_directory
    movzx ebp, word ptr [rax + VOLUME_TYPED_ID]
.Lvfs_mkdir_check_child:
    mov rdi, r15
    mov esi, ebp
    call volume_typed_find_child
    test rax, rax
    jnz .Lvfs_mkdir_exists
    cmp qword ptr [rbx + VOLUME_STATE], VOLUME_ENTRIES + 1
    jae .Lvfs_mkdir_full
    cmp dword ptr [rbx + VOLUME_NEXT_OBJECT_ID], VOLUME_MAX_NEXT_ID
    jae .Lvfs_mkdir_full
    mov r14, [rbx + VOLUME_GENERATION]
    inc r14
    js .Lvfs_mkdir_io

    mov eax, [rbx + VOLUME_NEXT_OBJECT_ID]
    mov [rsp + VFS_MKDIR_OBJECT], eax
    mov [rsp + VFS_MKDIR_PARENT], ebp
    call vfs_revoke_handles
    mov rdi, r15
    mov esi, ebp
    xor ebp, ebp
    call volume_commit_mkdir
    call vfs_remount_transaction
    test rax, rax
    jnz .Lvfs_mkdir_return
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_mkdir_io
    mov ecx, [rsp + VFS_MKDIR_OBJECT]
    inc ecx
    cmp [rbx + VOLUME_NEXT_OBJECT_ID], ecx
    jne .Lvfs_mkdir_io

    # Confirm the expected directory and parent on the published snapshot.
    mov rdi, r15
    mov esi, [rsp + VFS_MKDIR_PARENT]
    call volume_typed_find_child
    test rax, rax
    jz .Lvfs_mkdir_io
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_DIRECTORY
    jne .Lvfs_mkdir_io
    mov ecx, [rsp + VFS_MKDIR_OBJECT]
    cmp [rax + VOLUME_TYPED_ID], cx
    jne .Lvfs_mkdir_io
    xor eax, eax
    jmp .Lvfs_mkdir_return
.Lvfs_mkdir_invalid:
    mov rax, -22
    jmp .Lvfs_mkdir_return
.Lvfs_mkdir_unmounted:
    mov rax, -2
    jmp .Lvfs_mkdir_return
.Lvfs_mkdir_readonly:
    mov rax, -30
    jmp .Lvfs_mkdir_return
.Lvfs_mkdir_not_directory:
    mov rax, -20
    jmp .Lvfs_mkdir_return
.Lvfs_mkdir_exists:
    mov rax, -17
    jmp .Lvfs_mkdir_return
.Lvfs_mkdir_full:
    mov rax, -28
    jmp .Lvfs_mkdir_return
.Lvfs_mkdir_io:
    mov rax, -5
.Lvfs_mkdir_return:
    add rsp, VFS_MKDIR_LOCALS
    pop r15
    pop r14
    pop rbp
    ret
.Lvfs_mkdir_denied:
    mov rax, -13
    ret
