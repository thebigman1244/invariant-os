.equ V6_COMMIT_SECTORS_PER_CALL, 8

# RDI transaction token. Return 1 for bounded progress, 0 for publication,
# or a negative errno. The last call publishes the footer and mount.
v6_tx_commit:
    call v6_tx_enter
    jc .Lv6_tx_denied
    mov rax, [rbx + V6_TX_WRITTEN]
    cmp rax, [rbx + V6_TX_LENGTH]
    jne .Lv6_tx_invalid
    push rbp
    push r14
    push r15
    cmp dword ptr [rbx + V6_TX_PHASE], 0
    jne .Lv6_commit_resume
    mov dword ptr [rbx + V6_TX_PHASE], 1
    mov rdi, [rbx + V6_TX_DIR]
    mov eax, [rbx + V6_TX_DEST_INDEX]
    shl eax, 6
    mov ecx, [rbx + V6_TX_FILE_CRC]
    not ecx
    mov [rdi + rax + VOLUME_CRC_FIELD], ecx
    mov esi, PAGE_SIZE
    call volume_crc32
    mov [rbx + V6_TX_DIRECTORY_CRC], eax
.Lv6_commit_resume:
    mov r14d, V6_COMMIT_SECTORS_PER_CALL
.Lv6_commit_next:
    mov ebp, [rbx + V6_TX_CURSOR]
    cmp ebp, V6_FOOTER
    je .Lv6_commit_ready
    call v6_commit_sector
    jc .Lv6_commit_io
    inc dword ptr [rbx + V6_TX_CURSOR]
    dec r14d
    jnz .Lv6_commit_next
.Lv6_commit_pending:
    mov eax, 1
    jmp .Lv6_commit_done
.Lv6_commit_ready:
    # Let the owner yield or abort once the body is ready. Publication
    # itself fits in the next call with no partial userspace observation.
    cmp r14d, V6_COMMIT_SECTORS_PER_CALL
    jne .Lv6_commit_pending
    call v6_publish_footer
    jmp .Lv6_commit_done
.Lv6_commit_io:
    call v6_tx_reset
    mov rax, -5
.Lv6_commit_done:
    pop r15
    pop r14
    pop rbp
    ret

# EBP is the private inactive slot's next sector.
v6_commit_sector:
    test ebp, ebp
    jz .Lv6_commit_header
    cmp ebp, V6_DATA_FIRST
    jb .Lv6_commit_directory
    cmp ebp, V6_CHECKSUM_FIRST
    jae .Lv6_commit_table
    mov eax, [rbx + V6_TX_LENGTH]
    add eax, 511
    shr eax, 9
    add eax, V6_DATA_FIRST
    cmp ebp, eax
    jb .Lv6_commit_verify_staged

    mov r8, [rbx + V6_TX_DIR]
    mov r9, [rbx + VOLUME_DIR_PTR]
    mov r10d, [rbx + V6_COUNT]
.Lv6_commit_extent:
    test r10d, r10d
    jz .Lv6_commit_gap
    mov ecx, [r8 + VOLUME_LENGTH_FIELD]
    test ecx, ecx
    jz .Lv6_commit_next_extent
    mov eax, ebp
    sub eax, [r8 + VOLUME_LBA_FIELD]
    add ecx, 511
    shr ecx, 9
    cmp eax, ecx
    jb .Lv6_commit_copy
.Lv6_commit_next_extent:
    add r8, VOLUME_ENTRY_BYTES
    add r9, VOLUME_ENTRY_BYTES
    dec r10d
    jmp .Lv6_commit_extent
.Lv6_commit_copy:
    mov edi, eax
    add rdi, [r9 + VOLUME_LBA_FIELD]
    mov rdx, [rbx + VOLUME_BASE]
    lea rsi, [rbx + VFS_IO_BUFFER]
    sub rsp, 8
    call v6_checked_sector
    jc .Lv6_commit_active_corrupt
    lea rsp, [rsp + 8]
    jmp .Lv6_commit_stage_buffer
.Lv6_commit_active_corrupt:
    call v6_drop
    lea rsp, [rsp + 8]
    stc
    ret
.Lv6_commit_gap:
    lea rdi, [rbx + VFS_IO_BUFFER]
    mov ecx, 512 / 8
    xor eax, eax
    rep stosq
.Lv6_commit_stage_buffer:
    mov edi, ebp
    lea rsi, [rbx + VFS_IO_BUFFER]
    jmp v6_tx_stage_sector

.Lv6_commit_header:
    lea rdi, [rbx + VFS_IO_BUFFER]
    mov ecx, 512 / 8
    xor eax, eax
    rep stosq
    lea rsi, [rbx + VFS_IO_BUFFER]
    movabs rax, V6_MAGIC
    mov [rsi], rax
    mov dword ptr [rsi + 8], 6
    mov rax, [rbx + V6_TX_GENERATION]
    inc rax
    mov [rsi + 12], rax
    mov dword ptr [rsi + 20], V6_DIRECTORY_SECTORS
    mov dword ptr [rsi + 24], V6_DATA_SECTORS
    mov dword ptr [rsi + 28], V6_CHECKSUM_SECTORS
    mov dword ptr [rsi + 32], V6_MAX_FILE
    mov eax, [rbx + V6_COUNT]
    mov [rsi + 36], eax
    mov eax, [rbx + V6_NEXT_ID]
    mov [rsi + 40], eax
    mov eax, [rbx + V6_TX_DIRECTORY_CRC]
    mov [rsi + 44], eax
    xor edi, edi
    jmp v6_tx_stage_sector
