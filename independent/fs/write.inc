# Init selects a replacement target. Typed grants belong to the active
# console and cover direct regular-file children of its writable directory.
vfs_open_write:
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    je vfs_open_typed_write
.Lvfs_write_open_flat:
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

vfs_open_typed_write:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lvfs_write_open_denied_direct
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_write_open_denied_direct
    test rsi, rsi
    jz .Lvfs_write_open_invalid
    cmp rsi, VOLUME_TYPED_PATH_BYTES
    ja .Lvfs_write_open_invalid
    sub rsp, VOLUME_TYPED_PATH_BYTES + 8
    call vfs_read_path_prefix
    test rax, rax
    js .Lvfs_write_typed_return
    cmp al, '/'
    jne .Lvfs_write_typed_flat

    mov rdx, rsp
    call vfs_read_typed_path
    test rax, rax
    js .Lvfs_write_typed_return
    mov rdi, rsp
    mov rsi, rax
    call vfs_resolve_scoped_write_parent
    test rax, rax
    js .Lvfs_write_typed_return
    mov rdi, rdx
    mov esi, eax
    call volume_typed_find_child
    test rax, rax
    jz .Lvfs_write_typed_missing
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lvfs_write_typed_directory
    sub rax, [rbx + VOLUME_DIR_PTR]
    shr rax, 6
    mov esi, VFS_RIGHT_TYPED_REPLACE
    add rsp, VOLUME_TYPED_PATH_BYTES + 8
    jmp vfs_issue_index
.Lvfs_write_typed_flat:
    add rsp, VOLUME_TYPED_PATH_BYTES + 8
    jmp .Lvfs_write_open_flat
.Lvfs_write_typed_missing:
    mov rax, -2
    jmp .Lvfs_write_typed_return
.Lvfs_write_typed_directory:
    mov rax, -21
.Lvfs_write_typed_return:
    add rsp, VOLUME_TYPED_PATH_BYTES + 8
    ret
.Lvfs_write_open_invalid:
    mov rax, -22
    ret
.Lvfs_write_open_denied_direct:
    mov rax, -13
    ret

# Resolve a canonical counted directory path and replace the session grant
# only after every check has succeeded. The mount never supplies this grant.
vfs_select_write_directory:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lvfs_write_grant_denied
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_write_grant_denied
    cmp qword ptr [rbx + VOLUME_STATE], 0
    je .Lvfs_write_grant_missing
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_write_grant_readonly
    sub rsp, 8
    call vfs_check_scoped_writer
    jc .Lvfs_write_grant_device
    call vfs_resolve_typed_path
    call volume_typed_directory_id
    test rax, rax
    js .Lvfs_write_grant_return
    mov [rbx + VFS_WRITE_DIRECTORY_ID], eax
    call vfs_revoke_handles
.Lvfs_write_grant_return:
    add rsp, 8
    ret
.Lvfs_write_grant_device:
    add rsp, 8
.Lvfs_write_grant_readonly:
    mov rax, -30
    ret
.Lvfs_write_grant_missing:
    mov rax, -2
    ret
.Lvfs_write_grant_denied:
    mov rax, -13
    ret

# RDI points to parsed components and RSI is their count. Return the allowed
# parent ID in RAX and the name pointer in RDX, or a negative errno in RAX.
# A zero session grant leaves the original exact /notes scope in effect.
vfs_resolve_write_parent:
    xor edx, edx
    jmp .Lvfs_write_parent_enter
vfs_resolve_scoped_write_parent:
    mov edx, 1
.Lvfs_write_parent_enter:
    test rsi, rsi
    jz .Lvfs_write_grant_denied
    push r14
    push r15
    sub rsp, 8
    mov [rsp], edx
    mov r14d, [rbx + VFS_WRITE_DIRECTORY_ID]
    test r14d, r14d
    jnz .Lvfs_write_parent_device
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    jne .Lvfs_write_parent_denied
    cmp rsi, 2
    jne .Lvfs_write_parent_denied
    cmp dword ptr [rdi], 0x65746f6e
    jne .Lvfs_write_parent_denied
    cmp dword ptr [rdi + 4], 's'
    jne .Lvfs_write_parent_denied
.Lvfs_write_parent_device:
    cmp dword ptr [rsp], 1
    jne .Lvfs_write_parent_legacy
    call vfs_check_scoped_writer
    jmp .Lvfs_write_parent_checked
.Lvfs_write_parent_legacy:
    call vfs_check_generation_writer
