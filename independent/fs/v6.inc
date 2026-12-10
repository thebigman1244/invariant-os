# Detached V6 is read-only. Match tools/volume_v6.py.
.equ V6_MARKER, 0x3630304c53564e49
.equ V6_MAGIC, 0x3630305346564e49
.equ V6_FOOTER_MAGIC, 0x36304d4f43564e49
.equ V6_DIRECTORY_SECTORS, 8
.equ V6_DATA_SECTORS, 2048
.equ V6_DATA_FIRST, 1 + V6_DIRECTORY_SECTORS
.equ V6_CHECKSUM_FIRST, V6_DATA_FIRST + V6_DATA_SECTORS
.equ V6_CHECKSUM_SECTORS, (V6_CHECKSUM_FIRST * 4 + 511) / 512
.equ V6_FOOTER, V6_CHECKSUM_FIRST + V6_CHECKSUM_SECTORS
.equ V6_SLOT_SECTORS, V6_FOOTER + 1
.equ V6_DISK_SECTORS, 1 + 2 * V6_SLOT_SECTORS
.equ V6_MAX_FILE, 65536
.equ V6_MAX_RECORDS, PAGE_SIZE / VOLUME_ENTRY_BYTES
.equ V6_MAP_BYTES, V6_DATA_SECTORS / 8
.equ V6_DIRECTORY_FRAME, VOLUME_IS_V6 + 8
.equ V6_CRC_FRAMES, V6_DIRECTORY_FRAME + 8
.equ V6_COUNT, V6_CRC_FRAMES + 24
.equ V6_NEXT_ID, V6_COUNT + 4

volume_v6_mount:
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 24
    mov byte ptr [rbx + VOLUME_IS_V6], 1
    cmp rbp, V6_DISK_SECTORS
    jne .Lv6_mount_bad
    lea rdi, [rbx + VOLUME_BUFFER + 8]
    mov ecx, 504
    xor eax, eax
    repe scasb
    jne .Lv6_mount_bad
    xor r13d, r13d
.Lv6_alloc:
    call vm_zero_frame
    jc .Lv6_mount_bad
    mov [rbx + V6_DIRECTORY_FRAME + r13 * 8], rax
    inc r13d
    cmp r13d, 4
    jb .Lv6_alloc

    xor edi, edi
    xor edx, edx
    call v6_probe_slot
    mov r13, rax
    mov [rsp], edx
    mov edi, 1
    xor edx, edx
    call v6_probe_slot
    cmp r13, rax
    je .Lv6_mount_bad
    mov edi, 1
    mov r14, rax
    mov ecx, edx
    mov ebp, 1 + V6_SLOT_SECTORS
    jb .Lv6_reload
    xor edi, edi
    mov r14, r13
    mov ecx, [rsp]
    mov ebp, 1
.Lv6_reload:
    mov rdx, r14
    call v6_probe_slot
    cmp rax, r14
    jne .Lv6_mount_bad
    mov [rbx + VOLUME_GENERATION], r14
    mov [rbx + VOLUME_BASE], rbp
    mov dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    mov rax, [rbx + V6_DIRECTORY_FRAME]
    mov [rbx + VOLUME_DIR_PTR], rax
    mov eax, [rbx + V6_NEXT_ID]
    mov [rbx + VOLUME_NEXT_OBJECT_ID], eax
    mov eax, [rbx + V6_COUNT]
    inc eax
    mov [rbx + VOLUME_STATE], rax
    clc
    jmp .Lv6_mount_done
.Lv6_mount_bad:
    call v6_drop
    stc
.Lv6_mount_done:
    lea rsp, [rsp + 24]
    pop r15
    pop r14
    pop r13
    pop rbp
    ret

v6_drop:
    push r13
    call v6_tx_reset
    xor r13d, r13d
