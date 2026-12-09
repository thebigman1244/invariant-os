.equ VFS_NEXT_HANDLE, 105600
.equ VFS_HANDLE_TABLE, 105608
.equ VFS_HANDLE_ID, 0
.equ VFS_HANDLE_OWNER, 8
.equ VFS_HANDLE_COUNT, 8
.equ VFS_HANDLE_STRIDE, 16
.equ VFS_ROOT_OBJECT, 1
.equ VFS_PATH_BUFFER, 105800
.equ VFS_ROOT_NAME_BYTES, 9

# Access is granted by the kernel's initial policy. The returned name is
# opaque to user code and has a unique generation across task-ID reuse.
vfs_open_path:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lvfs_denied
    test rsi, rsi
    jz .Lvfs_bounds
    cmp rsi, 31
    ja .Lvfs_bounds
    mov rdx, rsi
    mov rsi, rdi
    lea rdi, [rbx + VFS_PATH_BUFFER]
    sub rsp, 8
    call copy_from_user
    lea rsp, [rsp + 8]
    jc .Lvfs_user_fault
    cmp rdx, VFS_ROOT_NAME_BYTES
    jne .Lvfs_missing
    lea rdi, [rbx + VFS_PATH_BUFFER]
    lea rsi, [rip + root_file_name]
    mov ecx, VFS_ROOT_NAME_BYTES
    repe cmpsb
    jne .Lvfs_missing
    mov edi, VFS_ROOT_OBJECT

vfs_open_root:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lvfs_denied
    cmp rdi, VFS_ROOT_OBJECT
    jne .Lvfs_missing
    cmp qword ptr [rbx + ROOT_FILE_LENGTH], 0
    je .Lvfs_missing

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
    mov rax, [rbx + VFS_NEXT_HANDLE]
    inc rax
    js .Lvfs_exhausted
    mov [rbx + VFS_NEXT_HANDLE], rax
    mov [rdx + VFS_HANDLE_ID], rax
    mov rcx, [r13 + TASK_PID]
    mov [rdx + VFS_HANDLE_OWNER], rcx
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

vfs_read_byte:
    sub rsp, 8
    call vfs_find
    add rsp, 8
    test rdx, rdx
    jz .Lvfs_denied
    cmp rsi, [rbx + ROOT_FILE_LENGTH]
    jae .Lvfs_bounds
    movzx eax, byte ptr [rbx + ROOT_FILE_BYTES + rsi]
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