.Lvfs_write_parent_checked:
    jc .Lvfs_write_parent_readonly
    dec rsi
    mov r15, rsi
    shl r15, 5
    add r15, rdi
    call volume_typed_resolve
    call volume_typed_directory_id
    test rax, rax
    js .Lvfs_write_parent_return
    mov rdx, r15
    test r14d, r14d
    jz .Lvfs_write_parent_return
    cmp eax, r14d
    je .Lvfs_write_parent_return
.Lvfs_write_parent_denied:
    mov rax, -13
    jmp .Lvfs_write_parent_return
.Lvfs_write_parent_readonly:
    mov rax, -30
.Lvfs_write_parent_return:
    add rsp, 8
    pop r15
    pop r14
    ret

# RDI write handle, RSI user source, RDX byte count. Preflight copies the
# entire input before changing handle state or issuing any disk writes.
# After an attempt, old directory-index handles are revoked even if the
# device reports an uncertain result. Remount always revalidates the disk.
vfs_replace_file:
    push rbp
    push r14
    push r15
    cmp rdx, PAGE_SIZE
    ja .Lvfs_replace_bounds
    mov ecx, VFS_RIGHT_TYPED_REPLACE
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    je .Lvfs_replace_find
    mov ecx, VFS_RIGHT_REPLACE
    cmp rdx, VOLUME_SECTOR_BYTES
    ja .Lvfs_replace_bounds
    test rdx, rdx
    jz .Lvfs_replace_bounds
.Lvfs_replace_find:
    mov rbp, rdx
    call .Lvfs_replace_prepare
    test rax, rax
    js .Lvfs_replace_done
    lea rdi, [rbx + VFS_IO_BUFFER]
    mov rdx, rbp
    call copy_from_user
    jc .Lvfs_replace_fault
    jmp .Lvfs_replace_commit

# V4/V5 replacement from two readable, page-contained user slices. RDI holds
# the handle, RSI/RDX the first slice, and R10/R8 the second slice.
.if VFS_IO_BYTES < 2 * PAGE_SIZE
    .error "paired replacement exceeds the VFS staging buffer"
.endif
vfs_replace_pair:
    push rbp
    push r14
    push r15
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_replace_bounds
    cmp qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_EXPANDED_SLOT_SECTORS
    je .Lvfs_replace_pair_shape
    cmp qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_V5_SLOT_SECTORS
    jne .Lvfs_replace_bounds
.Lvfs_replace_pair_shape:
    lea rax, [rdx - 1]
    cmp rax, PAGE_SIZE - 1
    ja .Lvfs_replace_bounds
    lea rax, [r8 - 1]
    cmp rax, PAGE_SIZE - 1
    ja .Lvfs_replace_bounds
    sub rsp, 16
    mov [rsp], r10
    mov [rsp + 8], r8
    mov rbp, rdx
    mov ecx, VFS_RIGHT_TYPED_REPLACE
    call .Lvfs_replace_prepare
    test rax, rax
    js .Lvfs_replace_pair_done

    lea rdi, [rbx + VFS_IO_BUFFER]
    mov rdx, rbp
    call copy_from_user
    jc .Lvfs_replace_pair_fault
    lea rdi, [rbx + VFS_IO_BUFFER + rbp]
    mov rsi, [rsp]
    mov rdx, [rsp + 8]
    call copy_from_user
    jc .Lvfs_replace_pair_fault
    add rbp, [rsp + 8]
    add rsp, 16
    jmp .Lvfs_replace_commit
.Lvfs_replace_pair_fault:
    mov rax, -14
.Lvfs_replace_pair_done:
    add rsp, 16
    jmp .Lvfs_replace_done

# V5 replacement from up to four slices. RDI holds the output handle,
# RSI the array of {address, length} qword pairs, and RDX the count.
.equ VFS_REPLACE_SLICE_BYTES, 16
.equ VFS_REPLACE_SLICE_COUNT, 4
.equ VFS_REPLACE_SLICES_BYTES, VFS_REPLACE_SLICE_COUNT * VFS_REPLACE_SLICE_BYTES
.if VFS_REPLACE_SLICE_COUNT * PAGE_SIZE != VFS_IO_BYTES
    .error "replacement slice limit does not match the VFS staging buffer"
