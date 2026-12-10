# Snapshot reads and volume validation share this buffer on the
# single-CPU, interrupt-masked storage path.
.equ VFS_IO_BUFFER, 131072
.equ VFS_IO_BYTES, VOLUME_TYPED_V5_FILE_BYTES
.if VFS_IO_BUFFER + VFS_IO_BYTES > WORKSPACE_BYTES
.error "VFS I/O buffer exceeds kernel workspace"
.endif
.equ VFS_NEXT_HANDLE, 105600
.equ VFS_HANDLE_TABLE, 105608
.equ VFS_HANDLE_ID, 0
.equ VFS_HANDLE_OWNER, 8
.equ VFS_HANDLE_INDEX, 16
.equ VFS_HANDLE_COUNT, 8
.equ VFS_HANDLE_RIGHTS, 24
.equ VFS_HANDLE_STRIDE, 32
.equ VFS_RIGHT_READ, 1
.equ VFS_RIGHT_REPLACE, 2
.equ VFS_RIGHT_TYPED_REPLACE, 3
.equ VFS_ROOT_OBJECT, 1
.equ VFS_PATH_BUFFER, VFS_HANDLE_TABLE + VFS_HANDLE_COUNT * VFS_HANDLE_STRIDE
.equ VFS_WRITE_DIRECTORY_ID, VFS_PATH_BUFFER + VOLUME_NAME_BYTES
.if VFS_WRITE_DIRECTORY_ID + 4 > KBD_WORKSPACE
.error "VFS workspace overlaps keyboard state"
.endif

# PID 1 can open legacy root names and, on a mounted typed volume,
# canonical absolute file paths. All granted handles remain read-only.
vfs_open_path:
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    je .Lvfs_open_typed
.Lvfs_open_flat:
    sub rsp, 8
    call vfs_resolve_path
    add rsp, 8
    jmp .Lvfs_open_read_index
.Lvfs_open_typed:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_denied
    test rsi, rsi
    jz .Lvfs_bounds
    cmp rsi, VOLUME_TYPED_PATH_BYTES
    ja .Lvfs_bounds

    sub rsp, 8
    call vfs_read_path_prefix
    test rax, rax
    js .Lvfs_open_typed_result
    cmp al, '/'
    jne .Lvfs_open_typed_flat
    call vfs_resolve_typed_path
.Lvfs_open_typed_result:
    add rsp, 8
    test rax, rax
    js .Lvfs_open_return
    jz .Lvfs_is_directory
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lvfs_is_directory
    sub rax, [rbx + VOLUME_DIR_PTR]
    shr rax, 6
    jmp .Lvfs_open_read_index
.Lvfs_open_typed_flat:
    add rsp, 8
    jmp .Lvfs_open_flat
.Lvfs_is_directory:
    mov rax, -21
    ret

# Safely read one byte without consuming the user's path pointer or length.
# The caller checks length before calling.
vfs_read_path_prefix:
    push rdi
    push rsi
    sub rsp, 8
    mov rsi, rdi
    mov rdi, rsp
    mov edx, 1
    call copy_from_user
    jc .Lvfs_path_prefix_fault
    movzx eax, byte ptr [rsp]
    jmp .Lvfs_path_prefix_return
.Lvfs_path_prefix_fault:
    mov rax, -14
.Lvfs_path_prefix_return:
    add rsp, 8
    pop rsi
    pop rdi
    ret

# Resolve a counted absolute path. Callers have checked the mount format
# and caller authority.
vfs_resolve_typed_path:
    sub rsp, VOLUME_TYPED_PATH_BYTES + 8
    mov rdx, rsp
    call vfs_read_typed_path
    test rax, rax
    js .Lvfs_typed_lookup_return
    mov rdi, rsp
    mov rsi, rax
    call volume_typed_resolve
.Lvfs_typed_lookup_return:
    add rsp, VOLUME_TYPED_PATH_BYTES + 8
    ret

# Copy and parse the entire counted user path. RDX is trusted scratch for
# the padded components. Return a component count, or a negative errno.
vfs_read_typed_path:
    test rsi, rsi
    jz .Lvfs_bounds
    cmp rsi, VOLUME_TYPED_PATH_BYTES
    ja .Lvfs_bounds
    sub rsp, VOLUME_TYPED_PATH_BYTES + 8
    mov [rsp + VOLUME_TYPED_PATH_BYTES], rdx
    mov rdx, rsi
    mov rsi, rdi
    mov rdi, rsp
    call copy_from_user
    jc .Lvfs_path_fault
    mov rdi, rsp
    mov rsi, rdx
    mov rdx, [rsp + VOLUME_TYPED_PATH_BYTES]
    call volume_typed_parse_path
    jmp .Lvfs_path_return