.Lv6_free:
    mov rdi, [rbx + V6_DIRECTORY_FRAME + r13 * 8]
    test rdi, rdi
    jz .Lv6_free_next
    call frame_free
    mov qword ptr [rbx + V6_DIRECTORY_FRAME + r13 * 8], 0
.Lv6_free_next:
    inc r13d
    cmp r13d, 4
    jb .Lv6_free
    call volume_unpublish
    pop r13
    ret

# RDI is the slot index. During reload RDX/ECX identify a prior probe.
# Return zero for an invalid slot, or RAX generation and EDX table CRC.
v6_probe_slot:
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 40
    mov [rsp], edi
    mov [rsp + 8], rdx
    mov [rsp + 16], ecx
    imul r13d, edi, V6_SLOT_SECTORS
    inc r13d
    lea edi, [r13 + V6_FOOTER]
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lv6_probe_bad
    lea r15, [rbx + VOLUME_BUFFER]
    movabs rax, V6_FOOTER_MAGIC
    cmp [r15], rax
    jne .Lv6_probe_bad
    mov eax, [rsp]
    cmp [r15 + 8], eax
    jne .Lv6_probe_bad
    mov r14, [r15 + 12]
    test r14, r14
    jle .Lv6_probe_bad
    mov eax, [r15 + 20]
    mov [rsp + 20], eax
    cmp qword ptr [rsp + 8], 0
    je .Lv6_probe_footer
    cmp r14, [rsp + 8]
    jne .Lv6_probe_bad
    cmp eax, [rsp + 16]
    jne .Lv6_probe_bad
.Lv6_probe_footer:
    mov rdi, r15
    mov esi, 24
    call volume_crc32
    cmp eax, [r15 + 24]
    jne .Lv6_probe_bad
    lea rdi, [r15 + 28]
    mov ecx, 512 - 28
    xor eax, eax
    repe scasb
    jne .Lv6_probe_bad

    xor r15d, r15d
    mov ebp, -1
.Lv6_table_sector:
    mov eax, r15d
    shr eax, 3
    mov rsi, [rbx + V6_CRC_FRAMES + rax * 8]
    mov eax, r15d
    and eax, 7
    shl eax, 9
    add rsi, rax
    mov [rsp + 24], rsi
    lea edi, [r13 + r15 + V6_CHECKSUM_FIRST]
    call volume_read_sector
    jc .Lv6_probe_bad
    mov rdi, [rsp + 24]
    mov esi, 512
    mov eax, ebp
    call volume_crc32_update
    mov ebp, eax
    inc r15d
    cmp r15d, V6_CHECKSUM_SECTORS
    jb .Lv6_table_sector
    not ebp
    cmp ebp, [rsp + 20]
    jne .Lv6_probe_bad
    mov rdi, [rbx + V6_CRC_FRAMES + 16]
    add rdi, (V6_CHECKSUM_FIRST * 4) % PAGE_SIZE
    mov ecx, V6_CHECKSUM_SECTORS * 512 - V6_CHECKSUM_FIRST * 4
    xor eax, eax
    repe scasb
    jne .Lv6_probe_bad

    xor edi, edi
    lea rsi, [rbx + VOLUME_BUFFER]
    mov rdx, r13
    call v6_checked_sector
    jc .Lv6_probe_bad
    lea r15, [rbx + VOLUME_BUFFER]
    movabs rax, V6_MAGIC
    cmp [r15], rax
    jne .Lv6_probe_bad
    cmp dword ptr [r15 + 8], 6
    jne .Lv6_probe_bad
    cmp [r15 + 12], r14
    jne .Lv6_probe_bad
    cmp dword ptr [r15 + 20], V6_DIRECTORY_SECTORS
    jne .Lv6_probe_bad
    cmp dword ptr [r15 + 24], V6_DATA_SECTORS
    jne .Lv6_probe_bad
    cmp dword ptr [r15 + 28], V6_CHECKSUM_SECTORS
    jne .Lv6_probe_bad
    cmp dword ptr [r15 + 32], V6_MAX_FILE
    jne .Lv6_probe_bad
    mov eax, [r15 + 36]
    cmp eax, V6_MAX_RECORDS
    ja .Lv6_probe_bad
    mov [rbx + V6_COUNT], eax
    mov eax, [r15 + 40]
    cmp eax, 2
    jb .Lv6_probe_bad
    cmp eax, VOLUME_MAX_NEXT_ID
    ja .Lv6_probe_bad
    mov [rbx + V6_NEXT_ID], eax
    mov eax, [r15 + 44]
    mov [rsp + 32], eax
    lea rdi, [r15 + 48]
    mov ecx, 512 - 48
    xor eax, eax
    repe scasb
    jne .Lv6_probe_bad

    mov r15d, 1
