.equ VOLUME_TYPED_SLOT_MAGIC, 0x3330304c53564e49  # INVSL003
.equ VOLUME_TYPED_MAGIC, 0x3330305346564e49       # INVFS003
.equ VOLUME_TYPED_HEADER, 24
.equ VOLUME_TYPED_NEXT_ID, 20
.equ VOLUME_TYPED_ID, 48
.equ VOLUME_TYPED_PARENT, 50
.equ VOLUME_TYPED_KIND, 52
.equ VOLUME_TYPED_RESERVED, 53
.equ VOLUME_ROOT_ID, 1
.equ VOLUME_KIND_DIRECTORY, 1
.equ VOLUME_KIND_FILE, 2
.equ VOLUME_MAX_NEXT_ID, 65536

# RSI is the physical start of a typed candidate. Validate the full table and
# every ancestry chain. The shared generation probe checks data sectors.
volume_mount_typed:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    cld
    mov rbx, [r12 + CTX_WORKSPACE]
    call volume_unpublish
    mov [rbx + VOLUME_BASE], rsi
    mov rdi, rsi
    lea r13, [rbx + VOLUME_BUFFER]
    mov rsi, r13
    call virtio_block_read
    jc .Ltyped_bad

    movabs rax, VOLUME_TYPED_MAGIC
    cmp [r13], rax
    jne .Ltyped_bad
    cmp dword ptr [r13 + 8], VOLUME_TYPED
    jne .Ltyped_bad
    mov r14d, [r13 + 12]
    cmp r14d, VOLUME_ENTRIES
    ja .Ltyped_bad
    mov r15d, [r13 + 16]
    mov ebp, [r13 + VOLUME_TYPED_NEXT_ID]
    cmp ebp, VOLUME_ROOT_ID + 1
    jb .Ltyped_bad
    cmp ebp, VOLUME_MAX_NEXT_ID
    ja .Ltyped_bad
    lea rdi, [r13 + VOLUME_TYPED_HEADER]
    mov ecx, VOLUME_SECTOR_BYTES - VOLUME_TYPED_HEADER
    xor eax, eax
    repe scasb
    jne .Ltyped_bad

    lea r13, [rbx + VOLUME_DIRECTORY]
    mov rdi, [rbx + VOLUME_BASE]
    inc rdi
    mov rsi, r13
    call virtio_block_read
    jc .Ltyped_bad
    mov rdi, r13
    mov esi, VOLUME_SECTOR_BYTES
    call volume_crc32
    cmp eax, r15d
    jne .Ltyped_bad

    xor r15d, r15d  # One bit per allocated LBA.
    mov r11d, r14d
.Ltyped_record:
    test r11d, r11d
    jz .Ltyped_table_padding
    mov rdi, r13
    call volume_validate_name
    jc .Ltyped_bad
    lea rdi, [r13 + VOLUME_TYPED_RESERVED]
    mov ecx, VOLUME_ENTRY_BYTES - VOLUME_TYPED_RESERVED
    xor eax, eax
    repe scasb
    jne .Ltyped_bad
    movzx r10d, word ptr [r13 + VOLUME_TYPED_ID]
    cmp r10d, VOLUME_ROOT_ID
    jbe .Ltyped_bad
    cmp r10d, ebp
    jae .Ltyped_bad

    mov al, [r13 + VOLUME_TYPED_KIND]
    cmp al, VOLUME_KIND_DIRECTORY
    je .Ltyped_no_extent
    cmp al, VOLUME_KIND_FILE
    jne .Ltyped_bad
    mov edx, [r13 + VOLUME_LENGTH_FIELD]
    test edx, edx
    jz .Ltyped_no_extent
    cmp edx, VOLUME_SECTOR_BYTES
    ja .Ltyped_bad
    mov rax, [r13 + VOLUME_LBA_FIELD]
    cmp rax, 2
    jb .Ltyped_bad
    cmp rax, VOLUME_SLOT_SECTORS
    jae .Ltyped_bad
    bts r15d, eax
    jc .Ltyped_bad
    jmp .Ltyped_unique
.Ltyped_no_extent:
    mov rax, [r13 + VOLUME_LBA_FIELD]
    or rax, [r13 + VOLUME_LENGTH_FIELD]
    jnz .Ltyped_bad

.Ltyped_unique:
    lea r9, [rbx + VOLUME_DIRECTORY]
    mov dx, [r13 + VOLUME_TYPED_PARENT]
.Ltyped_prior_record:
    cmp r9, r13
    jae .Ltyped_next_record
    cmp [r9 + VOLUME_TYPED_ID], r10w
    je .Ltyped_bad
    cmp [r9 + VOLUME_TYPED_PARENT], dx
    jne .Ltyped_next_prior
    mov rdi, r13
    mov rsi, r9
    mov ecx, VOLUME_NAME_BYTES / 8
    repe cmpsq
    je .Ltyped_bad
.Ltyped_next_prior:
    add r9, VOLUME_ENTRY_BYTES
    jmp .Ltyped_prior_record
.Ltyped_next_record:
    add r13, VOLUME_ENTRY_BYTES
    dec r11d
    jmp .Ltyped_record

.Ltyped_table_padding:
    mov ecx, VOLUME_ENTRIES
    sub ecx, r14d
    shl ecx, 6
    jz .Ltyped_ancestry
    mov rdi, r13
    xor eax, eax
    repe scasb
    jne .Ltyped_bad
.Ltyped_ancestry:
    # Each parent must be a directory and reach the implicit root.
    # More links than records necessarily imply a cycle.
    mov r15, r13
    lea r13, [rbx + VOLUME_DIRECTORY]
.Ltyped_chain:
    cmp r13, r15
    jae .Ltyped_publish
    mov ax, [r13 + VOLUME_TYPED_PARENT]
    mov r8d, r14d
.Ltyped_parent:
    cmp ax, VOLUME_ROOT_ID
    je .Ltyped_next_chain
    dec r8d
    jz .Ltyped_bad
    lea r9, [rbx + VOLUME_DIRECTORY]
.Ltyped_parent_record:
    cmp r9, r15
    jae .Ltyped_bad
    cmp [r9 + VOLUME_TYPED_ID], ax
    je .Ltyped_parent_found
    add r9, VOLUME_ENTRY_BYTES
    jmp .Ltyped_parent_record
.Ltyped_parent_found:
    cmp byte ptr [r9 + VOLUME_TYPED_KIND], VOLUME_KIND_DIRECTORY
    jne .Ltyped_bad
    mov ax, [r9 + VOLUME_TYPED_PARENT]
    jmp .Ltyped_parent
.Ltyped_next_chain:
    add r13, VOLUME_ENTRY_BYTES
    jmp .Ltyped_chain

.Ltyped_publish:
    inc r14
    mov [rbx + VOLUME_STATE], r14
    mov dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    clc
    jmp .Ltyped_return
.Ltyped_bad:
    call volume_unpublish
    stc
.Ltyped_return:
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# RBX is the validated workspace. RDI selects the ordinal root regular file.
# Return its directory address or zero. Preserve RSI for the legacy copyout.
volume_typed_root_file_at:
    mov rcx, [rbx + VOLUME_STATE]
    lea rax, [rbx + VOLUME_DIRECTORY]
.Ltyped_root_record:
    dec rcx
    jz .Ltyped_root_end
    cmp word ptr [rax + VOLUME_TYPED_PARENT], VOLUME_ROOT_ID
    jne .Ltyped_root_skip
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Ltyped_root_skip
    test rdi, rdi
    jz .Ltyped_root_found
    dec rdi
.Ltyped_root_skip:
    add rax, VOLUME_ENTRY_BYTES
    jmp .Ltyped_root_record
.Ltyped_root_end:
    xor eax, eax
.Ltyped_root_found:
    ret