.Lvfs_path_fault:
    mov rax, -14
.Lvfs_path_return:
    add rsp, VOLUME_TYPED_PATH_BYTES + 8
    ret

vfs_resolve_path:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_denied
    test rsi, rsi
    jz .Lvfs_bounds
    cmp rsi, VOLUME_NAME_BYTES - 1
    ja .Lvfs_bounds

    lea rax, [rbx + VFS_PATH_BUFFER]
    xor ecx, ecx
    mov [rax], rcx
    mov [rax + 8], rcx
    mov [rax + 16], rcx
    mov [rax + 24], rcx
    mov rdx, rsi
    mov rsi, rdi
    mov rdi, rax
    sub rsp, 8
    call copy_from_user
    lea rsp, [rsp + 8]
    jc .Lvfs_user_fault

    # A counted path must not contain an embedded NUL.
    lea rdi, [rbx + VFS_PATH_BUFFER]
    mov ecx, edx
    xor eax, eax
    repne scasb
    je .Lvfs_missing
    lea rdi, [rbx + VFS_PATH_BUFFER]
    jmp vfs_resolve_name

# The legacy fixed object remains bound to hello.txt.
vfs_open_root:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_denied
    cmp rdi, VFS_ROOT_OBJECT
    jne .Lvfs_missing
    lea rdi, [rip + root_file_name]
    sub rsp, 8
    call vfs_resolve_name
    add rsp, 8
.Lvfs_open_read_index:
    test rax, rax
    js .Lvfs_open_return
    mov esi, VFS_RIGHT_READ
    jmp vfs_issue_index
.Lvfs_open_return:
    ret

vfs_resolve_name:
    sub rsp, 8
    call volume_find
    lea rsp, [rsp + 8]
    jc .Lvfs_missing
    ret

# RAX validated directory index, RSI right to grant.
vfs_issue_index:
    lea rdx, [rbx + VFS_HANDLE_TABLE]
    mov ecx, VFS_HANDLE_COUNT
.Lvfs_slot:
    cmp qword ptr [rdx + VFS_HANDLE_ID], 0
    je .Lvfs_issue
    add rdx, VFS_HANDLE_STRIDE
    loop .Lvfs_slot
    mov rax, -24
    ret
.Lvfs_issue:
    mov rcx, [rbx + VFS_NEXT_HANDLE]
    inc rcx
    js .Lvfs_exhausted
    mov [rdx + VFS_HANDLE_INDEX], rax
    mov [rdx + VFS_HANDLE_RIGHTS], rsi
    mov [rbx + VFS_NEXT_HANDLE], rcx
    mov [rdx + VFS_HANDLE_ID], rcx
    mov rax, [r13 + TASK_PID]
    mov [rdx + VFS_HANDLE_OWNER], rax
    mov rax, rcx
    ret
.Lvfs_exhausted:
    mov rax, -28
    ret

# Find RDI in the current task's handle table. RDX is the entry, or zero.
vfs_find:
    test rdi, rdi
    jz .Lvfs_find_missing
    lea rdx, [rbx + VFS_HANDLE_TABLE]
    mov ecx, VFS_HANDLE_COUNT
.Lvfs_find_next:
    cmp [rdx + VFS_HANDLE_ID], rdi
    je .Lvfs_find_owner
    add rdx, VFS_HANDLE_STRIDE
    loop .Lvfs_find_next
.Lvfs_find_missing:
    xor edx, edx
    ret
.Lvfs_find_owner:
    mov rax, [r13 + TASK_PID]
    cmp [rdx + VFS_HANDLE_OWNER], rax
    jne .Lvfs_find_missing
    ret

# Match an owned read handle against a counted absolute or root-relative
# typed path. Walk only the held record and its parents.
# RDI: handle, RSI: user path pointer, RDX: byte count.
.equ VFS_MATCH_COMPONENTS, VOLUME_TYPED_PATH_BYTES + 16
.equ VFS_MATCH_SCRATCH, VFS_MATCH_COMPONENTS + VOLUME_TYPED_PATH_BYTES
vfs_match_read_path:
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_denied
    lea rax, [rdx - 1]
    cmp rax, VOLUME_TYPED_PATH_BYTES - 1
    ja .Lvfs_bounds
    push rbp
    push r14
    push r15
    sub rsp, VFS_MATCH_SCRATCH
    mov r14, rsi
    mov r15, rdx
    call vfs_find
    test rdx, rdx
    jz .Lvfs_match_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], VFS_RIGHT_READ
    jne .Lvfs_match_denied
    mov rbp, [rdx + VFS_HANDLE_INDEX]
    shl rbp, 6
    add rbp, [rbx + VOLUME_DIR_PTR]

    mov rsi, r14
    mov rdx, r15
    lea rdi, [rsp + 1]
    call copy_from_user
    jc .Lvfs_match_fault
    lea rdi, [rsp + 1]
    cmp byte ptr [rdi], '/'
    je .Lvfs_match_parse
    cmp r15, VOLUME_TYPED_PATH_BYTES
    je .Lvfs_match_bounds
    dec rdi
    mov byte ptr [rdi], '/'
    inc r15