.endif
vfs_replace_slices:
    push rbp
    push r14
    push r15
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_replace_bounds
    cmp qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_V5_SLOT_SECTORS
    jne .Lvfs_replace_bounds
    lea rax, [rdx - 1]
    cmp rax, VFS_REPLACE_SLICE_COUNT - 1
    ja .Lvfs_replace_bounds
    shl edx, 4
    push rsi
    push rdx
    mov ecx, VFS_RIGHT_TYPED_REPLACE
    call .Lvfs_replace_prepare
    pop rdx
    pop rsi
    test rax, rax
    js .Lvfs_replace_done

    sub rsp, VFS_REPLACE_SLICES_BYTES
    mov rdi, rsp
    call copy_from_user
    jc .Lvfs_replace_slices_fault
    mov r8, rsp
    lea r10, [rsp + rdx]
    xor ebp, ebp
.Lvfs_replace_slice:
    mov rdx, [r8 + 8]
    lea rax, [rdx - 1]
    cmp rax, PAGE_SIZE - 1
    ja .Lvfs_replace_slices_bounds
    mov rsi, [r8]
    lea rdi, [rbx + VFS_IO_BUFFER + rbp]
    call copy_from_user
    jc .Lvfs_replace_slices_fault
    add rbp, rdx
    add r8, VFS_REPLACE_SLICE_BYTES
    cmp r8, r10
    jb .Lvfs_replace_slice
    add rsp, VFS_REPLACE_SLICES_BYTES
    jmp .Lvfs_replace_commit
.Lvfs_replace_slices_bounds:
    add rsp, VFS_REPLACE_SLICES_BYTES
    jmp .Lvfs_replace_bounds
.Lvfs_replace_slices_fault:
    add rsp, VFS_REPLACE_SLICES_BYTES
    jmp .Lvfs_replace_fault

.Lvfs_replace_commit:
    call vfs_revoke_handles
    mov rdi, r15
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov rdx, rbp
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    je .Lvfs_replace_typed
    call volume_commit_file
    jmp .Lvfs_replace_verify
.Lvfs_replace_typed:
    call volume_commit_typed_file
.Lvfs_replace_verify:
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

# RDI handle, ECX required right. Return errno or zero, with the checked
# index in R15 and the expected new generation in R14.
.Lvfs_replace_prepare:
    push rcx
    call vfs_find
    pop rcx
    test rdx, rdx
    jz .Lvfs_replace_prepare_denied
    cmp [rdx + VFS_HANDLE_RIGHTS], rcx
    jne .Lvfs_replace_prepare_denied
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    jne .Lvfs_replace_prepare_readonly
    mov r15, [rdx + VFS_HANDLE_INDEX]
    call vfs_check_generation_writer
    jc .Lvfs_replace_prepare_io
    mov r14, [rbx + VOLUME_GENERATION]
    inc r14
    js .Lvfs_replace_prepare_io
    xor eax, eax
    ret
.Lvfs_replace_prepare_denied:
    mov rax, -13
    ret
.Lvfs_replace_prepare_io:
    mov rax, -5
    ret
.Lvfs_replace_prepare_readonly:
    mov rax, -30
    ret

# RDI source and RSI length. The only initial creation grant is state.txt.
vfs_create_state:
    push rbp
    push r14
    push r15
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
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
.if !INVARIANT_INSTALLED_DISK
    sub rsp, 8
    call v6_tx_reset
    add rsp, 8
.endif
    lea rdi, [rbx + VFS_HANDLE_TABLE]
    mov ecx, VFS_HANDLE_COUNT * VFS_HANDLE_STRIDE / 8
    xor eax, eax
    rep stosq
    ret

# Carry reports the disk mutation. R14 is the expected new generation
# and RBP is the submitted byte count. Always verify the new mount.
vfs_remount_transaction:
    jnc .Lvfs_remount_attempt
    cmp eax, -28
    jne .Lvfs_remount_io_failed
    mov rax, -28
    ret
.Lvfs_remount_io_failed:
    stc
.Lvfs_remount_attempt:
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
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    jne .Lvfs_write_unavailable
.Lvfs_check_writer_device:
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

vfs_check_scoped_writer:
    jmp .Lvfs_check_writer_device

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
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_state_denied
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    je vfs_note_mutation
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

.equ VFS_NOTE_DEST_PATH, VOLUME_TYPED_PATH_BYTES
.equ VFS_NOTE_RENAME, 2 * VOLUME_TYPED_PATH_BYTES
.equ VFS_NOTE_PARENT, VFS_NOTE_RENAME + 4
.equ VFS_NOTE_OBJECT, VFS_NOTE_PARENT + 4
.equ VFS_NOTE_NEXT_ID, VFS_NOTE_OBJECT + 4
.equ VFS_NOTE_COUNT, VFS_NOTE_NEXT_ID + 4
.equ VFS_NOTE_EXTENT, VFS_NOTE_COUNT + 8
.equ VFS_NOTE_CONTENT, VFS_NOTE_EXTENT + 8
.equ VFS_NOTE_SOURCE_NAME, VFS_NOTE_CONTENT + 8
.equ VFS_NOTE_DEST_NAME, VFS_NOTE_SOURCE_NAME + 8
.equ VFS_NOTE_LOCALS, 2 * VOLUME_TYPED_PATH_BYTES + 64

