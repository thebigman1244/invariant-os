.equ COMMIT_SECTOR, 512
.equ COMMIT_FIRST_SLOT, 1
.equ COMMIT_FIRST_DATA_SECTOR, 2
.equ COMMIT_DIRECTORY, COMMIT_SECTOR
.equ COMMIT_FOOTER, 2 * COMMIT_SECTOR
.equ COMMIT_OLD_BASE, 0
.equ COMMIT_NEW_BASE, 8
.equ COMMIT_FILE_SECTOR, 16
.equ COMMIT_DIRECTORY_CRC, 24
.equ COMMIT_CURRENT_BUFFER, 32
.equ COMMIT_NAME, 40
.equ COMMIT_OPERATION, 48
.equ COMMIT_TYPED_PARENT, 56
.equ COMMIT_TYPED_KIND, 60
.equ COMMIT_USED_SECTORS, 64
.equ COMMIT_RELEASE_START, COMMIT_USED_SECTORS + VOLUME_OCCUPANCY_BYTES
.equ COMMIT_RELEASE_END, COMMIT_RELEASE_START + 4
.equ COMMIT_WRITE_END, COMMIT_RELEASE_END + 4
.equ COMMIT_LOCALS, COMMIT_WRITE_END + 8
.equ COMMIT_REPLACE, 0
.equ COMMIT_CREATE, 1
.equ COMMIT_RENAME, 2
.equ COMMIT_REMOVE, 3
.equ COMMIT_TYPED_NODE, 4
.equ COMMIT_TYPED_REPLACE, 5

# RDI is a trusted NUL-padded name of 32 bytes, RSI is trusted content and
# RDX is its length. Create only when the name is absent from the directory.
volume_commit_create:
    test rdi, rdi
    jz .Lcommit_invalid
    test rsi, rsi
    jz .Lcommit_invalid
    test rdx, rdx
    jz .Lcommit_invalid
    cmp rdx, COMMIT_SECTOR
    ja .Lcommit_invalid
    push r13
    push r14
    push r15
    mov r13, rdi
    mov r14, rsi
    mov r15, rdx
    cld
    call volume_commit_name_available
    jc .Lcommit_create_bad
    mov rcx, r13
    mov rsi, r14
    mov rdx, r15
    pop r15
    pop r14
    pop r13
    mov r8d, COMMIT_CREATE
    jmp .Lcommit_data_change
.Lcommit_create_bad:
    pop r15
    pop r14
    pop r13
    jmp .Lcommit_invalid

# Replace one existing root file in a mounted generation volume.
# RDI directory index, RSI trusted file bytes, RDX byte count. Commit to the
# inactive region and leave the current mount intact until the caller remounts.
# Call with interrupts masked and no file handles that can survive a remount.
volume_commit_file:
    xor r8d, r8d
.Lcommit_data_change:
    test rdx, rdx
    jz .Lcommit_invalid
    cmp rdx, COMMIT_SECTOR
    ja .Lcommit_invalid
    jmp .Lcommit_legacy_prepare

# Replace a console-authorized typed file in place in the directory.
# RDI is the record index, RSI is trusted content and RDX is its length.
volume_commit_typed_file:
    test rdx, rdx
    jz .Lcommit_typed_file_args
    test rsi, rsi
    jz .Lcommit_invalid
.Lcommit_typed_file_args:
    mov r8d, COMMIT_TYPED_REPLACE
    jmp .Lcommit_typed_prepare

# RDI is a preflighted padded name, ESI its parent ID, EDX its kind,
# RCX its trusted content buffer, and R8 its byte count.
volume_commit_typed_node:
    test r8, r8
    jz .Lcommit_typed_node_args
    cmp edx, VOLUME_KIND_FILE
    jne .Lcommit_invalid
    test rcx, rcx
    jz .Lcommit_invalid
.Lcommit_typed_node_args:
    mov r10d, esi
    mov r11d, edx
    mov rsi, rcx
    mov rdx, r8
    mov rcx, rdi
    mov r8d, COMMIT_TYPED_NODE
    jmp .Lcommit_typed_prepare

# RDI directory index. Rename also takes a trusted padded name in RSI.
volume_commit_remove:
    mov r8d, COMMIT_REMOVE
    jmp .Lcommit_legacy_prepare