.Lv6_read_directory:
    mov edi, r15d
    mov rsi, [rbx + V6_DIRECTORY_FRAME]
    lea eax, [r15 - 1]
    shl eax, 9
    add rsi, rax
    mov rdx, r13
    call v6_checked_sector
    jc .Lv6_probe_bad
    inc r15d
    cmp r15d, V6_DATA_FIRST
    jb .Lv6_read_directory
    mov rdi, [rbx + V6_DIRECTORY_FRAME]
    mov esi, PAGE_SIZE
    call volume_crc32
    cmp eax, [rsp + 32]
    jne .Lv6_probe_bad
    call v6_validate_directory
    jc .Lv6_probe_bad
    cmp qword ptr [rsp + 8], 0
    jne .Lv6_probe_valid
    mov rdi, r13
    call v6_validate_data
    jc .Lv6_probe_bad
.Lv6_probe_valid:
    mov rax, r14
    mov edx, [rsp + 20]
    jmp .Lv6_probe_done
.Lv6_probe_bad:
    xor eax, eax
    xor edx, edx
.Lv6_probe_done:
    lea rsp, [rsp + 40]
    pop r15
    pop r14
    pop r13
    pop rbp
    ret

# RDI slot-relative data sector, RSI trusted 512-byte output, RDX slot base.
v6_checked_sector:
    cmp rdi, V6_CHECKSUM_FIRST
    jae .Lv6_sector_bad_direct
    push rbp
    push r14
    push r15
    mov r14, rsi
    mov rax, rdi
    shr rax, 10
    mov r15, [rbx + V6_CRC_FRAMES + rax * 8]
    mov eax, edi
    and eax, 1023
    mov ebp, [r15 + rax * 4]
    add rdi, rdx
    call volume_read_sector
    jc .Lv6_sector_done
    mov rdi, r14
    mov esi, 512
    call volume_crc32
    cmp eax, ebp
    je .Lv6_sector_done
    stc
.Lv6_sector_done:
    pop r15
    pop r14
    pop rbp
    ret
.Lv6_sector_bad_direct:
    stc
    ret

v6_validate_directory:
    push rbp
    push r13
    push r14
    sub rsp, V6_MAP_BYTES
    mov r14, [rbx + V6_DIRECTORY_FRAME]
    mov r13, r14
    mov ebp, [rbx + V6_COUNT]
    shl ebp, 6
    add rbp, r14
    mov rdi, rsp
    mov ecx, V6_MAP_BYTES / 8
    xor eax, eax
    rep stosq
