.equ COMMIT_SECTOR, 512
.equ COMMIT_SLOT_SECTORS, 10
.equ COMMIT_FIRST_SLOT, 1
.equ COMMIT_SECOND_SLOT, 12
.equ COMMIT_MAGIC, 0x32304d4f43564e49  # INVCOM02
.equ COMMIT_DIRECTORY, COMMIT_SECTOR
.equ COMMIT_FOOTER, 2 * COMMIT_SECTOR
.equ COMMIT_OLD_BASE, 0
.equ COMMIT_NEW_BASE, 8
.equ COMMIT_FILE_SECTOR, 16
.equ COMMIT_DIRECTORY_CRC, 24
.equ COMMIT_CURRENT_BUFFER, 32
.equ COMMIT_LOCALS, 48

# Replace one existing root file in a mounted generation volume.
# RDI directory index, RSI trusted file bytes, RDX byte count. Commit to the
# inactive region and leave the current mount intact until the caller remounts.
# Call with interrupts masked and no file handles that can survive a remount.
volume_commit_file:
    test rdx, rdx
    jz .Lcommit_invalid
    cmp rdx, COMMIT_SECTOR
    ja .Lcommit_invalid
    push rbp
    push rbx
    push r13
    push r14
    push r15
    sub rsp, COMMIT_LOCALS
    mov rbp, rdx
    mov r15, rsi
    mov r14, [r12 + CTX_WORKSPACE]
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
    cmp rdi, rax
    jae .Lcommit_no_page
    mov rbx, rdi
    mov rax, [r14 + VOLUME_BASE]
    mov [rsp + COMMIT_OLD_BASE], rax
    mov edx, COMMIT_FIRST_SLOT
    mov ecx, COMMIT_SECOND_SLOT
    cmp eax, COMMIT_FIRST_SLOT
    cmove edx, ecx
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
    mov eax, [rdi + VOLUME_LBA_FIELD]
    mov [rsp + COMMIT_FILE_SECTOR], rax
    mov [rdi + VOLUME_LENGTH_FIELD], ebp
    mov rdi, r15
    mov rsi, rbp
    call volume_crc32
    mov [r13 + COMMIT_DIRECTORY + rbx + VOLUME_CRC_FIELD], eax
    lea rdi, [r13 + COMMIT_DIRECTORY]
    mov esi, COMMIT_SECTOR
    call volume_crc32
    mov [rsp + COMMIT_DIRECTORY_CRC], eax
    movabs rax, COMMIT_MAGIC
    mov [r13 + COMMIT_FOOTER], rax
    mov rax, [r14 + VOLUME_GENERATION]
    inc rax
    mov [r13 + COMMIT_FOOTER + 8], rax

    xor ebx, ebx
.Lcommit_sector:
    cmp ebx, 1
    je .Lcommit_directory
    cmp rbx, [rsp + COMMIT_FILE_SECTOR]
    je .Lcommit_file
    mov rdi, [rsp + COMMIT_OLD_BASE]
    add rdi, rbx
    mov rsi, r13
    call virtio_block_read
    jc .Lcommit_write_failed
    test ebx, ebx
    jnz .Lcommit_buffer
    mov eax, [rsp + COMMIT_DIRECTORY_CRC]
    mov [r13 + 16], eax
    jmp .Lcommit_buffer
.Lcommit_file:
    mov rdi, r13
    mov ecx, COMMIT_SECTOR / 8
    xor eax, eax
    rep stosq
    mov rdi, r13
    mov rsi, r15
    mov rcx, rbp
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
    call virtio_block_write
    jc .Lcommit_write_failed
    inc ebx
    cmp ebx, COMMIT_SLOT_SECTORS
    jb .Lcommit_sector

    call virtio_block_flush
    jc .Lcommit_write_failed
    lea rdi, [r13 + COMMIT_FOOTER]
    mov esi, 56
    call volume_crc32
    mov [r13 + COMMIT_FOOTER + 56], eax
    mov rdi, [rsp + COMMIT_NEW_BASE]
    add rdi, COMMIT_SLOT_SECTORS
    lea rsi, [r13 + COMMIT_FOOTER]
    call virtio_block_write
    jc .Lcommit_write_failed
    call virtio_block_flush
    jc .Lcommit_write_failed
    mov rdi, r13
    call frame_free
    jmp .Lcommit_return
.Lcommit_write_failed:
    mov rdi, r13
    call frame_free
.Lcommit_no_page:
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
    stc
    ret