volume_commit_rename:
    test rsi, rsi
    jz .Lcommit_invalid
    push rdi
    push rsi
    sub rsp, 8
    cld
    mov rdi, rsi
    call volume_commit_name_available
    lea rsp, [rsp + 8]
    pop rcx
    pop rdi
    jc .Lcommit_invalid
    mov r8d, COMMIT_RENAME
    jmp .Lcommit_legacy_prepare

# Typed paths and sibling collisions have been resolved by the VFS.
# RDI is the regular file's index. Rename also takes a padded name in RSI.
volume_commit_typed_remove:
    mov r8d, COMMIT_REMOVE
    jmp .Lcommit_typed_prepare
volume_commit_typed_rename:
    mov rcx, rsi
    mov r8d, COMMIT_RENAME
    jmp .Lcommit_typed_prepare

.Lcommit_legacy_prepare:
    xor r9d, r9d
    jmp .Lcommit_prepare
.Lcommit_typed_prepare:
    mov r9d, VOLUME_TYPED

# Operations share one inactive-slot writer and footer publication.
# RCX holds the new name when creating or renaming. R8D identifies the
# operation and R9D is the required mount format.
.Lcommit_prepare:
    push rbp
    push rbx
    push r13
    push r14
    push r15
    sub rsp, COMMIT_LOCALS
    mov [rsp + COMMIT_NAME], rcx
    mov [rsp + COMMIT_OPERATION], r8
    mov qword ptr [rsp + COMMIT_FILE_SECTOR], 0
    mov qword ptr [rsp + COMMIT_USED_SECTORS], 0
    mov qword ptr [rsp + COMMIT_USED_SECTORS + 8], 0
    mov qword ptr [rsp + COMMIT_RELEASE_START], 0
    mov dword ptr [rsp + COMMIT_WRITE_END], 0
    cld
    mov rbp, rdx
    mov r15, rsi
    mov r14, [r12 + CTX_WORKSPACE]
    cmp [r14 + VOLUME_FORMAT], r9d
    jne .Lcommit_no_page
    cmp r8d, COMMIT_TYPED_NODE
    je .Lcommit_typed_size
    cmp r8d, COMMIT_TYPED_REPLACE
    jne .Lcommit_device
.Lcommit_typed_size:
    mov rax, [r14 + VOLUME_SLOT_PAYLOAD]
    call volume_typed_file_limit
    cmp rbp, rax
    ja .Lcommit_no_page
    cmp r8d, COMMIT_TYPED_NODE
    jne .Lcommit_device
    mov [rsp + COMMIT_TYPED_PARENT], r10d
    mov [rsp + COMMIT_TYPED_KIND], r11d
    cmp dword ptr [r14 + VOLUME_NEXT_OBJECT_ID], VOLUME_MAX_NEXT_ID
    jae .Lcommit_no_page
.Lcommit_device:
    mov eax, [r14 + VB_WORKSPACE + VB_NEGOTIATED]
    and eax, VB_FEATURE_RO | VB_FEATURE_FLUSH
    cmp eax, VB_FEATURE_FLUSH
    jne .Lcommit_no_page
    mov rax, [r14 + VOLUME_GENERATION]
    test rax, rax
    jz .Lcommit_no_page
    inc rax
    js .Lcommit_no_page
    mov rax, [r14 + VOLUME_STATE]
    test rax, rax
    jz .Lcommit_no_page
    dec rax
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_CREATE
    je .Lcommit_create_index
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_TYPED_NODE
    je .Lcommit_create_index
    cmp rdi, rax
    jae .Lcommit_no_page
    jmp .Lcommit_index_ready
.Lcommit_create_index:
    cmp rax, VOLUME_ENTRIES
    jae .Lcommit_no_page
    mov rdi, rax