.Lv6_record:
    cmp r13, rbp
    jae .Lv6_directory_pad
    mov rdi, r13
    call volume_validate_name
    jc .Lv6_directory_bad
    lea rdi, [r13 + VOLUME_TYPED_RESERVED]
    mov ecx, VOLUME_ENTRY_BYTES - VOLUME_TYPED_RESERVED
    xor eax, eax
    repe scasb
    jne .Lv6_directory_bad
    movzx r10d, word ptr [r13 + VOLUME_TYPED_ID]
    cmp r10d, VOLUME_ROOT_ID
    jbe .Lv6_directory_bad
    cmp r10d, [rbx + V6_NEXT_ID]
    jae .Lv6_directory_bad
    mov al, [r13 + VOLUME_TYPED_KIND]
    cmp al, VOLUME_KIND_DIRECTORY
    je .Lv6_no_extent
    cmp al, VOLUME_KIND_FILE
    jne .Lv6_directory_bad
    mov edx, [r13 + VOLUME_LENGTH_FIELD]
    test edx, edx
    jz .Lv6_no_extent
    cmp edx, V6_MAX_FILE
    ja .Lv6_directory_bad
    mov rax, [r13 + VOLUME_LBA_FIELD]
    sub rax, V6_DATA_FIRST
    cmp rax, V6_DATA_SECTORS
    jae .Lv6_directory_bad
    lea ecx, [rdx + 511]
    shr ecx, 9
    lea rdx, [rax + rcx]
    cmp rdx, V6_DATA_SECTORS
    ja .Lv6_directory_bad
.Lv6_mark_extent:
    bts qword ptr [rsp], rax
    jc .Lv6_directory_bad
    inc rax
    cmp rax, rdx
    jb .Lv6_mark_extent
    jmp .Lv6_unique
.Lv6_no_extent:
    mov rax, [r13 + VOLUME_LBA_FIELD]
    or rax, [r13 + VOLUME_LENGTH_FIELD]
    jnz .Lv6_directory_bad
.Lv6_unique:
    mov r9, r14
    mov dx, [r13 + VOLUME_TYPED_PARENT]
.Lv6_prior_record:
    cmp r9, r13
    je .Lv6_record_advance
    cmp [r9 + VOLUME_TYPED_ID], r10w
    je .Lv6_directory_bad
    cmp [r9 + VOLUME_TYPED_PARENT], dx
    jne .Lv6_prior_next
    mov rdi, r13
    mov rsi, r9
    mov ecx, VOLUME_NAME_BYTES / 8
    repe cmpsq
    je .Lv6_directory_bad
.Lv6_prior_next:
    add r9, VOLUME_ENTRY_BYTES
    jmp .Lv6_prior_record
.Lv6_record_advance:
    add r13, VOLUME_ENTRY_BYTES
    jmp .Lv6_record
.Lv6_directory_pad:
    lea rcx, [r14 + PAGE_SIZE]
    sub rcx, rbp
    jz .Lv6_ancestry
    mov rdi, rbp
    xor eax, eax
    repe scasb
    jne .Lv6_directory_bad
.Lv6_ancestry:
    mov r13, r14
.Lv6_chain:
    cmp r13, rbp
    je .Lv6_directory_ok
    mov ax, [r13 + VOLUME_TYPED_PARENT]
    mov r8d, 8
.Lv6_parent:
    cmp ax, VOLUME_ROOT_ID
    je .Lv6_next_chain
    dec r8d
    jz .Lv6_directory_bad
    mov r9, r14
.Lv6_parent_record:
    cmp r9, rbp
    jae .Lv6_directory_bad
    cmp [r9 + VOLUME_TYPED_ID], ax
    je .Lv6_parent_found
    add r9, VOLUME_ENTRY_BYTES
    jmp .Lv6_parent_record
.Lv6_parent_found:
    cmp byte ptr [r9 + VOLUME_TYPED_KIND], VOLUME_KIND_DIRECTORY
    jne .Lv6_directory_bad
    mov ax, [r9 + VOLUME_TYPED_PARENT]
    jmp .Lv6_parent
.Lv6_next_chain:
    add r13, VOLUME_ENTRY_BYTES
    jmp .Lv6_chain
.Lv6_directory_bad:
    stc
    jmp .Lv6_directory_done
.Lv6_directory_ok:
    clc
.Lv6_directory_done:
    lea rsp, [rsp + V6_MAP_BYTES]
    pop r14
    pop r13
    pop rbp
    ret

