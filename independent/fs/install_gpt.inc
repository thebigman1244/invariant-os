# Fixed GPT geometry of an Invariant installation disk. A valid CRC is
# necessary, but only one of the fixed root extents can become writable.
.equ INSTALL_GPT_CAPACITY, 131072
.equ INSTALL_GPT_PRIMARY_HEADER, 1
.equ INSTALL_GPT_PRIMARY_TABLE, 2
.equ INSTALL_GPT_BACKUP_HEADER, INSTALL_GPT_CAPACITY - 1
.equ INSTALL_GPT_ENTRY_COUNT, 128
.equ INSTALL_GPT_ENTRY_BYTES, 128
.equ INSTALL_GPT_TABLE_SECTORS, (INSTALL_GPT_ENTRY_COUNT * INSTALL_GPT_ENTRY_BYTES) / 512
.equ INSTALL_GPT_BACKUP_TABLE, INSTALL_GPT_BACKUP_HEADER - INSTALL_GPT_TABLE_SECTORS
.equ INSTALL_GPT_FIRST_USABLE, INSTALL_GPT_PRIMARY_TABLE + INSTALL_GPT_TABLE_SECTORS
.equ INSTALL_GPT_LAST_USABLE, INSTALL_GPT_BACKUP_TABLE - 1
.equ INSTALL_GPT_HEADER_BYTES, 92
.equ INSTALL_GPT_ESP_FIRST, 2048
.equ INSTALL_GPT_ESP_LAST, 129023
.equ INSTALL_GPT_VOLUME_FIRST, 129024
.equ INSTALL_GPT_VOLUME_LAST, 129046
.equ INSTALL_GPT_EXPANDED_LAST, INSTALL_GPT_VOLUME_FIRST + VOLUME_EXPANDED_DISK_SECTORS - 1
.equ INSTALL_GPT_V5_LAST, INSTALL_GPT_VOLUME_FIRST + VOLUME_V5_DISK_SECTORS - 1
.equ INSTALL_GPT_COPY_DAMAGED, 0
.equ INSTALL_GPT_COPY_FIXED, 1
.equ INSTALL_GPT_COPY_CONFLICT, 2
.equ INSTALL_GPT_COPY_EXPANDED, 4
.equ INSTALL_GPT_COPY_V5, 8

# RDI physical sector capacity, R12 boot context. Return an absolute LBA
# only after checking both GPT copies. At least one must be intact, and
# either copy can veto the installation scope with a checksummed conflict.
installed_find_volume:
    cmp rdi, INSTALL_GPT_CAPACITY
    jne .Linstall_gpt_bad_capacity
    push rbx
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 16
    cld
    call vm_zero_frame
    jc .Linstall_gpt_failed
    mov rbx, rax
    mov edi, INSTALL_GPT_PRIMARY_HEADER
    mov esi, INSTALL_GPT_BACKUP_HEADER
    mov edx, INSTALL_GPT_PRIMARY_TABLE
    call .Linstall_gpt_check_copy
    mov [rsp], eax
    mov edi, INSTALL_GPT_BACKUP_HEADER
    mov esi, INSTALL_GPT_PRIMARY_HEADER
    mov edx, INSTALL_GPT_BACKUP_TABLE
    call .Linstall_gpt_check_copy
    # A damaged copy contributes no bits. Any conflict prevents a match.
    or eax, [rsp]
    mov ebp, eax
    mov rdi, rbx
    call frame_free
    jc .Linstall_gpt_failed
    mov edx, VOLUME_DISK_SECTORS
    cmp ebp, INSTALL_GPT_COPY_FIXED
    je .Linstall_gpt_found
    mov edx, VOLUME_EXPANDED_DISK_SECTORS
    cmp ebp, INSTALL_GPT_COPY_EXPANDED
    je .Linstall_gpt_found
    cmp ebp, INSTALL_GPT_COPY_V5
    jne .Linstall_gpt_failed
    mov edx, VOLUME_V5_DISK_SECTORS
.Linstall_gpt_found:
    mov eax, INSTALL_GPT_VOLUME_FIRST
    clc
    jmp .Linstall_gpt_done
.Linstall_gpt_failed:
    xor eax, eax
    stc
.Linstall_gpt_done:
    lea rsp, [rsp + 16]
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret
.Linstall_gpt_bad_capacity:
    xor eax, eax
    stc
    ret

# RDI header LBA, RSI alternate LBA, RDX table LBA. All are fixed
# caller-supplied values. RBX is the single-sector scratch buffer. EAX
# reports damaged/unreadable (0), exact layout (1), or a conflict (2).
.Linstall_gpt_check_copy:
    sub rsp, 8
    mov r13, rdi
    mov r14, rsi
    mov r15, rdx
    mov rsi, rbx
    call virtio_block_read
    jc .Linstall_gpt_copy_bad
    movabs rax, 0x5452415020494645  # EFI PART
    cmp [rbx], rax
    jne .Linstall_gpt_copy_bad
    mov esi, [rbx + 12]
    cmp esi, INSTALL_GPT_HEADER_BYTES
    jb .Linstall_gpt_copy_bad
    cmp esi, 512
    ja .Linstall_gpt_copy_bad
    mov ebp, [rbx + 16]
    mov dword ptr [rbx + 16], 0
    mov rdi, rbx
    call volume_crc32
    cmp eax, ebp
    jne .Linstall_gpt_copy_bad

    # A checksummed header claiming another geometry is itself a conflict.
    # In particular, never follow a table address from disk.
    cmp dword ptr [rbx + 8], 0x00010000
    jne .Linstall_gpt_copy_conflict
    cmp dword ptr [rbx + 12], INSTALL_GPT_HEADER_BYTES
    jne .Linstall_gpt_copy_conflict
    cmp dword ptr [rbx + 20], 0
    jne .Linstall_gpt_copy_conflict
    cmp [rbx + 24], r13
    jne .Linstall_gpt_copy_conflict
    cmp [rbx + 32], r14
    jne .Linstall_gpt_copy_conflict
    cmp qword ptr [rbx + 40], INSTALL_GPT_FIRST_USABLE
    jne .Linstall_gpt_copy_conflict
    cmp qword ptr [rbx + 48], INSTALL_GPT_LAST_USABLE
    jne .Linstall_gpt_copy_conflict
    mov rax, [rbx + 56]
    or rax, [rbx + 64]
    jz .Linstall_gpt_copy_conflict
    cmp [rbx + 72], r15
    jne .Linstall_gpt_copy_conflict
    cmp dword ptr [rbx + 80], INSTALL_GPT_ENTRY_COUNT
    jne .Linstall_gpt_copy_conflict
    cmp dword ptr [rbx + 84], INSTALL_GPT_ENTRY_BYTES
    jne .Linstall_gpt_copy_conflict

    xor eax, eax
    lea rdi, [rbx + INSTALL_GPT_HEADER_BYTES]
    mov ecx, 512 - INSTALL_GPT_HEADER_BYTES
    repe scasb
    setne byte ptr [rsp + 1]
    mov r14d, [rbx + 88]
    mov byte ptr [rsp], 0

    mov ebp, -1
    xor r13d, r13d
.Linstall_gpt_read_entries:
    lea rdi, [r15 + r13]
    mov rsi, rbx
    call virtio_block_read
    jc .Linstall_gpt_copy_bad
    mov rdi, rbx
    mov ecx, 512 / 8
    test r13d, r13d
    jnz .Linstall_gpt_empty_entries
    call .Linstall_gpt_check_partitions
    setc byte ptr [rsp]
    mov [rsp + 4], eax
    lea rdi, [rbx + 2 * INSTALL_GPT_ENTRY_BYTES]
    mov ecx, (512 - 2 * INSTALL_GPT_ENTRY_BYTES) / 8
.Linstall_gpt_empty_entries:
    xor eax, eax
    repe scasq
    je .Linstall_gpt_entries_crc
    mov byte ptr [rsp], 1
