.equ VOLUME_SLOT_MAGIC, 0x3230304c53564e49    # INVSL002
.equ VOLUME_FOOTER_MAGIC, 0x32304d4f43564e49  # INVCOM02
.equ VOLUME_SLOT_SECTORS, 10
.equ VOLUME_SLOT_A, 1
.equ VOLUME_SLOT_B, 12
.equ VOLUME_DISK_SECTORS, 23
.equ VOLUME_FOOTER_GENERATION, 8
.equ VOLUME_FOOTER_SECTOR_CRCS, 16
.equ VOLUME_FOOTER_CRC, 56
.equ VOLUME_FOOTER_BYTES, 60
.equ VOLUME_TYPED_DATA_FIRST, 2
.equ VOLUME_TYPED_DATA_SECTORS, VOLUME_SLOT_SECTORS - VOLUME_TYPED_DATA_FIRST
.equ VOLUME_TYPED_FILE_BYTES, VOLUME_TYPED_DATA_SECTORS * VOLUME_SECTOR_BYTES
.if VOLUME_TYPED_FILE_BYTES > PAGE_SIZE
.error "typed slot data must fit one frame"
.endif

# Validate both slots before ranking them. Fully valid duplicate generations
# make the disk ambiguous. RDI is capacity, ESI is the inner format selector,
# and the wrapper is in VOLUME_BUFFER.
volume_mount_generations:
    push rbx
    push rbp
    push r13
    push r14
    sub rsp, 8
    mov ebp, esi
    mov rbx, [r12 + CTX_WORKSPACE]
    cmp rdi, VOLUME_DISK_SECTORS
    jb .Lgenerations_bad
    lea rdi, [rbx + VOLUME_BUFFER + 8]
    mov ecx, VOLUME_SECTOR_BYTES - 8
    xor eax, eax
    repe scasb
    jne .Lgenerations_bad

    mov edi, VOLUME_SLOT_A
    mov esi, ebp
    call volume_probe_generation
    mov r13, rax
    mov edi, VOLUME_SLOT_B
    mov esi, ebp
    call volume_probe_generation
    mov r14, rax
    cmp r13, r14
    je .Lgenerations_bad
    mov esi, VOLUME_SLOT_A
    ja .Lgenerations_pick
    mov esi, VOLUME_SLOT_B
    mov r13, r14
.Lgenerations_pick:
    # Reconstruct the selected directory after probing the other slot.
    mov edi, VOLUME_SLOT_SECTORS
    mov edx, ebp
    call volume_mount_generation_payload
    jc .Lgenerations_bad
    mov [rbx + VOLUME_GENERATION], r13
    clc
    jmp .Lgenerations_done
.Lgenerations_bad:
    call volume_unpublish
    stc
.Lgenerations_done:
    lea rsp, [rsp + 8]
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# RDI is the candidate's first sector and ESI is the inner format selector.
# Return its positive generation or zero. The footer buffer is stack-local.
volume_probe_generation:
    push rbx
    push r13
    push r14
    push r15
    sub rsp, VOLUME_SECTOR_BYTES + 8
    mov [rsp + VOLUME_SECTOR_BYTES], esi
    mov rbx, [r12 + CTX_WORKSPACE]
    mov r13, rdi
    add rdi, VOLUME_SLOT_SECTORS
    mov rsi, rsp
    call volume_read_sector
    jc .Lprobe_failed
    movabs rax, VOLUME_FOOTER_MAGIC
    cmp [rsp], rax
    jne .Lprobe_failed
    mov r14, [rsp + VOLUME_FOOTER_GENERATION]
    test r14, r14
    jle .Lprobe_failed
    lea rdi, [rsp + VOLUME_FOOTER_BYTES]
    mov ecx, VOLUME_SECTOR_BYTES - VOLUME_FOOTER_BYTES
    xor eax, eax
    repe scasb
    jne .Lprobe_failed
    mov rdi, rsp
    mov esi, VOLUME_FOOTER_CRC
    call volume_crc32
    cmp eax, [rsp + VOLUME_FOOTER_CRC]
    jne .Lprobe_failed

    xor r15d, r15d
.Lprobe_sector:
    lea rdi, [r13 + r15]
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lprobe_failed
    lea rdi, [rbx + VOLUME_BUFFER]
    mov esi, VOLUME_SECTOR_BYTES
    call volume_crc32
    cmp eax, [rsp + VOLUME_FOOTER_SECTOR_CRCS + r15 * 4]
    jne .Lprobe_failed
    inc r15d
    cmp r15d, VOLUME_SLOT_SECTORS
    jb .Lprobe_sector

    mov edi, VOLUME_SLOT_SECTORS
    mov rsi, r13
    mov edx, [rsp + VOLUME_SECTOR_BYTES]
    call volume_mount_generation_payload
    jc .Lprobe_failed
    call volume_validate_slot_data
    jc .Lprobe_failed
    mov rax, r14
    jmp .Lprobe_done
