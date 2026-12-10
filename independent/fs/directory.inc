.equ VOLUME_TYPED_SLOT_MAGIC, 0x3330304c53564e49  # INVSL003
.equ VOLUME_EXPANDED_MAGIC, 0x3430305346564e49  # INVFS004
.equ VOLUME_V5_MAGIC, 0x3530305346564e49  # INVFS005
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
.equ VOLUME_TYPED_PATH_BYTES, VOLUME_ENTRIES * VOLUME_NAME_BYTES

# RSI is the physical start of a typed candidate. Validate the full table and
# every ancestry chain. The shared generation probe checks data sectors.
volume_mount_typed:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    sub rsp, VOLUME_OCCUPANCY_BYTES
    cld
    mov rbx, [r12 + CTX_WORKSPACE]
    call volume_unpublish
    mov [rbx + VOLUME_BASE], rsi
    mov rdi, rsi
    lea r13, [rbx + VOLUME_BUFFER]
    mov rsi, r13
    call volume_read_sector
    jc .Ltyped_bad

    movabs rax, VOLUME_TYPED_MAGIC
    mov ecx, VOLUME_TYPED
    cmp qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_EXPANDED_SLOT_SECTORS
    je .Ltyped_v4_header
    cmp qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_V5_SLOT_SECTORS
    jne .Ltyped_check_header
    movabs rax, VOLUME_V5_MAGIC
    mov ecx, 5
    jmp .Ltyped_check_header
.Ltyped_v4_header:
    movabs rax, VOLUME_EXPANDED_MAGIC
    mov ecx, 4
.Ltyped_check_header:
    cmp [r13], rax
    jne .Ltyped_bad
    cmp [r13 + 8], ecx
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
    call volume_read_sector
    jc .Ltyped_bad
    mov rdi, r13
    mov esi, VOLUME_SECTOR_BYTES
    call volume_crc32
    cmp eax, r15d
    jne .Ltyped_bad

    mov rax, [rbx + VOLUME_SLOT_PAYLOAD]
    call volume_typed_file_limit
    mov r8d, eax
    mov qword ptr [rsp], 0
    mov qword ptr [rsp + 8], 0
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
    cmp edx, r8d
    ja .Ltyped_bad
    mov rax, [r13 + VOLUME_LBA_FIELD]
    cmp rax, VOLUME_TYPED_DATA_FIRST
    jb .Ltyped_bad
    cmp rax, [rbx + VOLUME_SLOT_PAYLOAD]
    jae .Ltyped_bad
    lea ecx, [rdx + VOLUME_SECTOR_BYTES - 1]
    shr ecx, 9
    lea rdx, [rax + rcx]
    cmp rdx, [rbx + VOLUME_SLOT_PAYLOAD]
    ja .Ltyped_bad
    # The checked extent lies inside the map. The memory form indexes
    # both qwords, so sectors above 63 remain distinct.
.Ltyped_mark_extent:
    bts qword ptr [rsp], rax
    jc .Ltyped_bad
    inc rax
    cmp rax, rdx
    jb .Ltyped_mark_extent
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
    mov [rbx + VOLUME_NEXT_OBJECT_ID], ebp
    clc
    jmp .Ltyped_return
.Ltyped_bad:
    call volume_unpublish
    stc
.Ltyped_return:
    lea rsp, [rsp + VOLUME_OCCUPANCY_BYTES]
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# RDI/RSI describe a trusted, nonempty counted path of up to 256 bytes.
# RDX points to space for eight padded names. Return a component count or -22.
volume_typed_parse_path:
    cmp byte ptr [rdi], '/'
    jne .Ltyped_path_invalid
    cmp rsi, 1
    je .Ltyped_path_root
    push rbp
    push r14
    push r15

    # Reuse the mount's padded-name rules after splitting the counted input.
    lea r14, [rdi + 1]
    lea r15, [rdi + rsi]
    mov r11, rdx
    mov rdi, r11
    mov ecx, VOLUME_TYPED_PATH_BYTES / 8
    xor eax, eax
    rep stosq
    xor ebp, ebp
.Ltyped_path_component:
    cmp ebp, VOLUME_ENTRIES
    jae .Ltyped_path_bad
    mov edx, ebp
    shl edx, 5
    lea r9, [r11 + rdx]
    xor ecx, ecx
.Ltyped_path_byte:
    cmp r14, r15
    je .Ltyped_path_component_end
    mov al, [r14]
    cmp al, '/'
    je .Ltyped_path_component_end
    cmp ecx, VOLUME_NAME_BYTES - 1
    jae .Ltyped_path_bad
    test al, al
    jz .Ltyped_path_bad
    mov [r9 + rcx], al
    inc r14
    inc ecx
    jmp .Ltyped_path_byte