.Lvfs_match_parse:
    mov rsi, r15
    lea rdx, [rsp + VFS_MATCH_COMPONENTS]
    call volume_typed_parse_path
    test rax, rax
    js .Lvfs_match_done
    jz .Lvfs_match_denied
    mov r15, rax
    shl rax, 5
    lea r14, [rsp + VFS_MATCH_COMPONENTS + rax]
.Lvfs_match_component:
    sub r14, VOLUME_NAME_BYTES
    mov rsi, r14
    mov rdi, rbp
    mov ecx, VOLUME_NAME_BYTES / 8
    repe cmpsq
    jne .Lvfs_match_denied
    movzx eax, word ptr [rbp + VOLUME_TYPED_PARENT]
    dec r15d
    jz .Lvfs_match_root
    cmp eax, VOLUME_ROOT_ID
    je .Lvfs_match_denied
    mov rbp, [rbx + VOLUME_DIR_PTR]
    mov r10, [rbx + VOLUME_STATE]
    dec r10
.Lvfs_match_parent:
    test r10, r10
    jz .Lvfs_match_denied
    cmp ax, [rbp + VOLUME_TYPED_ID]
    je .Lvfs_match_component
    add rbp, VOLUME_ENTRY_BYTES
    dec r10
    jmp .Lvfs_match_parent
.Lvfs_match_root:
    cmp eax, VOLUME_ROOT_ID
    jne .Lvfs_match_denied
    xor eax, eax
    jmp .Lvfs_match_done
.Lvfs_match_fault:
    mov rax, -14
    jmp .Lvfs_match_done
.Lvfs_match_bounds:
    mov rax, -22
    jmp .Lvfs_match_done
.Lvfs_match_denied:
    mov rax, -13
.Lvfs_match_done:
    add rsp, VFS_MATCH_SCRATCH
    pop r15
    pop r14
    pop rbp
    ret

# RDI handle, RSI trusted buffer, RDX capacity. Return checked size or errno.
vfs_load_handle:
    push rdx
    call vfs_find
    test rdx, rdx
    jz .Lvfs_load_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], VFS_RIGHT_READ
    jne .Lvfs_load_denied
    mov rdi, [rdx + VFS_HANDLE_INDEX]
    mov rdx, [rsp]
    call volume_read_index
    jnc .Lvfs_load_done
    mov rax, -5
.Lvfs_load_done:
    add rsp, 8
    ret
.Lvfs_load_denied:
    add rsp, 8
    jmp .Lvfs_denied

vfs_read_byte:
.if !INVARIANT_INSTALLED_DISK
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    jne vfs_read_v6_byte
.endif
    push r14
    mov r14, rsi
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov edx, VFS_IO_BYTES
    call vfs_load_handle
    test rax, rax
    js .Lvfs_byte_done
    cmp r14, rax
    jae .Lvfs_byte_bounds
    movzx eax, byte ptr [rbx + VFS_IO_BUFFER + r14]
.Lvfs_byte_done:
    pop r14
    ret
.Lvfs_byte_bounds:
    pop r14
    jmp .Lvfs_bounds

# RDI handle, RSI offset, RDX user destination, R10 requested byte count.
# Read up to EOF, returning zero at EOF. Validate the entire copied span.
vfs_read_bulk:
.if !INVARIANT_INSTALLED_DISK
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    jne vfs_read_v6_bulk
.endif
    push rbp
    push r14
    push r15
    mov rbp, rsi
    mov r14, rdx
    mov r15, r10
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov edx, VFS_IO_BYTES
    call vfs_load_handle
    test rax, rax
    js .Lvfs_bulk_done
    cmp rbp, rax
    ja .Lvfs_bulk_bounds
    sub rax, rbp
    cmp r15, rax
    cmova r15, rax
    lea rsi, [rbx + VFS_IO_BUFFER + rbp]
    mov rdi, r14
    mov rdx, r15
    call copy_to_user
    jc .Lvfs_bulk_user_fault
    mov rax, r15
.Lvfs_bulk_done:
    pop r15
    pop r14
    pop rbp
    ret