.Lprobe_failed:
    xor eax, eax
.Lprobe_done:
    add rsp, VOLUME_SECTOR_BYTES + 8
    pop r15
    pop r14
    pop r13
    pop rbx
    ret

# The outer marker fixes the payload format of both candidates.
volume_mount_generation_payload:
    cmp edx, VOLUME_TYPED
    je volume_mount_typed
    jmp volume_mount_inner

# Check data CRCs and zero padding before a generation can be selected.
volume_validate_slot_data:
    mov rax, [r12 + CTX_WORKSPACE]
    cmp dword ptr [rax + VOLUME_FORMAT], VOLUME_TYPED
    je volume_validate_typed_slot_data
    push rbx
    push r13
    push r14
    push r15
    sub rsp, 8
    mov rbx, [r12 + CTX_WORKSPACE]
    mov r13d, 2
.Lslot_data_sector:
    mov r15, [rbx + VOLUME_STATE]
    dec r15
    lea r14, [rbx + VOLUME_DIRECTORY]
.Lslot_data_lookup:
    test r15, r15
    jz .Lslot_data_read
    cmp r13, [r14 + VOLUME_LBA_FIELD]
    je .Lslot_data_read
    add r14, VOLUME_ENTRY_BYTES
    dec r15
    jmp .Lslot_data_lookup
.Lslot_data_read:
    mov rdi, [rbx + VOLUME_BASE]
    add rdi, r13
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lslot_data_bad
    test r15, r15
    jz .Lslot_data_padding
    mov r15d, [r14 + VOLUME_LENGTH_FIELD]
    lea rdi, [rbx + VOLUME_BUFFER]
    mov esi, r15d
    call volume_crc32
    cmp eax, [r14 + VOLUME_CRC_FIELD]
    jne .Lslot_data_bad
.Lslot_data_padding:
    mov ecx, VOLUME_SECTOR_BYTES
    sub ecx, r15d
    jz .Lslot_data_next
    lea rdi, [rbx + VOLUME_BUFFER + r15]
    xor eax, eax
    repe scasb
    jne .Lslot_data_bad
.Lslot_data_next:
    inc r13d
    cmp r13d, VOLUME_SLOT_SECTORS
    jb .Lslot_data_sector
    clc
    jmp .Lslot_data_done
.Lslot_data_bad:
    stc
.Lslot_data_done:
    lea rsp, [rsp + 8]
    pop r15
    pop r14
    pop r13
    pop rbx
    ret


# Read the typed data area into one frame. The checked directory supplies
# non-overlapping extents, so walk runs and gaps in ascending sector order.
volume_validate_typed_slot_data:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    mov rbx, [r12 + CTX_WORKSPACE]
    cld
    call vm_zero_frame
    jc .Ltyped_data_bad
    mov rbp, rax
    mov rdi, [rbx + VOLUME_BASE]
    add rdi, VOLUME_TYPED_DATA_FIRST
    mov rsi, rbp
    mov edx, VOLUME_TYPED_DATA_SECTORS
    call volume_read_sector_run
    jc .Ltyped_data_reject
    mov r13d, VOLUME_TYPED_DATA_FIRST
.Ltyped_data_sector:
    mov r15, [rbx + VOLUME_STATE]
    dec r15
    lea r14, [rbx + VOLUME_DIRECTORY]
.Ltyped_data_lookup:
    test r15, r15
    jz .Ltyped_data_check
    cmp r13, [r14 + VOLUME_LBA_FIELD]
    je .Ltyped_data_check
    add r14, VOLUME_ENTRY_BYTES
    dec r15
    jmp .Ltyped_data_lookup
.Ltyped_data_check:
    lea rax, [r13 - VOLUME_TYPED_DATA_FIRST]
    shl rax, 9
    lea rsi, [rbp + rax]
    test r15, r15
    jz .Ltyped_data_gap
    mov rdi, r14
    call volume_check_typed_extent
    jc .Ltyped_data_reject
    add eax, VOLUME_SECTOR_BYTES - 1
    shr eax, 9
    jmp .Ltyped_data_next
.Ltyped_data_gap:
    mov rdi, rsi
    mov ecx, VOLUME_SECTOR_BYTES / 8
    xor eax, eax
    repe scasq
    jne .Ltyped_data_reject
    mov eax, 1
.Ltyped_data_next:
    add r13d, eax
    cmp r13d, VOLUME_SLOT_SECTORS
    jb .Ltyped_data_sector
    mov rdi, rbp
    call frame_free
    jmp .Ltyped_data_return
.Ltyped_data_reject:
    mov rdi, rbp
    call frame_free
.Ltyped_data_bad:
    stc
.Ltyped_data_return:
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret
