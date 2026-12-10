# Writable V6 uses a separate inactive-slot transaction. The legacy
# writer and general volume_write_sector continue to deny V6.
.equ V6_TX_SEQUENCE, 104768
.equ V6_TX_OWNER, V6_TX_SEQUENCE + 8
.equ V6_TX_GENERATION, V6_TX_OWNER + 8
.equ V6_TX_DEST_HANDLE, V6_TX_GENERATION + 8
.equ V6_TX_SOURCE_HANDLE, V6_TX_DEST_HANDLE + 8
.equ V6_TX_BASE, V6_TX_SOURCE_HANDLE + 8
.equ V6_TX_DEST_INDEX, V6_TX_BASE + 8
.equ V6_TX_LENGTH, V6_TX_DEST_INDEX + 8
.equ V6_TX_WRITTEN, V6_TX_LENGTH + 8
.equ V6_TX_FILE_CRC, V6_TX_WRITTEN + 8
.equ V6_TX_DIR, V6_TX_FILE_CRC + 8
.equ V6_TX_CRC_FRAMES, V6_TX_DIR + 8
.equ V6_TX_PHASE, V6_TX_CRC_FRAMES + 24
.equ V6_TX_CURSOR, V6_TX_PHASE + 4
.equ V6_TX_DIRECTORY_CRC, V6_TX_CURSOR + 4
.equ V6_TX_END, V6_TX_DIRECTORY_CRC + 8
.if V6_TX_END > VOLUME_DIR_PTR
    .error "V6 transaction metadata overlaps mounted metadata"
.endif

# RDI replace handle, RSI exact byte length, RDX read handle. Return token.
v6_tx_begin:
    cmp byte ptr [rbx + VOLUME_IS_V6], 1
    jne .Lv6_tx_unavailable
    cmp qword ptr [rbx + VOLUME_STATE], 0
    je .Lv6_tx_unavailable
    cmp rsi, V6_MAX_FILE
    ja .Lv6_tx_invalid
    cmp qword ptr [rbx + V6_TX_OWNER], 0
    jne .Lv6_tx_busy
    cmp dword ptr [rbx + VFS_WRITE_DIRECTORY_ID], 0
    je .Lv6_tx_denied
    cmp rdi, rdx
    je .Lv6_tx_invalid
    call vfs_check_scoped_writer
    jc .Lv6_tx_unavailable

    push rbp
    push r14
    push r15
    sub rsp, 32
    mov [rsp], rdi
    mov [rsp + 8], rdx
    mov r14, rsi
    call vfs_find
    test rdx, rdx
    jz .Lv6_begin_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], VFS_RIGHT_TYPED_REPLACE
    jne .Lv6_begin_denied
    mov r15, [rdx + VFS_HANDLE_INDEX]
    mov rdi, r15
    call v6_file_record
    test rax, rax
    jz .Lv6_begin_denied
    movzx eax, word ptr [rax + VOLUME_TYPED_PARENT]
    cmp eax, [rbx + VFS_WRITE_DIRECTORY_ID]
    jne .Lv6_begin_denied
    mov rdi, [rsp + 8]
    call vfs_find
    test rdx, rdx
    jz .Lv6_begin_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], VFS_RIGHT_READ
    jne .Lv6_begin_denied
    mov rdi, [rdx + VFS_HANDLE_INDEX]
    cmp rdi, r15
    je .Lv6_begin_invalid
    call v6_file_record
    test rax, rax
    jz .Lv6_begin_denied
    mov rax, [rbx + VOLUME_GENERATION]
    inc rax
    js .Lv6_begin_invalid
    mov rbp, [rbx + V6_TX_SEQUENCE]
    inc rbp
    js .Lv6_begin_invalid

    mov [rbx + V6_TX_DEST_INDEX], r15
    mov [rbx + V6_TX_LENGTH], r14
    mov rax, [rsp]
    mov [rbx + V6_TX_DEST_HANDLE], rax
    mov rax, [rsp + 8]
    mov [rbx + V6_TX_SOURCE_HANDLE], rax
    mov rax, [rbx + VOLUME_GENERATION]
    mov [rbx + V6_TX_GENERATION], rax
    mov eax, 1
    mov ecx, 1 + V6_SLOT_SECTORS
    cmp qword ptr [rbx + VOLUME_BASE], 1
    cmove eax, ecx
    mov [rbx + V6_TX_BASE], rax
    xor r15d, r15d
