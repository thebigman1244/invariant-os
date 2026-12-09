.equ VFS_IO_BUFFER, 105032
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
.equ VFS_ROOT_OBJECT, 1
.equ VFS_PATH_BUFFER, VFS_HANDLE_TABLE + VFS_HANDLE_COUNT * VFS_HANDLE_STRIDE

# The initial policy grants PID 1 access to validated root files.
vfs_open_path:
    sub rsp, 8
    call vfs_resolve_path
    add rsp, 8
    jmp .Lvfs_open_read_index

vfs_resolve_path:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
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
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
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

# RDI handle, RSI trusted 512-byte buffer. Return checked size or errno.
vfs_load_handle:
    sub rsp, 8
    call vfs_find
    test rdx, rdx
    jz .Lvfs_load_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], VFS_RIGHT_READ
    jne .Lvfs_load_denied
    mov rdi, [rdx + VFS_HANDLE_INDEX]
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
    push r14
    mov r14, rsi
    lea rsi, [rbx + VFS_IO_BUFFER]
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
    push rbp
    push r14
    push r15
    mov rbp, rsi
    mov r14, rdx
    mov r15, r10
    lea rsi, [rbx + VFS_IO_BUFFER]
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
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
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
    call volume_typed_root_file_at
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

vfs_close:
    sub rsp, 8
    call vfs_find
    add rsp, 8
    test rdx, rdx
    jz .Lvfs_denied
    mov qword ptr [rdx + VFS_HANDLE_ID], 0
    mov qword ptr [rdx + VFS_HANDLE_OWNER], 0
    xor eax, eax
    ret

# RDI is the terminating task's trusted PID. Empty slots have owner zero.
vfs_release_owner:
    test rdi, rdi
    jz .Lvfs_release_done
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
