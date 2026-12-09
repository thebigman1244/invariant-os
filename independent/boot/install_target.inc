# UEFI Block I/O installation onto one explicitly marked blank disk.
.equ INVT_ALLOC_PAGES, 40
.equ INVT_FREE_PAGES, 48
.equ INVT_FREE_POOL, 72
.equ INVT_HANDLE_PROTOCOL, 152
.equ INVT_LOCATE_HANDLES, 312
.equ INVT_BY_PROTOCOL, 2
.equ INVT_LOADER_DATA, 2
.equ INVT_MEDIA, 8
.equ INVT_READ_BLOCKS, 24
.equ INVT_WRITE_BLOCKS, 32
.equ INVT_FLUSH_BLOCKS, 40
.equ INVT_MEDIA_ID, 0
.equ INVT_MEDIA_PRESENT, 5
.equ INVT_MEDIA_PARTITION, 6
.equ INVT_MEDIA_READ_ONLY, 7
.equ INVT_MEDIA_BLOCK_SIZE, 12
.equ INVT_MEDIA_ALIGNMENT, 16
.equ INVT_MEDIA_LAST_BLOCK, 24

.equ INVT_DISK_SECTORS, 131072
.equ INVT_SECTOR_BYTES, 512
.equ INVT_RECORD_BYTES, 8 + INVT_SECTOR_BYTES
.equ INVT_SCAN_BYTES, 65536
.equ INVT_SCAN_SECTORS, INVT_SCAN_BYTES / INVT_SECTOR_BYTES
.equ INVT_SCAN_PAGES, INVT_SCAN_BYTES / 4096
.equ INVT_HANDLE_LIMIT, 1024
.equ INVT_RECORD_LIMIT, 1024

# Microsoft x64 shadow space occupies offsets 0..31 and argument 5 uses 32.
.equ INVT_BUFFER, 40
.equ INVT_HANDLES, 48
.equ INVT_HANDLE_COUNT, 56
.equ INVT_HANDLE_INDEX, 64
.equ INVT_SELECTED_PROTOCOL, 72
.equ INVT_SELECTED_MEDIA_ID, 80
.equ INVT_THIS_MEDIA_ID, 84
.equ INVT_THIS_PROTOCOL, 88
.equ INVT_FIRST_RECORD, 96
.equ INVT_CURRENT_LBA, 104
.equ INVT_BATCH_SECTORS, 112
.equ INVT_RESULT, 116
.equ INVT_LOCALS, 120

.equ INSTALL_TARGET_UNAVAILABLE, 1
.equ INSTALL_TARGET_AMBIGUOUS, 2
.equ INSTALL_TARGET_FIRMWARE_ERROR, 3
.equ INSTALL_TARGET_COPY_ERROR, 4
.equ INSTALL_TARGET_BAD_INPUT, 5

# RBX is the aligned scratch buffer and RBP the current Block I/O protocol.
# Supply R8=LBA and R9=byte count. EDX uses the selected MediaId snapshot.
.macro invt_block_call method
    mov rcx, rbp
    mov edx, [rsp + INVT_SELECTED_MEDIA_ID]
    mov [rsp + 32], rbx
    call qword ptr [rbp + \method]
    test rax, rax
.endm

# RDI=validated sparse records, ESI=count, R12=Boot Services, R13=source
# device handle. Restore callee-saved registers. RAX is zero on success.
install_target:
    test rdi, rdi
    jz .Linvt_bad_input
    test r12, r12
    jz .Linvt_bad_input
    test r13, r13
    jz .Linvt_bad_input
    cmp esi, 2
    jb .Linvt_bad_input
    cmp esi, INVT_RECORD_LIMIT
    ja .Linvt_bad_input
    mov eax, esi
    imul rax, INVT_RECORD_BYTES
    add rax, rdi
    jc .Linvt_bad_input
    cmp qword ptr [rdi], 0
    jne .Linvt_bad_input

    push rbx
    push rbp
    push rdi
    push rsi
    push r14
    push r15
    sub rsp, INVT_LOCALS
    mov r14, rdi
    mov r15d, esi
    mov [rsp + INVT_FIRST_RECORD], rdi
    xor ebx, ebx
    mov qword ptr [rsp + INVT_BUFFER], 0
    mov qword ptr [rsp + INVT_HANDLES], 0
    mov qword ptr [rsp + INVT_HANDLE_COUNT], 0
    mov qword ptr [rsp + INVT_HANDLE_INDEX], 0
    mov qword ptr [rsp + INVT_SELECTED_PROTOCOL], 0
    cld

    mov ecx, INVT_BY_PROTOCOL
    lea rdx, [rip + .Linvt_block_guid]
    xor r8d, r8d
    lea r9, [rsp + INVT_HANDLE_COUNT]
    lea rax, [rsp + INVT_HANDLES]
    mov [rsp + 32], rax
    call qword ptr [r12 + INVT_LOCATE_HANDLES]
    test rax, rax
    jz .Linvt_handle_buffer
    movabs rdx, 0x800000000000000e  # EFI_NOT_FOUND
    cmp rax, rdx
    je .Linvt_unavailable
    jmp .Linvt_firmware_error