# Typed 24/25 accept paths to direct children of the writable directory.
# R8D is one for rename and zero for remove.
vfs_note_mutation:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lvfs_state_denied
    push rbp
    push r14
    push r15
    sub rsp, VFS_NOTE_LOCALS
    mov [rsp + VFS_NOTE_RENAME], r8d
    mov rbp, rdx
    mov r15, r10

    mov rdx, rsp
    call vfs_read_typed_path
    test rax, rax
    js .Lvfs_note_mutation_return
    mov rdi, rsp
    mov rsi, rax
    call vfs_resolve_write_parent
    test rax, rax
    js .Lvfs_note_mutation_return
    mov [rsp + VFS_NOTE_PARENT], eax
    mov [rsp + VFS_NOTE_SOURCE_NAME], rdx
    cmp dword ptr [rsp + VFS_NOTE_RENAME], 0
    je .Lvfs_note_mutation_source
    mov rdi, rbp
    mov rsi, r15
    lea rdx, [rsp + VFS_NOTE_DEST_PATH]
    call vfs_read_typed_path
    test rax, rax
    js .Lvfs_note_mutation_return
    lea rdi, [rsp + VFS_NOTE_DEST_PATH]
    mov rsi, rax
    call vfs_resolve_write_parent
    test rax, rax
    js .Lvfs_note_mutation_return
    cmp eax, [rsp + VFS_NOTE_PARENT]
    jne .Lvfs_note_mutation_denied
    mov [rsp + VFS_NOTE_DEST_NAME], rdx

.Lvfs_note_mutation_source:
    mov rdi, [rsp + VFS_NOTE_SOURCE_NAME]
    mov esi, [rsp + VFS_NOTE_PARENT]
    call volume_typed_find_child
    test rax, rax
    jz .Lvfs_note_mutation_missing
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lvfs_note_mutation_directory

    movzx edx, word ptr [rax + VOLUME_TYPED_ID]
    mov [rsp + VFS_NOTE_OBJECT], edx
    mov rdx, [rax + VOLUME_LBA_FIELD]
    mov [rsp + VFS_NOTE_EXTENT], rdx
    mov rdx, [rax + VOLUME_LENGTH_FIELD]
    mov [rsp + VFS_NOTE_CONTENT], rdx
    lea rcx, [rbx + VOLUME_DIRECTORY]
    sub rax, rcx
    shr rax, 6
    mov rbp, rax
    mov eax, [rbx + VOLUME_NEXT_OBJECT_ID]
    mov [rsp + VFS_NOTE_NEXT_ID], eax
    mov rax, [rbx + VOLUME_STATE]
    mov [rsp + VFS_NOTE_COUNT], rax

    xor r15d, r15d
    cmp dword ptr [rsp + VFS_NOTE_RENAME], 0
    je .Lvfs_note_mutation_remove
    mov r15, [rsp + VFS_NOTE_DEST_NAME]
    mov rdi, r15
    mov esi, [rsp + VFS_NOTE_PARENT]
    call volume_typed_find_child
    test rax, rax
    jnz .Lvfs_note_mutation_exists
    jmp .Lvfs_note_mutation_commit
.Lvfs_note_mutation_remove:
    dec qword ptr [rsp + VFS_NOTE_COUNT]

.Lvfs_note_mutation_commit:
    mov r14, [rbx + VOLUME_GENERATION]
    inc r14
    js .Lvfs_note_mutation_io
    call vfs_revoke_handles
    mov rdi, rbp
    xor ebp, ebp
    test r15, r15
    jz .Lvfs_note_mutation_commit_remove
    mov rsi, r15
    call volume_commit_typed_rename
    jmp .Lvfs_note_mutation_verify
.Lvfs_note_mutation_commit_remove:
    call volume_commit_typed_remove