.Lcommit_index_ready:
    mov rbx, rdi
    mov rax, [r14 + VOLUME_BASE]
    mov [rsp + COMMIT_OLD_BASE], rax
    mov edx, COMMIT_FIRST_SLOT
    mov rcx, [r14 + VOLUME_SLOT_PAYLOAD]
    add rcx, 2
    cmp eax, COMMIT_FIRST_SLOT
    cmove rdx, rcx
    mov [rsp + COMMIT_NEW_BASE], rdx
    call vm_zero_frame
    jc .Lcommit_no_page
    mov r13, rax

    lea rsi, [r14 + VOLUME_DIRECTORY]
    lea rdi, [r13 + COMMIT_DIRECTORY]
    mov ecx, COMMIT_SECTOR / 8
    rep movsq
    shl rbx, 6
    lea rdi, [r13 + COMMIT_DIRECTORY + rbx]
    cmp dword ptr [r14 + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lcommit_entry_operation
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_TYPED_NODE
    je .Lcommit_entry_operation
    cmp byte ptr [rdi + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lcommit_write_failed
.Lcommit_entry_operation:
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_REPLACE
    je .Lcommit_legacy_replace
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_TYPED_REPLACE
    je .Lcommit_typed_extent
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_REMOVE
    je .Lcommit_remove_entry
    mov rsi, [rsp + COMMIT_NAME]
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_RENAME
    je .Lcommit_rename_entry
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_TYPED_NODE
    je .Lcommit_typed_node_entry

    jmp .Lcommit_allocate_extent
.Lcommit_typed_extent:
    mov edx, [rdi + VOLUME_LBA_FIELD]
    mov eax, [rdi + VOLUME_LENGTH_FIELD]
    call .Lcommit_extent_end
    mov [rsp + COMMIT_RELEASE_START], edx
    mov [rsp + COMMIT_RELEASE_END], ecx
    mov [rsp + COMMIT_FILE_SECTOR], rdx
    test rbp, rbp
    jnz .Lcommit_allocate_extent
    mov qword ptr [rdi + VOLUME_LBA_FIELD], 0
    mov qword ptr [rdi + VOLUME_LENGTH_FIELD], 0
    jmp .Lcommit_directory_checksum

.Lcommit_allocate_extent:
    # Replacement can reuse its own sectors. Every other live record keeps
    # its full extent, including records after the selected entry.
    lea r8, [r13 + COMMIT_DIRECTORY]
    mov rax, [r14 + VOLUME_STATE]
    dec rax
    shl rax, 6
    lea r9, [r8 + rax]
.Lcommit_used_sectors:
    cmp r8, r9
    je .Lcommit_prefer_old_extent
    cmp r8, rdi
    je .Lcommit_next_extent
    mov eax, [r8 + VOLUME_LENGTH_FIELD]
    test eax, eax
    jz .Lcommit_next_extent
    mov edx, [r8 + VOLUME_LBA_FIELD]
    call .Lcommit_extent_end
.Lcommit_mark_used:
    bts qword ptr [rsp + COMMIT_USED_SECTORS], rdx
    inc edx
    cmp edx, ecx
    jb .Lcommit_mark_used
.Lcommit_next_extent:
    add r8, VOLUME_ENTRY_BYTES
    jmp .Lcommit_used_sectors
.Lcommit_prefer_old_extent:
    lea eax, [rbp + COMMIT_SECTOR - 1]
    shr eax, 9
    mov r11d, [r14 + VOLUME_SLOT_PAYLOAD]
    sub r11d, eax
    mov edx, [rsp + COMMIT_FILE_SECTOR]
    test edx, edx
    jz .Lcommit_first_extent
    cmp edx, r11d
    ja .Lcommit_first_extent
    call .Lcommit_extent_available
    jnc .Lcommit_extent_ready
.Lcommit_first_extent:
    mov edx, COMMIT_FIRST_DATA_SECTOR
.Lcommit_find_extent:
    cmp edx, r11d
    ja .Lcommit_no_space
    call .Lcommit_extent_available
    jnc .Lcommit_extent_ready
    inc edx
    jmp .Lcommit_find_extent
.Lcommit_extent_ready:
    mov [rdi + VOLUME_LBA_FIELD], rdx
    mov [rsp + COMMIT_FILE_SECTOR], rdx
    lea ecx, [rdx + rax]
    mov [rsp + COMMIT_WRITE_END], ecx
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_CREATE
    jne .Lcommit_file_metadata
    mov rsi, [rsp + COMMIT_NAME]
    mov ecx, VOLUME_NAME_BYTES / 8
    rep movsq
    lea rdi, [r13 + COMMIT_DIRECTORY + rbx]
    jmp .Lcommit_file_metadata
.Lcommit_legacy_replace:
    mov edx, [rdi + VOLUME_LBA_FIELD]
    mov eax, ebp
    call .Lcommit_extent_end
    mov [rsp + COMMIT_FILE_SECTOR], rdx
    mov [rsp + COMMIT_WRITE_END], ecx
.Lcommit_file_metadata:
    mov [rdi + VOLUME_LENGTH_FIELD], ebp
    mov rdi, r15
    mov rsi, rbp
    call volume_crc32
    mov [r13 + COMMIT_DIRECTORY + rbx + VOLUME_CRC_FIELD], eax
    jmp .Lcommit_directory_checksum
.Lcommit_typed_node_entry:
    mov ecx, VOLUME_NAME_BYTES / 8
    rep movsq
    lea rdi, [r13 + COMMIT_DIRECTORY + rbx]
    # An unused directory row has zero extent fields.
    mov eax, [r14 + VOLUME_NEXT_OBJECT_ID]
    mov [rdi + VOLUME_TYPED_ID], ax
    mov eax, [rsp + COMMIT_TYPED_PARENT]
    mov [rdi + VOLUME_TYPED_PARENT], ax
    mov eax, [rsp + COMMIT_TYPED_KIND]
    mov [rdi + VOLUME_TYPED_KIND], al
    test rbp, rbp
    jnz .Lcommit_allocate_extent
    jmp .Lcommit_directory_checksum
.Lcommit_rename_entry:
    mov ecx, VOLUME_NAME_BYTES / 8
    rep movsq
    jmp .Lcommit_directory_checksum
.Lcommit_remove_entry:
    mov edx, [rdi + VOLUME_LBA_FIELD]
    mov eax, [rdi + VOLUME_LENGTH_FIELD]
    call .Lcommit_extent_end
    mov [rsp + COMMIT_RELEASE_START], edx
    mov [rsp + COMMIT_RELEASE_END], ecx
    # Shift the remaining entries forward and zero the final vacant entry.
    lea rsi, [rdi + VOLUME_ENTRY_BYTES]
    mov rcx, [r14 + VOLUME_STATE]
    sub rcx, 2
    shl rcx, 6
    sub rcx, rbx
    rep movsb
    xor eax, eax
    mov ecx, VOLUME_ENTRY_BYTES / 8
    rep stosq
.Lcommit_directory_checksum:
    lea rdi, [r13 + COMMIT_DIRECTORY]
    mov esi, COMMIT_SECTOR
    call volume_crc32
    mov [rsp + COMMIT_DIRECTORY_CRC], eax
    mov rax, [r14 + VOLUME_SLOT_PAYLOAD]
    call volume_footer_magic
    mov [r13 + COMMIT_FOOTER], rax
    mov rax, [r14 + VOLUME_GENERATION]
    inc rax
    mov [r13 + COMMIT_FOOTER + 8], rax

    xor ebx, ebx
.Lcommit_sector:
    cmp ebx, 1
    je .Lcommit_directory
    test ebx, ebx
    jz .Lcommit_read_old
    cmp ebx, [rsp + COMMIT_FILE_SECTOR]
    jb .Lcommit_check_release
    cmp ebx, [rsp + COMMIT_WRITE_END]
    jb .Lcommit_file
.Lcommit_check_release:
    cmp ebx, [rsp + COMMIT_RELEASE_START]
    jb .Lcommit_read_old
    cmp ebx, [rsp + COMMIT_RELEASE_END]
    jb .Lcommit_file
.Lcommit_read_old:
    mov rdi, [rsp + COMMIT_OLD_BASE]
    add rdi, rbx
    mov rsi, r13
    call volume_read_sector
    jc .Lcommit_write_failed
    test ebx, ebx
    jnz .Lcommit_buffer
    mov eax, [rsp + COMMIT_DIRECTORY_CRC]
    mov [r13 + 16], eax
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_TYPED_NODE
    jne .Lcommit_check_create_count
    mov eax, [r14 + VOLUME_NEXT_OBJECT_ID]
    inc eax
    mov [r13 + VOLUME_TYPED_NEXT_ID], eax
    jmp .Lcommit_increment_count
.Lcommit_check_create_count:
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_CREATE
    jne .Lcommit_check_remove_count
.Lcommit_increment_count:
    inc dword ptr [r13 + 12]
    jmp .Lcommit_buffer
.Lcommit_check_remove_count:
    cmp dword ptr [rsp + COMMIT_OPERATION], COMMIT_REMOVE
    jne .Lcommit_buffer
    dec dword ptr [r13 + 12]
    jmp .Lcommit_buffer
.Lcommit_file:
    # Released sectors are only cleared in the inactive slot. A sector
    # retained or newly allocated also carries a slice of the file bytes.
    mov rdi, r13
    mov ecx, COMMIT_SECTOR / 8
    xor eax, eax
    rep stosq
    cmp ebx, [rsp + COMMIT_FILE_SECTOR]
    jb .Lcommit_buffer
    cmp ebx, [rsp + COMMIT_WRITE_END]
    jae .Lcommit_buffer
    mov eax, ebx
    sub eax, [rsp + COMMIT_FILE_SECTOR]
    shl eax, 9
    lea rsi, [r15 + rax]
    mov rcx, rbp
    sub rcx, rax
    mov edx, COMMIT_SECTOR
    cmp rcx, rdx
    cmova rcx, rdx
    mov rdi, r13
    rep movsb
.Lcommit_buffer:
    mov rdi, r13
    jmp .Lcommit_write_sector
.Lcommit_directory:
    lea rdi, [r13 + COMMIT_DIRECTORY]
.Lcommit_write_sector:
    mov [rsp + COMMIT_CURRENT_BUFFER], rdi
    mov esi, COMMIT_SECTOR
    call volume_crc32
    mov [r13 + COMMIT_FOOTER + 16 + rbx*4], eax
    mov rdi, [rsp + COMMIT_NEW_BASE]
    add rdi, rbx
    mov rsi, [rsp + COMMIT_CURRENT_BUFFER]
    call volume_write_sector
    jc .Lcommit_write_failed
    inc ebx
    cmp rbx, [r14 + VOLUME_SLOT_PAYLOAD]
    jb .Lcommit_sector

    call virtio_block_flush
    jc .Lcommit_write_failed
    lea rdi, [r13 + COMMIT_FOOTER]
    lea rsi, [rbx * 4 + VOLUME_FOOTER_SECTOR_CRCS]
    call volume_crc32
    mov [r13 + COMMIT_FOOTER + VOLUME_FOOTER_SECTOR_CRCS + rbx * 4], eax
    mov rdi, [rsp + COMMIT_NEW_BASE]
    add rdi, rbx
    lea rsi, [r13 + COMMIT_FOOTER]
    call volume_write_sector
    jc .Lcommit_write_failed
    call virtio_block_flush
    jc .Lcommit_write_failed
    mov rdi, r13
    call frame_free
    jc .Lcommit_no_page
    jmp .Lcommit_return
.Lcommit_no_space:
    mov rdi, r13
    call frame_free
    mov eax, -28
    stc
    jmp .Lcommit_return
.Lcommit_write_failed:
    mov rdi, r13
    call frame_free
.Lcommit_no_page:
    mov eax, -5
    stc
.Lcommit_return:
    lea rsp, [rsp + COMMIT_LOCALS]
    pop r15
    pop r14
    pop r13
    pop rbx
    pop rbp
    ret
.Lcommit_invalid:
    mov eax, -5
    stc
    ret

# EAX is the byte length and EDX is the first sector. Return the
# exclusive end of the rounded extent in ECX.
.Lcommit_extent_end:
    lea ecx, [rax + COMMIT_SECTOR - 1]
    shr ecx, 9
    add ecx, edx
    ret

# EAX is a nonempty sector count, EDX a bounded candidate start.
# Test both qwords of the occupancy map while preserving the candidate.
.Lcommit_extent_available:
    mov ecx, edx
    lea r10d, [rdx + rax]
.Lcommit_test_sector:
    bt qword ptr [rsp + 8 + COMMIT_USED_SECTORS], rcx
    jc .Lcommit_extent_result
    inc ecx
    cmp ecx, r10d
    jb .Lcommit_test_sector
.Lcommit_extent_result:
    ret

# RDI is a 32-byte padded name. Carry is clear only for a canonical,
# available name in the current directory.
volume_commit_name_available:
    push rdi
    call volume_validate_name
    pop rdi
    jc .Lcommit_name_unavailable
    sub rsp, 8
    call volume_find
    lea rsp, [rsp + 8]
    cmc
.Lcommit_name_unavailable:
    ret