.Linvt_handle_buffer:
    mov rax, [rsp + INVT_HANDLE_COUNT]
    test rax, rax
    jz .Linvt_unavailable
    cmp rax, INVT_HANDLE_LIMIT
    ja .Linvt_firmware_error
    cmp qword ptr [rsp + INVT_HANDLES], 0
    je .Linvt_firmware_error

    xor ecx, ecx                 # AllocateAnyPages
    mov edx, INVT_LOADER_DATA
    mov r8d, INVT_SCAN_PAGES
    lea r9, [rsp + INVT_BUFFER]
    call qword ptr [r12 + INVT_ALLOC_PAGES]
    test rax, rax
    jnz .Linvt_firmware_error
    mov rbx, [rsp + INVT_BUFFER]
    test rbx, rbx
    jz .Linvt_firmware_error
    test ebx, 4095
    jnz .Linvt_firmware_error

.Linvt_next_handle:
    mov rdx, [rsp + INVT_HANDLES]
    mov rax, [rsp + INVT_HANDLE_INDEX]
    cmp rax, [rsp + INVT_HANDLE_COUNT]
    jae .Linvt_handles_done
    mov rcx, [rdx + rax * 8]
    inc qword ptr [rsp + INVT_HANDLE_INDEX]
    cmp rcx, r13
    je .Linvt_next_handle
    test rcx, rcx
    jz .Linvt_firmware_error
    lea rdx, [rip + .Linvt_block_guid]
    lea r8, [rsp + INVT_THIS_PROTOCOL]
    mov qword ptr [r8], 0
    call qword ptr [r12 + INVT_HANDLE_PROTOCOL]
    test rax, rax
    jnz .Linvt_firmware_error
    mov rbp, [rsp + INVT_THIS_PROTOCOL]
    test rbp, rbp
    jz .Linvt_firmware_error
    call .Linvt_eligible_media
    test rax, rax
    jz .Linvt_next_handle
    cmp qword ptr [rbp + INVT_READ_BLOCKS], 0
    je .Linvt_firmware_error
    mov edx, [rax + INVT_MEDIA_ID]
    mov [rsp + INVT_THIS_MEDIA_ID], edx
    mov rcx, rbp
    xor r8d, r8d
    mov r9d, INVT_SECTOR_BYTES
    mov [rsp + 32], rbx
    call qword ptr [rbp + INVT_READ_BLOCKS]
    test rax, rax
    jnz .Linvt_firmware_error
    call .Linvt_marker
    jc .Linvt_next_handle
    cmp qword ptr [rsp + INVT_SELECTED_PROTOCOL], 0
    jne .Linvt_ambiguous
    mov [rsp + INVT_SELECTED_PROTOCOL], rbp
    mov eax, [rsp + INVT_THIS_MEDIA_ID]
    mov [rsp + INVT_SELECTED_MEDIA_ID], eax
    jmp .Linvt_next_handle

.Linvt_handles_done:
    mov rbp, [rsp + INVT_SELECTED_PROTOCOL]
    test rbp, rbp
    jz .Linvt_unavailable
    cmp qword ptr [rbp + INVT_WRITE_BLOCKS], 0
    je .Linvt_firmware_error
    cmp qword ptr [rbp + INVT_FLUSH_BLOCKS], 0
    je .Linvt_firmware_error

    mov qword ptr [rsp + INVT_CURRENT_LBA], 1
.Linvt_scan:
    mov r8, [rsp + INVT_CURRENT_LBA]
    mov r9d, INVT_DISK_SECTORS
    sub r9d, r8d
    jz .Linvt_recheck
    mov eax, INVT_SCAN_SECTORS
    cmp r9d, eax
    cmova r9d, eax
    mov [rsp + INVT_BATCH_SECTORS], r9d
    shl r9d, 9
    invt_block_call INVT_READ_BLOCKS
    jnz .Linvt_firmware_error
    mov rdi, rbx
    mov ecx, [rsp + INVT_BATCH_SECTORS]
    shl ecx, 6
    xor eax, eax
    repe scasq
    jne .Linvt_unavailable
    mov eax, [rsp + INVT_BATCH_SECTORS]
    add [rsp + INVT_CURRENT_LBA], rax
    jmp .Linvt_scan

.Linvt_recheck:
    call .Linvt_eligible_media
    test rax, rax
    jz .Linvt_unavailable
    mov eax, [rax + INVT_MEDIA_ID]
    cmp eax, [rsp + INVT_SELECTED_MEDIA_ID]
    jne .Linvt_unavailable
    xor r8d, r8d
    mov r9d, INVT_SECTOR_BYTES
    invt_block_call INVT_READ_BLOCKS
    jnz .Linvt_firmware_error
    call .Linvt_marker
    jc .Linvt_unavailable

    # Record zero is held back until all later records are verified and
    # flushed. The validated stream has increasing absolute physical LBAs.
    add r14, INVT_RECORD_BYTES
    dec r15d