.Lv6_commit_directory:
    mov edi, ebp
    mov rsi, [rbx + V6_TX_DIR]
    lea eax, [rbp - 1]
    shl eax, 9
    add rsi, rax
    jmp v6_tx_stage_sector
.Lv6_commit_table:
    mov eax, ebp
    sub eax, V6_CHECKSUM_FIRST
    mov edx, eax
    shr edx, 3
    mov rsi, [rbx + V6_TX_CRC_FRAMES + rdx * 8]
    and eax, 7
    shl eax, 9
    add rsi, rax
    mov edi, ebp
    jmp v6_tx_write_verify
.Lv6_commit_verify_staged:
    sub rsp, 8
    mov edi, ebp
    add rdi, [rbx + V6_TX_BASE]
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lv6_commit_staged_done
    lea rdi, [rbx + VOLUME_BUFFER]
    mov esi, 512
    call volume_crc32
    # The replaced file occupies the first 128 data sectors at most.
    mov rdx, [rbx + V6_TX_CRC_FRAMES]
    cmp eax, [rdx + rbp * 4]
    je .Lv6_commit_staged_done
    stc
.Lv6_commit_staged_done:
    lea rsp, [rsp + 8]
    ret

v6_publish_footer:
    push rbp
    push r14
    push r15
    call virtio_block_flush
    jc .Lv6_publish_before_footer

    mov eax, -1
    mov rdi, [rbx + V6_TX_CRC_FRAMES]
    mov esi, PAGE_SIZE
    call volume_crc32_update
    mov rdi, [rbx + V6_TX_CRC_FRAMES + 8]
    mov esi, PAGE_SIZE
    call volume_crc32_update
    mov rdi, [rbx + V6_TX_CRC_FRAMES + 16]
    mov esi, V6_CHECKSUM_SECTORS * 512 - 2 * PAGE_SIZE
    call volume_crc32_update
    not eax
    mov ebp, eax
    lea rdi, [rbx + VFS_IO_BUFFER]
    mov ecx, 512 / 8
    xor eax, eax
    rep stosq
    lea rdi, [rbx + VFS_IO_BUFFER]
    movabs rax, V6_FOOTER_MAGIC
    mov [rdi], rax
    xor eax, eax
    cmp qword ptr [rbx + V6_TX_BASE], 1
    setne al
    mov [rdi + 8], eax
    mov rax, [rbx + V6_TX_GENERATION]
    inc rax
    mov [rdi + 12], rax
    mov [rdi + 20], ebp
    mov esi, 24
    call volume_crc32
    mov [rbx + VFS_IO_BUFFER + 24], eax
    mov edi, V6_FOOTER
    lea rsi, [rbx + VFS_IO_BUFFER]
    call v6_tx_write_verify
    jc .Lv6_publish_unknown
    call virtio_block_flush
    jc .Lv6_publish_unknown
    mov edi, V6_FOOTER
    add rdi, [rbx + V6_TX_BASE]
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lv6_publish_unknown
    lea rsi, [rbx + VFS_IO_BUFFER]
    lea rdi, [rbx + VOLUME_BUFFER]
    mov ecx, 512 / 8
    repe cmpsq
    jne .Lv6_publish_unknown

    # The new slot is durable. Swap the loaded metadata and revoke all
    # old directory-index handles before returning to userspace.
    mov rax, [rbx + V6_TX_BASE]
    mov [rbx + VOLUME_BASE], rax
    mov rax, [rbx + V6_TX_GENERATION]
    inc rax
    mov [rbx + VOLUME_GENERATION], rax
    mov rax, [rbx + V6_TX_DIR]
    mov [rbx + VOLUME_DIR_PTR], rax
    xor edx, edx
.Lv6_publish_swap:
    mov rax, [rbx + V6_TX_DIR + rdx * 8]
    mov rcx, [rbx + V6_DIRECTORY_FRAME + rdx * 8]
    mov [rbx + V6_DIRECTORY_FRAME + rdx * 8], rax
    mov [rbx + V6_TX_DIR + rdx * 8], rcx
    inc edx
    cmp edx, 4
    jb .Lv6_publish_swap
    call vfs_revoke_handles
    xor eax, eax
    jmp .Lv6_publish_done
.Lv6_publish_before_footer:
    call v6_tx_reset
    mov rax, -5
    jmp .Lv6_publish_done
.Lv6_publish_unknown:
    # The old or complete new slot may have reached stable storage.
    # Stop serving this mount and require cold recovery to choose it.
    call v6_drop
    mov rax, -117
.Lv6_publish_done:
    pop r15
    pop r14
    pop rbp
    ret