.Lv6_begin_alloc:
    call vm_zero_frame
    jc .Lv6_begin_nomem
    mov [rbx + V6_TX_DIR + r15 * 8], rax
    inc r15d
    cmp r15d, 4
    jb .Lv6_begin_alloc
    call v6_tx_layout
    jc .Lv6_begin_no_space

    # A successful flush separates footer invalidation from any payload
    # write. Read it back before handing the owner a transaction token.
    lea rdi, [rbx + VOLUME_BUFFER]
    mov ecx, 512 / 8
    xor eax, eax
    rep stosq
    mov edi, V6_FOOTER
    lea rsi, [rbx + VOLUME_BUFFER]
    call v6_tx_write_sector
    jc .Lv6_begin_io
    call virtio_block_flush
    jc .Lv6_begin_io
    mov edi, V6_FOOTER
    add rdi, [rbx + V6_TX_BASE]
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lv6_begin_io
    lea rdi, [rbx + VOLUME_BUFFER]
    mov ecx, 512 / 8
    xor eax, eax
    repe scasq
    jne .Lv6_begin_io

    mov rax, [r13 + TASK_PID]
    mov [rbx + V6_TX_OWNER], rax
    mov [rbx + V6_TX_SEQUENCE], rbp
    mov dword ptr [rbx + V6_TX_FILE_CRC], -1
    mov rax, rbp
    jmp .Lv6_begin_done
.Lv6_begin_nomem:
    call v6_tx_reset
    mov rax, -12
    jmp .Lv6_begin_done
.Lv6_begin_no_space:
    call v6_tx_reset
    mov rax, -28
    jmp .Lv6_begin_done
.Lv6_begin_io:
    call v6_tx_reset
    mov rax, -5
    jmp .Lv6_begin_done
.Lv6_begin_denied:
    mov rax, -13
    jmp .Lv6_begin_done
.Lv6_begin_invalid:
    mov rax, -22
.Lv6_begin_done:
    lea rsp, [rsp + 32]
    pop r15
    pop r14
    pop rbp
    ret

# Reserve the new file at the start of the inactive data area. Pack
# unchanged extents after it while keeping typed identities and order.
v6_tx_layout:
    mov rdi, [rbx + V6_TX_DIR]
    mov rsi, [rbx + VOLUME_DIR_PTR]
    mov ecx, PAGE_SIZE / 8
    rep movsq
    mov rdi, [rbx + V6_TX_DIR]
    mov eax, [rbx + V6_TX_DEST_INDEX]
    shl eax, 6
    lea r8, [rdi + rax]
    mov eax, [rbx + V6_TX_LENGTH]
    mov [r8 + VOLUME_LENGTH_FIELD], eax
    mov dword ptr [r8 + VOLUME_CRC_FIELD], 0
    mov ecx, V6_DATA_FIRST
    xor edx, edx
    test eax, eax
    cmovnz edx, ecx
    mov [r8 + VOLUME_LBA_FIELD], rdx
    add eax, 511
    shr eax, 9
    add ecx, eax
    mov r9d, [rbx + V6_COUNT]
.Lv6_layout_next:
    test r9d, r9d
    jz .Lv6_layout_done
    cmp rdi, r8
    je .Lv6_layout_advance
    mov eax, [rdi + VOLUME_LENGTH_FIELD]
    test eax, eax
    jz .Lv6_layout_advance
    mov [rdi + VOLUME_LBA_FIELD], rcx
    add eax, 511
    shr eax, 9
    add ecx, eax
    cmp ecx, V6_CHECKSUM_FIRST
    ja .Lv6_layout_full
.Lv6_layout_advance:
    add rdi, VOLUME_ENTRY_BYTES
    dec r9d
    jmp .Lv6_layout_next
.Lv6_layout_done:
    clc
    ret
.Lv6_layout_full:
    stc
    ret

# RDI token, RSI one page-contained user span, RDX size, R10 file offset.
v6_tx_append:
    call v6_tx_enter
    jc .Lv6_tx_denied
    cmp dword ptr [rbx + V6_TX_PHASE], 0
    jne .Lv6_tx_invalid
    lea rax, [rdx - 1]
    cmp rax, PAGE_SIZE - 1
    ja .Lv6_tx_invalid
    cmp r10, [rbx + V6_TX_WRITTEN]
    jne .Lv6_tx_invalid
    mov rax, [rbx + V6_TX_LENGTH]
    sub rax, r10
    cmp rdx, rax
    ja .Lv6_tx_invalid
    je .Lv6_append_preflight
    test edx, 511
    jnz .Lv6_tx_invalid
.Lv6_append_preflight:
    push rbp
    push r14
    push r15
    mov r14, rdx
    mov rbp, r10
    shr ebp, 9
    add ebp, V6_DATA_FIRST
    lea rdi, [rbx + VFS_IO_BUFFER]
    call copy_from_user
    jc .Lv6_append_fault

    lea rdi, [rbx + VFS_IO_BUFFER]
    mov rsi, r14
    mov eax, [rbx + V6_TX_FILE_CRC]
    call volume_crc32_update
    mov [rbx + V6_TX_FILE_CRC], eax
    lea r15, [rbx + VFS_IO_BUFFER]
    mov ecx, r14d
    neg ecx
    and ecx, 511
    xor eax, eax
    rep stosb
    lea eax, [r14 + 511]
    shr eax, 9
    add rax, rbp
    push rax
    sub rsp, 8