# Once extents are disjoint, scan each gap or file exactly once.
v6_validate_data:
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 24
    mov rbp, rdi
    mov r13d, V6_DATA_FIRST
.Lv6_data_next:
    cmp r13d, V6_CHECKSUM_FIRST
    je .Lv6_data_ok
    mov r14, [rbx + V6_DIRECTORY_FRAME]
    mov r15d, [rbx + V6_COUNT]
.Lv6_data_lookup:
    test r15d, r15d
    jz .Lv6_data_gap
    cmp r13, [r14 + VOLUME_LBA_FIELD]
    je .Lv6_data_extent
    add r14, VOLUME_ENTRY_BYTES
    dec r15d
    jmp .Lv6_data_lookup
.Lv6_data_gap:
    mov rdi, r13
    lea rsi, [rbx + VOLUME_BUFFER]
    mov rdx, rbp
    call v6_checked_sector
    jc .Lv6_data_bad
    lea rdi, [rbx + VOLUME_BUFFER]
    mov ecx, 512 / 8
    xor eax, eax
    repe scasq
    jne .Lv6_data_bad
    inc r13d
    jmp .Lv6_data_next
.Lv6_data_extent:
    mov r15d, [r14 + VOLUME_LENGTH_FIELD]
    mov dword ptr [rsp], -1
.Lv6_data_file_sector:
    mov rdi, r13
    lea rsi, [rbx + VOLUME_BUFFER]
    mov rdx, rbp
    call v6_checked_sector
    jc .Lv6_data_bad
    lea rdi, [rbx + VOLUME_BUFFER]
    mov esi, 512
    cmp esi, r15d
    cmova esi, r15d
    mov [rsp + 8], esi
    mov eax, [rsp]
    call volume_crc32_update
    mov [rsp], eax
    inc r13d
    sub r15d, [rsp + 8]
    jnz .Lv6_data_file_sector
    not eax
    cmp eax, [r14 + VOLUME_CRC_FIELD]
    jne .Lv6_data_bad
    mov ecx, 512
    sub ecx, [rsp + 8]
    jz .Lv6_data_next
    # The checksum loop ends with RDI at the first padding byte.
    xor eax, eax
    repe scasb
    jne .Lv6_data_bad
    jmp .Lv6_data_next
.Lv6_data_bad:
    stc
    jmp .Lv6_data_done
.Lv6_data_ok:
    clc
.Lv6_data_done:
    lea rsp, [rsp + 24]
    pop r15
    pop r14
    pop r13
    pop rbp
    ret