.Lvfs_note_mutation_verify:
    call vfs_remount_transaction
    test rax, rax
    jnz .Lvfs_note_mutation_return
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_note_mutation_io
    mov eax, [rsp + VFS_NOTE_NEXT_ID]
    cmp [rbx + VOLUME_NEXT_OBJECT_ID], eax
    jne .Lvfs_note_mutation_io
    mov rax, [rsp + VFS_NOTE_COUNT]
    cmp [rbx + VOLUME_STATE], rax
    jne .Lvfs_note_mutation_io
    mov esi, [rsp + VFS_NOTE_PARENT]
    test r15, r15
    jz .Lvfs_note_mutation_verify_remove
    mov rdi, r15
    call volume_typed_find_child
    test rax, rax
    jz .Lvfs_note_mutation_io
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lvfs_note_mutation_io
    mov edx, [rsp + VFS_NOTE_OBJECT]
    cmp [rax + VOLUME_TYPED_ID], dx
    jne .Lvfs_note_mutation_io
    mov rdx, [rsp + VFS_NOTE_EXTENT]
    cmp [rax + VOLUME_LBA_FIELD], rdx
    jne .Lvfs_note_mutation_io
    mov rdx, [rsp + VFS_NOTE_CONTENT]
    cmp [rax + VOLUME_LENGTH_FIELD], rdx
    jne .Lvfs_note_mutation_io
    xor eax, eax
    jmp .Lvfs_note_mutation_return
.Lvfs_note_mutation_verify_remove:
    mov rdi, [rsp + VFS_NOTE_SOURCE_NAME]
    call volume_typed_find_child
    test rax, rax
    jz .Lvfs_note_mutation_return
.Lvfs_note_mutation_io:
    mov rax, -5
    jmp .Lvfs_note_mutation_return
.Lvfs_note_mutation_denied:
    mov rax, -13
    jmp .Lvfs_note_mutation_return
.Lvfs_note_mutation_missing:
    mov rax, -2
    jmp .Lvfs_note_mutation_return
.Lvfs_note_mutation_directory:
    mov rax, -21
    jmp .Lvfs_note_mutation_return
.Lvfs_note_mutation_exists:
    mov rax, -17
.Lvfs_note_mutation_return:
    add rsp, VFS_NOTE_LOCALS
    pop r15
    pop r14
    pop rbp
    ret

.equ VFS_NODE_OBJECT, VOLUME_TYPED_PATH_BYTES
.equ VFS_NODE_PARENT, VFS_NODE_OBJECT + 4
.equ VFS_NODE_KIND, VFS_NODE_PARENT + 4
.equ VFS_NODE_LENGTH, VFS_NODE_KIND + 4
.equ VFS_NODE_SOURCE, VFS_NODE_LENGTH + 4
.equ VFS_NODE_CRC, VFS_NODE_SOURCE + 8
.equ VFS_NODE_COUNT, VFS_NODE_CRC + 4
.equ VFS_NODE_LOCALS, VOLUME_TYPED_PATH_BYTES + 32

# RDI/RSI is the counted absolute path of a new typed object.
vfs_mkdir:
    mov r8d, VOLUME_KIND_DIRECTORY
    xor r9d, r9d
    jmp .Lvfs_create_typed_node
vfs_touch_note:
    mov r8d, VOLUME_KIND_FILE
    xor r9d, r9d
    jmp .Lvfs_create_typed_node

# RDI is the owned read handle and RSI/RDX is the destination path.
vfs_copy_note:
    test rdi, rdi
    jz .Lvfs_node_denied
    mov r9, rdi
    mov rdi, rsi
    mov rsi, rdx
    mov r8d, VOLUME_KIND_FILE
.Lvfs_create_typed_node:
    cmp byte ptr [rbx + CONSOLE_ACTIVE], 1
    jne .Lvfs_node_denied
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_node_denied
    push rbp
    push r14
    push r15
    sub rsp, VFS_NODE_LOCALS
    mov [rsp + VFS_NODE_KIND], r8d
    mov [rsp + VFS_NODE_SOURCE], r9
    mov dword ptr [rsp + VFS_NODE_LENGTH], 0
    mov dword ptr [rsp + VFS_NODE_CRC], 0
    mov rdx, rsp
    call vfs_read_typed_path
    test rax, rax
    js .Lvfs_node_return
    cmp qword ptr [rbx + VOLUME_STATE], 0
    je .Lvfs_node_unmounted
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_node_readonly
    mov rsi, rax
    mov rdi, rsp
    cmp dword ptr [rsp + VFS_NODE_KIND], VOLUME_KIND_FILE
    je .Lvfs_node_file_parent

    test rsi, rsi
    jz .Lvfs_node_invalid
    call vfs_check_generation_writer
    jc .Lvfs_node_readonly
    dec rsi
    mov r15, rsi
    shl r15, 5
    add r15, rsp
    call volume_typed_resolve
    call volume_typed_directory_id
    mov rdx, r15
    jmp .Lvfs_node_parent_result