.Lv6_append_sector:
    mov rdi, rbp
    mov rsi, r15
    call v6_tx_stage_sector
    jc .Lv6_append_io
    inc ebp
    add r15, 512
    cmp rbp, [rsp + 8]
    jb .Lv6_append_sector
    add [rbx + V6_TX_WRITTEN], r14
    mov rax, r14
    add rsp, 16
    jmp .Lv6_append_done
.Lv6_append_io:
    add rsp, 16
    call v6_tx_reset
    mov rax, -5
    jmp .Lv6_append_done
.Lv6_append_fault:
    mov rax, -14
.Lv6_append_done:
    pop r15
    pop r14
    pop rbp
    ret

# Write and verify one covered inactive sector before recording its CRC.
# RDI slot-relative sector, RSI trusted 512-byte buffer.
v6_tx_stage_sector:
    push rbp
    push r14
    push r15
    mov rbp, rdi
    call v6_tx_write_verify
    jc .Lv6_stage_done
    lea rdi, [rbx + VOLUME_BUFFER]
    mov esi, 512
    call volume_crc32
    mov rdx, rbp
    shr rdx, 10
    mov r15, [rbx + V6_TX_CRC_FRAMES + rdx * 8]
    and ebp, 1023
    mov [r15 + rbp * 4], eax
    clc
.Lv6_stage_done:
    pop r15
    pop r14
    pop rbp
    ret

v6_tx_write_verify:
    push rbp
    push r14
    push r15
    mov rbp, rdi
    mov r14, rsi
    call v6_tx_write_sector
    jc .Lv6_verify_done
    mov rdi, rbp
    add rdi, [rbx + V6_TX_BASE]
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lv6_verify_done
    mov rsi, r14
    lea rdi, [rbx + VOLUME_BUFFER]
    mov ecx, 512 / 8
    repe cmpsq
    jne .Lv6_verify_mismatch
    clc
    jmp .Lv6_verify_done
.Lv6_verify_mismatch:
    stc
.Lv6_verify_done:
    pop r15
    pop r14
    pop rbp
    ret

# The only V6 block-write path is bound to the reserved inactive slot.
v6_tx_write_sector:
    cmp rdi, V6_SLOT_SECTORS
    jae .Lv6_tx_write_bad
    mov rax, [rbx + V6_TX_BASE]
    cmp rax, 1
    je .Lv6_tx_write_check
    cmp rax, 1 + V6_SLOT_SECTORS
    jne .Lv6_tx_write_bad
.Lv6_tx_write_check:
    cmp rax, [rbx + VOLUME_BASE]
    je .Lv6_tx_write_bad
    add rdi, rax
    jmp virtio_block_write
.Lv6_tx_write_bad:
    stc
    ret

v6_tx_abort:
    call v6_tx_enter
    jc .Lv6_tx_denied
    call v6_tx_reset
    xor eax, eax
    ret

v6_tx_enter:
    cmp byte ptr [rbx + VOLUME_IS_V6], 1
    jne .Lv6_tx_enter_bad
    test rdi, rdi
    jz .Lv6_tx_enter_bad
    cmp rdi, [rbx + V6_TX_SEQUENCE]
    jne .Lv6_tx_enter_bad
    mov rax, [r13 + TASK_PID]
    cmp rax, [rbx + V6_TX_OWNER]
    jne .Lv6_tx_enter_bad
    mov rax, [rbx + VOLUME_GENERATION]
    cmp rax, [rbx + V6_TX_GENERATION]
    jne .Lv6_tx_enter_bad
    clc
    ret
.Lv6_tx_enter_bad:
    stc
    ret

v6_tx_close_handle:
    test rdi, rdi
    jz .Lv6_tx_release_done
    cmp rdi, [rbx + V6_TX_DEST_HANDLE]
    je v6_tx_reset
    cmp rdi, [rbx + V6_TX_SOURCE_HANDLE]
    je v6_tx_reset
    ret

v6_tx_release_owner:
    cmp rdi, [rbx + V6_TX_OWNER]
    je v6_tx_reset
.Lv6_tx_release_done:
    ret

v6_tx_reset:
    push r13
    xor r13d, r13d
.Lv6_tx_free:
    mov rdi, [rbx + V6_TX_DIR + r13 * 8]
    test rdi, rdi
    jz .Lv6_tx_free_next
    call frame_free
.Lv6_tx_free_next:
    inc r13d
    cmp r13d, 4
    jb .Lv6_tx_free
    lea rdi, [rbx + V6_TX_OWNER]
    mov ecx, (V6_TX_END - V6_TX_OWNER) / 8
    xor eax, eax
    rep stosq
    pop r13
    ret

.Lv6_tx_denied:
    mov rax, -13
    ret
.Lv6_tx_invalid:
    mov rax, -22
    ret
.Lv6_tx_busy:
    mov rax, -16
    ret
.Lv6_tx_unavailable:
    mov rax, -30
    ret

.include "fs/v6_commit.inc"