# RDI is a mounted directory index. Return a regular-file record or zero.
v6_file_record:
    mov rax, [rbx + VOLUME_STATE]
    test rax, rax
    jz .Lv6_no_record
    dec rax
    cmp rdi, rax
    jae .Lv6_no_record
    mov rax, [rbx + VOLUME_DIR_PTR]
    shl rdi, 6
    add rax, rdi
    cmp byte ptr [rax + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lv6_no_record
    ret
.Lv6_no_record:
    xor eax, eax
    ret

# Same whole-file contract as volume_read_index, for its bounded consumers.
volume_v6_read_whole:
    push rbx
    push rdi
    push rdx
    push rsi
    sub rsp, 8
    mov rbx, [r12 + CTX_WORKSPACE]
    call v6_file_record
    test rax, rax
    jz .Lv6_whole_invalid
    mov r10d, [rax + VOLUME_LENGTH_FIELD]
    cmp r10, [rsp + 16]
    ja .Lv6_whole_invalid
    test r10, r10
    jz .Lv6_whole_ready
    test rsi, rsi
    jz .Lv6_whole_invalid
.Lv6_whole_ready:
    mov rdi, [rsp + 24]
    lea rsi, [rbx + VFS_IO_BUFFER]
    xor edx, edx
    call volume_v6_read_span
    test rax, rax
    js .Lv6_whole_invalid
    mov rdi, [rsp + 8]
    lea rsi, [rbx + VFS_IO_BUFFER]
    cmp rdi, rsi
    je .Lv6_whole_valid
    mov rcx, rax
    rep movsb
.Lv6_whole_valid:
    clc
    jmp .Lv6_whole_done
.Lv6_whole_invalid:
    xor eax, eax
    stc
.Lv6_whole_done:
    lea rsp, [rsp + 32]
    pop rbx
    ret

# RDI record index, RSI trusted destination, RDX offset and R10 count.
# This can fill only the existing bounded trusted snapshot buffer.
volume_v6_read_span:
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 24
    mov rbp, rsi
    mov r13, rdx
    mov r14, r10
    call v6_file_record
    test rax, rax
    jz .Lv6_span_io
    mov ecx, [rax + VOLUME_LENGTH_FIELD]
    cmp r13, rcx
    ja .Lv6_span_bounds
    sub rcx, r13
    cmp r14, rcx
    cmova r14, rcx
    cmp r14, offset VFS_IO_BYTES
    ja .Lv6_span_bounds
    mov [rsp], r14
    test r14, r14
    jz .Lv6_span_success
    mov r15, [rax + VOLUME_LBA_FIELD]
    mov rax, r13
    shr rax, 9
    add r15, rax
    and r13d, 511
.Lv6_span_sector:
    mov rdi, r15
    lea rsi, [rbx + VOLUME_BUFFER]
    mov rdx, [rbx + VOLUME_BASE]
    call v6_checked_sector
    jc .Lv6_span_unpublish
    lea rsi, [rbx + VOLUME_BUFFER + r13]
    mov rdi, rbp
    mov ecx, 512
    sub ecx, r13d
    cmp rcx, r14
    cmova rcx, r14
    sub r14, rcx
    rep movsb
    mov rbp, rdi
    xor r13d, r13d
    inc r15
    test r14, r14
    jnz .Lv6_span_sector
.Lv6_span_success:
    mov rax, [rsp]
    jmp .Lv6_span_done
.Lv6_span_unpublish:
    call v6_drop
.Lv6_span_io:
    mov rax, -5
    jmp .Lv6_span_done
.Lv6_span_bounds:
    mov rax, -22
.Lv6_span_done:
    lea rsp, [rsp + 24]
    pop r15
    pop r14
    pop r13
    pop rbp
    ret

vfs_load_v6_span:
    push rdx
    call vfs_find
    test rdx, rdx
    jz .Lv6_handle_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], offset VFS_RIGHT_READ
    jne .Lv6_handle_denied
    mov rdi, [rdx + VFS_HANDLE_INDEX]
    pop rdx
    jmp volume_v6_read_span
.Lv6_handle_denied:
    pop rdx
    mov rax, -13
    ret

vfs_read_v6_byte:
    sub rsp, 8
    mov rdx, rsi
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov r10d, 1
    call vfs_load_v6_span
    lea rsp, [rsp + 8]
    test rax, rax
    js .Lv6_byte_done
    jz .Lv6_bulk_bounds
    movzx eax, byte ptr [rbx + VFS_IO_BUFFER]
.Lv6_byte_done:
    ret

vfs_read_v6_bulk:
    cmp r10, PAGE_SIZE
    ja .Lv6_bulk_bounds
    push r14
    mov r14, rdx
    mov rdx, rsi
    lea rsi, [rbx + VFS_IO_BUFFER]
    call vfs_load_v6_span
    test rax, rax
    js .Lv6_bulk_done
    mov rdx, rax
    mov rdi, r14
    lea rsi, [rbx + VFS_IO_BUFFER]
    call copy_to_user
    jc .Lv6_bulk_fault
    mov rax, rdx
.Lv6_bulk_done:
    pop r14
    ret
.Lv6_bulk_fault:
    pop r14
    mov rax, -14
    ret
.Lv6_bulk_bounds:
    mov rax, -22
    ret