.Lvfs_bulk_bounds:
    mov rax, -22
    jmp .Lvfs_bulk_done
.Lvfs_bulk_user_fault:
    mov rax, -14
    jmp .Lvfs_bulk_done

# RDI zero-based directory index, RSI user destination for a 32-byte name.
vfs_read_dir:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_denied
    mov rax, [rbx + VOLUME_STATE]
    test rax, rax
    jz .Lvfs_missing
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    je .Lvfs_dir_typed
    dec rax
    cmp rdi, rax
    jae .Lvfs_dir_end
    shl rdi, 6
    lea rax, [rbx + VOLUME_DIRECTORY + rdi]
    jmp .Lvfs_dir_copy
.Lvfs_dir_typed:
    sub rsp, 8
    call volume_typed_root_file_at
    add rsp, 8
    test rax, rax
    jz .Lvfs_dir_end
.Lvfs_dir_copy:
    mov rdi, rsi
    mov rsi, rax
    mov edx, VOLUME_NAME_BYTES
    sub rsp, 8
    call copy_to_user
    lea rsp, [rsp + 8]
    jc .Lvfs_user_fault
    mov eax, 1
    ret
.Lvfs_dir_end:
    xor eax, eax
    ret

# RDI/RSI: absolute directory path. RDX: child ordinal. R10: output for
# a padded 32-byte name and one kind byte. No output is touched at EOF.
vfs_read_typed_dir:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lvfs_denied
    cmp qword ptr [rbx + VOLUME_STATE], 0
    je .Lvfs_missing
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvfs_typed_unsupported

    push rbp
    push r15
    sub rsp, 40
    mov rbp, rdx
    mov r15, r10
    call vfs_resolve_typed_path
    test rax, rax
    js .Lvfs_typed_dir_return
    mov edi, VOLUME_ROOT_ID
    jz .Lvfs_typed_dir_child
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_DIRECTORY
    jne .Lvfs_typed_not_directory
    movzx edi, word ptr [rax + VOLUME_TYPED_ID]
.Lvfs_typed_dir_child:
    mov rsi, rbp
    xor edx, edx
    call volume_typed_child_at
    test rax, rax
    jz .Lvfs_typed_dir_return
    mov dl, [rax + VOLUME_TYPED_KIND]
    mov [rsp + VOLUME_NAME_BYTES], dl
    mov rsi, rax
    mov rdi, rsp
    mov ecx, VOLUME_NAME_BYTES / 8
    rep movsq
    mov rdi, r15
    mov rsi, rsp
    mov edx, VOLUME_NAME_BYTES + 1
    call copy_to_user
    jc .Lvfs_typed_dir_fault
    mov eax, 1
    jmp .Lvfs_typed_dir_return
.Lvfs_typed_dir_fault:
    mov rax, -14
    jmp .Lvfs_typed_dir_return
.Lvfs_typed_not_directory:
    mov rax, -20
.Lvfs_typed_dir_return:
    add rsp, 40
    pop r15
    pop rbp
    ret
.Lvfs_typed_unsupported:
    mov rax, -95
    ret

vfs_close:
    sub rsp, 8
    call vfs_find
    add rsp, 8
    test rdx, rdx
    jz .Lvfs_denied
.if !INVARIANT_INSTALLED_DISK
    push rdx
    call v6_tx_close_handle
    pop rdx
.endif
    mov qword ptr [rdx + VFS_HANDLE_ID], 0
    mov qword ptr [rdx + VFS_HANDLE_OWNER], 0
    xor eax, eax
    ret

# RDI is the terminating task's trusted PID. Empty slots have owner zero.
vfs_release_owner:
    test rdi, rdi
    jz .Lvfs_release_done
.if !INVARIANT_INSTALLED_DISK
    push rdi
    call v6_tx_release_owner
    pop rdi
.endif
    lea rdx, [rbx + VFS_HANDLE_TABLE]
    mov ecx, VFS_HANDLE_COUNT
.Lvfs_release_next:
    cmp [rdx + VFS_HANDLE_OWNER], rdi
    jne .Lvfs_release_skip
    mov qword ptr [rdx + VFS_HANDLE_ID], 0
    mov qword ptr [rdx + VFS_HANDLE_OWNER], 0
.Lvfs_release_skip:
    add rdx, VFS_HANDLE_STRIDE
    loop .Lvfs_release_next
.Lvfs_release_done:
    ret

.Lvfs_denied:
    mov rax, -13
    ret
.Lvfs_missing:
    mov rax, -2
    ret
.Lvfs_bounds:
    mov rax, -22
    ret
.Lvfs_user_fault:
    mov rax, -14
    ret