.Ltyped_path_component_end:
    mov rdi, r9
    call volume_validate_name
    jc .Ltyped_path_bad
    inc ebp
    cmp r14, r15
    je .Ltyped_path_parsed
    inc r14
    jmp .Ltyped_path_component
.Ltyped_path_parsed:
    mov eax, ebp
    jmp .Ltyped_path_parse_return
.Ltyped_path_bad:
    mov rax, -22
.Ltyped_path_parse_return:
    pop r15
    pop r14
    pop rbp
    ret
.Ltyped_path_invalid:
    mov rax, -22
    ret
.Ltyped_path_root:
    xor eax, eax
    ret

# RDI points to padded path components and RSI is their count. Return a
# record, zero for root, or a negative errno.
volume_typed_resolve:
    test rsi, rsi
    jz .Ltyped_path_root
    push rbp
    push r14
    push r15
    mov r14, rdi
    mov rbp, rsi
    mov r15d, VOLUME_ROOT_ID
.Ltyped_path_lookup:
    mov rdi, r14
    mov esi, r15d
    call volume_typed_find_child
    test rax, rax
    jz .Ltyped_path_missing
    dec ebp
    jz .Ltyped_path_return
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_DIRECTORY
    jne .Ltyped_path_not_directory
    movzx r15d, word ptr [rax + VOLUME_TYPED_ID]
    add r14, VOLUME_NAME_BYTES
    jmp .Ltyped_path_lookup
.Ltyped_path_missing:
    mov rax, -2
    jmp .Ltyped_path_return
.Ltyped_path_not_directory:
    mov rax, -20
.Ltyped_path_return:
    pop r15
    pop r14
    pop rbp
    ret

# Convert a resolved record to its directory ID. Preserve lookup errors.
volume_typed_directory_id:
    test rax, rax
    js .Ltyped_directory_return
    jz .Ltyped_directory_root
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_DIRECTORY
    jne .Ltyped_directory_required
    movzx eax, word ptr [rax + VOLUME_TYPED_ID]
.Ltyped_directory_return:
    ret
.Ltyped_directory_root:
    mov eax, VOLUME_ROOT_ID
    ret
.Ltyped_directory_required:
    mov rax, -20
    ret

# RDI addresses a padded name and SI is the parent ID. Search both kinds.
# Return the matching record or zero.
volume_typed_find_child:
    mov r10, rdi
    mov r8d, esi
    mov r9, [rbx + VOLUME_STATE]
    lea rax, [rbx + VOLUME_DIRECTORY]
.Ltyped_find_record:
    cmp r9, 1
    jbe .Ltyped_find_missing
    dec r9
    cmp [rax + VOLUME_TYPED_PARENT], r8w
    jne .Ltyped_find_next
    mov rdi, r10
    mov rsi, rax
    mov ecx, VOLUME_NAME_BYTES / 8
    repe cmpsq
    je .Ltyped_find_done
.Ltyped_find_next:
    add rax, VOLUME_ENTRY_BYTES
    jmp .Ltyped_find_record
.Ltyped_find_missing:
    xor eax, eax
.Ltyped_find_done:
    ret

# Preserve RSI for the legacy root-file name copyout.
volume_typed_root_file_at:
    push rsi
    mov rsi, rdi
    mov edi, VOLUME_ROOT_ID
    mov edx, VOLUME_KIND_FILE
    call volume_typed_child_at
    pop rsi
    ret

# DI is the parent ID, RSI the child ordinal, and DL optionally filters by
# kind. Return a record pointer or zero when there are no more children.
volume_typed_child_at:
    mov rcx, [rbx + VOLUME_STATE]
    lea rax, [rbx + VOLUME_DIRECTORY]
.Ltyped_child_record:
    dec rcx
    jz .Ltyped_child_end
    cmp [rax + VOLUME_TYPED_PARENT], di
    jne .Ltyped_child_next
    test dl, dl
    jz .Ltyped_child_match
    cmp [rax + VOLUME_TYPED_KIND], dl
    jne .Ltyped_child_next
.Ltyped_child_match:
    test rsi, rsi
    jz .Ltyped_child_found
    dec rsi
.Ltyped_child_next:
    add rax, VOLUME_ENTRY_BYTES
    jmp .Ltyped_child_record
.Ltyped_child_end:
    xor eax, eax
.Ltyped_child_found:
    ret