.Linvt_copy_record:
    mov r8, [r14]
    mov [rsp + INVT_CURRENT_LBA], r8
    lea rsi, [r14 + 8]
    mov rdi, rbx
    mov ecx, INVT_SECTOR_BYTES / 8
    rep movsq
    mov r9d, INVT_SECTOR_BYTES
    invt_block_call INVT_WRITE_BLOCKS
    jnz .Linvt_copy_error

    # A successful read must fetch fresh bytes, even if the data was zeros.
    mov rdi, rbx
    mov ecx, INVT_SECTOR_BYTES / 8
.Linvt_invert_buffer:
    not qword ptr [rdi]
    add rdi, 8
    loop .Linvt_invert_buffer
    mov r8, [rsp + INVT_CURRENT_LBA]
    mov r9d, INVT_SECTOR_BYTES
    invt_block_call INVT_READ_BLOCKS
    jnz .Linvt_copy_error
    lea rsi, [r14 + 8]
    mov rdi, rbx
    mov ecx, INVT_SECTOR_BYTES / 8
    repe cmpsq
    jne .Linvt_copy_error

    test r15d, r15d
    jz .Linvt_final_flush
    add r14, INVT_RECORD_BYTES
    dec r15d
    jnz .Linvt_copy_record
    mov rcx, rbp
    call qword ptr [rbp + INVT_FLUSH_BLOCKS]
    test rax, rax
    jnz .Linvt_copy_error
    mov r14, [rsp + INVT_FIRST_RECORD]
    jmp .Linvt_copy_record

.Linvt_final_flush:
    mov rcx, rbp
    call qword ptr [rbp + INVT_FLUSH_BLOCKS]
    test rax, rax
    jnz .Linvt_copy_error
    xor eax, eax
    jmp .Linvt_cleanup
.Linvt_unavailable:
    mov eax, INSTALL_TARGET_UNAVAILABLE
    jmp .Linvt_cleanup
.Linvt_ambiguous:
    mov eax, INSTALL_TARGET_AMBIGUOUS
    jmp .Linvt_cleanup
.Linvt_firmware_error:
    mov eax, INSTALL_TARGET_FIRMWARE_ERROR
    jmp .Linvt_cleanup
.Linvt_copy_error:
    mov eax, INSTALL_TARGET_COPY_ERROR

.Linvt_cleanup:
    mov [rsp + INVT_RESULT], eax
    test rbx, rbx
    jz .Linvt_free_handles
    mov rcx, rbx
    mov edx, INVT_SCAN_PAGES
    call qword ptr [r12 + INVT_FREE_PAGES]
.Linvt_free_handles:
    mov rcx, [rsp + INVT_HANDLES]
    test rcx, rcx
    jz .Linvt_return
    call qword ptr [r12 + INVT_FREE_POOL]
.Linvt_return:
    mov eax, [rsp + INVT_RESULT]
    add rsp, INVT_LOCALS
    pop r15
    pop r14
    pop rsi
    pop rdi
    pop rbp
    pop rbx
    ret
.Linvt_bad_input:
    mov eax, INSTALL_TARGET_BAD_INPUT
    ret

# RBP is a protocol pointer. Return its media iff the whole disk qualifies.
# Page alignment covers valid IoAlign values up to 4096.
.Linvt_eligible_media:
    mov rax, [rbp + INVT_MEDIA]
    test rax, rax
    jz .Linvt_media_ineligible
    cmp byte ptr [rax + INVT_MEDIA_PRESENT], 1
    jne .Linvt_media_ineligible
    cmp byte ptr [rax + INVT_MEDIA_PARTITION], 0
    jne .Linvt_media_ineligible
    cmp byte ptr [rax + INVT_MEDIA_READ_ONLY], 0
    jne .Linvt_media_ineligible
    cmp dword ptr [rax + INVT_MEDIA_BLOCK_SIZE], INVT_SECTOR_BYTES
    jne .Linvt_media_ineligible
    cmp qword ptr [rax + INVT_MEDIA_LAST_BLOCK], INVT_DISK_SECTORS - 1
    jne .Linvt_media_ineligible
    mov ecx, [rax + INVT_MEDIA_ALIGNMENT]
    cmp ecx, 4096
    ja .Linvt_media_ineligible
    lea edx, [ecx - 1]
    test ecx, edx
    jnz .Linvt_media_ineligible
    ret
.Linvt_media_ineligible:
    xor eax, eax
    ret

# The whole first block must be the opt-in marker and zero padding.
.Linvt_marker:
    movabs rax, 0x3130544754564e49  # INVTGT01
    cmp [rbx], rax
    jne .Linvt_marker_bad
    lea rdi, [rbx + 8]
    mov ecx, INVT_SECTOR_BYTES / 8 - 1
    xor eax, eax
    repe scasq
    jne .Linvt_marker_bad
    clc
    ret
.Linvt_marker_bad:
    stc
    ret

.p2align 3
.Linvt_block_guid:
    .long 0x964e5b21
    .short 0x6459, 0x11d2
    .byte 0x8e, 0x39, 0, 0xa0, 0xc9, 0x69, 0x72, 0x3b
.purgem invt_block_call