.Linstall_gpt_entries_crc:
    mov eax, ebp
    mov rdi, rbx
    mov esi, 512
    call .Linstall_gpt_crc_update
    mov ebp, eax
    inc r13d
    cmp r13d, INSTALL_GPT_TABLE_SECTORS
    jb .Linstall_gpt_read_entries
    not ebp
    cmp ebp, r14d
    jne .Linstall_gpt_copy_bad
    cmp byte ptr [rsp], 0
    jne .Linstall_gpt_copy_conflict
    # Padding is outside the header CRC. It cannot conceal a conflict in
    # the checksummed table and only invalidates an otherwise fixed copy.
    cmp byte ptr [rsp + 1], 0
    jne .Linstall_gpt_copy_bad
    mov eax, [rsp + 4]
    jmp .Linstall_gpt_copy_return
.Linstall_gpt_copy_conflict:
    mov eax, INSTALL_GPT_COPY_CONFLICT
    jmp .Linstall_gpt_copy_return
.Linstall_gpt_copy_bad:
    mov eax, INSTALL_GPT_COPY_DAMAGED
.Linstall_gpt_copy_return:
    lea rsp, [rsp + 8]
    ret

.Linstall_gpt_check_partitions:
    movabs rax, 0x11d2f81fc12a7328
    cmp [rbx], rax
    jne .Linstall_gpt_partition_bad
    movabs rax, 0x3bc93ec9a0004bba
    cmp [rbx + 8], rax
    jne .Linstall_gpt_partition_bad
    cmp qword ptr [rbx + 32], INSTALL_GPT_ESP_FIRST
    jne .Linstall_gpt_partition_bad
    cmp qword ptr [rbx + 40], INSTALL_GPT_ESP_LAST
    jne .Linstall_gpt_partition_bad

    lea rdx, [rbx + INSTALL_GPT_ENTRY_BYTES]
    movabs rax, 0x56e523fa0963b5e0
    cmp [rdx], rax
    jne .Linstall_gpt_partition_bad
    movabs rax, 0xc90b5cdf1ffce2aa
    cmp [rdx + 8], rax
    jne .Linstall_gpt_partition_bad
    cmp qword ptr [rdx + 32], INSTALL_GPT_VOLUME_FIRST
    jne .Linstall_gpt_partition_bad
    mov r8d, INSTALL_GPT_COPY_FIXED
    cmp qword ptr [rdx + 40], INSTALL_GPT_VOLUME_LAST
    je .Linstall_gpt_partition_ids
    mov r8d, INSTALL_GPT_COPY_EXPANDED
    cmp qword ptr [rdx + 40], INSTALL_GPT_EXPANDED_LAST
    je .Linstall_gpt_partition_ids
    cmp qword ptr [rdx + 40], INSTALL_GPT_V5_LAST
    jne .Linstall_gpt_partition_bad
    mov r8d, INSTALL_GPT_COPY_V5

.Linstall_gpt_partition_ids:
    mov rax, [rbx + 16]
    or rax, [rbx + 24]
    jz .Linstall_gpt_partition_bad
    mov rax, [rdx + 16]
    or rax, [rdx + 24]
    jz .Linstall_gpt_partition_bad
    mov rax, [rbx + 16]
    xor rax, [rdx + 16]
    mov rcx, [rbx + 24]
    xor rcx, [rdx + 24]
    or rax, rcx
    jz .Linstall_gpt_partition_bad
    mov eax, r8d
    clc
    ret
.Linstall_gpt_partition_bad:
    stc
    ret

# Reflected IEEE CRC-32 update without the initial or final inversion.
# Retaining the accumulator lets the complete 16 KiB table fit one buffer.
.Linstall_gpt_crc_update:
    movzx edx, byte ptr [rdi]
    xor eax, edx
    mov ecx, 8
.Linstall_gpt_crc_bit:
    shr eax, 1
    jnc .Linstall_gpt_crc_next
    xor eax, 0xedb88320
.Linstall_gpt_crc_next:
    dec ecx
    jnz .Linstall_gpt_crc_bit
    inc rdi
    dec rsi
    jnz .Linstall_gpt_crc_update
    ret