.Lvfs_node_file_parent:
    call vfs_resolve_write_parent
.Lvfs_node_parent_result:
    test rax, rax
    js .Lvfs_node_return
    mov r15, rdx
    mov ebp, eax
    mov rdi, r15
    mov esi, ebp
    call volume_typed_find_child
    test rax, rax
    jnz .Lvfs_node_exists
    cmp qword ptr [rbx + VOLUME_STATE], VOLUME_ENTRIES + 1
    jae .Lvfs_node_full
    cmp dword ptr [rbx + VOLUME_NEXT_OBJECT_ID], VOLUME_MAX_NEXT_ID
    jae .Lvfs_node_full
    mov r14, [rbx + VOLUME_GENERATION]
    inc r14
    js .Lvfs_node_io

    mov rdi, [rsp + VFS_NODE_SOURCE]
    test rdi, rdi
    jz .Lvfs_node_commit
    # The full source is loaded and checked before any handle revocation
    # or writes to the inactive generation.
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov edx, VFS_IO_BYTES
    call vfs_load_handle
    test rax, rax
    js .Lvfs_node_return
    mov [rsp + VFS_NODE_LENGTH], eax
    lea rdi, [rbx + VFS_IO_BUFFER]
    mov rsi, rax
    call volume_crc32
    mov [rsp + VFS_NODE_CRC], eax

.Lvfs_node_commit:
    mov eax, [rbx + VOLUME_STATE]
    inc eax
    mov [rsp + VFS_NODE_COUNT], eax
    mov eax, [rbx + VOLUME_NEXT_OBJECT_ID]
    mov [rsp + VFS_NODE_OBJECT], eax
    mov [rsp + VFS_NODE_PARENT], ebp
    call vfs_revoke_handles
    mov rdi, r15
    mov esi, ebp
    mov edx, [rsp + VFS_NODE_KIND]
    lea rcx, [rbx + VFS_IO_BUFFER]
    mov r8d, [rsp + VFS_NODE_LENGTH]
    xor ebp, ebp
    call volume_commit_typed_node
    call vfs_remount_transaction
    test rax, rax
    jnz .Lvfs_node_return
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_node_io
    mov ecx, [rsp + VFS_NODE_COUNT]
    cmp [rbx + VOLUME_STATE], ecx
    jne .Lvfs_node_io
    mov ecx, [rsp + VFS_NODE_OBJECT]
    inc ecx
    cmp [rbx + VOLUME_NEXT_OBJECT_ID], ecx
    jne .Lvfs_node_io

    # Confirm the expected object and parent on the published snapshot.
    mov rdi, r15
    mov esi, [rsp + VFS_NODE_PARENT]
    call volume_typed_find_child
    test rax, rax
    jz .Lvfs_node_io
    mov ecx, [rsp + VFS_NODE_KIND]
    cmp [rax + VOLUME_TYPED_KIND], cl
    jne .Lvfs_node_io
    mov ecx, [rsp + VFS_NODE_OBJECT]
    cmp [rax + VOLUME_TYPED_ID], cx
    jne .Lvfs_node_io
    mov ecx, [rsp + VFS_NODE_CRC]
    cmp [rax + VOLUME_CRC_FIELD], ecx
    jne .Lvfs_node_io
    mov ecx, [rsp + VFS_NODE_LENGTH]
    cmp [rax + VOLUME_LENGTH_FIELD], ecx
    jne .Lvfs_node_io
    mov eax, ecx
    jmp .Lvfs_node_return
.Lvfs_node_invalid:
    mov rax, -22
    jmp .Lvfs_node_return
.Lvfs_node_unmounted:
    mov rax, -2
    jmp .Lvfs_node_return
.Lvfs_node_readonly:
    mov rax, -30
    jmp .Lvfs_node_return
.Lvfs_node_exists:
    mov rax, -17
    jmp .Lvfs_node_return
.Lvfs_node_full:
    mov rax, -28
    jmp .Lvfs_node_return
.Lvfs_node_io:
    mov rax, -5
.Lvfs_node_return:
    add rsp, VFS_NODE_LOCALS
    pop r15
    pop r14
    pop rbp
    ret
.Lvfs_node_denied:
    mov rax, -13
    ret
