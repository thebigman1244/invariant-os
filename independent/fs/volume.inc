.equ VOLUME_STATE, 103424
.equ VOLUME_DIRECTORY, VOLUME_STATE + 8
.equ VOLUME_BUFFER, VOLUME_DIRECTORY + 512
.equ VOLUME_BASE, VOLUME_BUFFER + 512
.equ VOLUME_GENERATION, VOLUME_BASE + 8
.equ VOLUME_FORMAT, VOLUME_GENERATION + 8
.equ VOLUME_NEXT_OBJECT_ID, VOLUME_FORMAT + 4
.equ VOLUME_INSTALLED_LBA, VOLUME_NEXT_OBJECT_ID + 4
.equ VOLUME_SLOT_PAYLOAD, VOLUME_INSTALLED_LBA + 8
.equ VOLUME_INSTALLED_SECTORS, VOLUME_SLOT_PAYLOAD + 8
.equ VOLUME_DIR_PTR, 105480
.equ VOLUME_IS_V6, VOLUME_DIR_PTR + 8
.equ VOLUME_TYPED, 3
.equ VOLUME_SECTOR_BYTES, 512
.equ VOLUME_ENTRIES, 8
.equ VOLUME_ENTRY_BYTES, 64
.equ VOLUME_NAME_BYTES, 32
.equ VOLUME_LBA_FIELD, 32
.equ VOLUME_LENGTH_FIELD, 40
.equ VOLUME_CRC_FIELD, 44
.equ VOLUME_RESERVED_FIELD, 48
.equ VOLUME_MAGIC, 0x3130305346564e49  # INVFS001

.include "fs/generations.inc"
.include "fs/directory.inc"

.if INVARIANT_INSTALLED_DISK
.include "fs/install_gpt.inc"

# The installed build operates solely on the validated root partition. GPT
# and ESP sectors are unreachable through volume reads or commit writes.
volume_write_sector:
    test rdi, rdi
    jz .Lvolume_sector_denied
    mov rax, [r12 + CTX_WORKSPACE]
    cmp rdi, [rax + VOLUME_INSTALLED_SECTORS]
    jae .Lvolume_sector_denied
    mov rax, [rax + VOLUME_INSTALLED_LBA]
    test rax, rax
    jz .Lvolume_sector_denied
    add rdi, rax
    jmp virtio_block_write
volume_read_sector:
    mov rax, [r12 + CTX_WORKSPACE]
    cmp rdi, [rax + VOLUME_INSTALLED_SECTORS]
    jae .Lvolume_sector_denied
    mov rax, [rax + VOLUME_INSTALLED_LBA]
    test rax, rax
    jz .Lvolume_sector_denied
    add rdi, rax
    jmp virtio_block_read
.Lvolume_sector_denied:
    stc
    ret
.else
.set volume_read_sector, virtio_block_read
volume_write_sector:
    mov rax, [r12 + CTX_WORKSPACE]
    cmp byte ptr [rax + VOLUME_IS_V6], 0
    jne .Lvolume_read_only
    jmp virtio_block_write
.Lvolume_read_only:
    stc
    ret
.include "fs/v6.inc"
.endif

# R12 is the boot context. RDI is physical capacity for a direct volume.
# A validated installed root uses its authorized partition capacity instead.
volume_mount:
    push rbx
    push rbp
    sub rsp, 8
    mov rbx, [r12 + CTX_WORKSPACE]
    call volume_unpublish
    mov byte ptr [rbx + VOLUME_IS_V6], 0
    mov rbp, rdi
    mov qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_SLOT_SECTORS
.if INVARIANT_INSTALLED_DISK
    mov rbp, [rbx + VOLUME_INSTALLED_SECTORS]
.endif
    cmp rbp, 2
    jb .Lvolume_discover_bad
    xor edi, edi
    lea rsi, [rbx + VOLUME_BUFFER]
    call volume_read_sector
    jc .Lvolume_discover_bad
    mov rdi, rbp
    xor esi, esi
    movabs rax, VOLUME_SLOT_MAGIC
    cmp qword ptr [rbx + VOLUME_BUFFER], rax
    jne .Lvolume_check_typed_marker
.if INVARIANT_INSTALLED_DISK
    cmp rbp, VOLUME_DISK_SECTORS
    jne .Lvolume_discover_bad
.endif
    jmp .Lvolume_discover_generations
.Lvolume_check_typed_marker:
    movabs rax, VOLUME_TYPED_SLOT_MAGIC
    cmp qword ptr [rbx + VOLUME_BUFFER], rax
    je .Lvolume_discover_typed
    movabs rax, VOLUME_EXPANDED_SLOT_MAGIC
    cmp qword ptr [rbx + VOLUME_BUFFER], rax
    jne .Lvolume_check_v5_marker
    cmp rbp, VOLUME_EXPANDED_DISK_SECTORS
    jne .Lvolume_discover_bad
    mov qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_EXPANDED_SLOT_SECTORS
    jmp .Lvolume_discover_typed_format
.Lvolume_check_v5_marker:
    movabs rax, VOLUME_V5_SLOT_MAGIC
    cmp qword ptr [rbx + VOLUME_BUFFER], rax
    jne .Lvolume_discover_v1
    cmp rbp, VOLUME_V5_DISK_SECTORS
    jne .Lvolume_discover_bad
    mov qword ptr [rbx + VOLUME_SLOT_PAYLOAD], VOLUME_V5_SLOT_SECTORS
    jmp .Lvolume_discover_typed_format
.Lvolume_discover_typed:
    cmp rbp, VOLUME_DISK_SECTORS
    jne .Lvolume_discover_bad
.Lvolume_discover_typed_format:
    mov esi, VOLUME_TYPED
.Lvolume_discover_generations:
    call volume_mount_generations
    jmp .Lvolume_discover_done
.Lvolume_discover_v1:
.if !INVARIANT_INSTALLED_DISK
    movabs rax, V6_MARKER
    cmp [rbx + VOLUME_BUFFER], rax
    jne .Lvolume_discover_legacy
    call volume_v6_mount
    jmp .Lvolume_discover_done
.Lvolume_discover_legacy:
    call volume_mount_inner
    jmp .Lvolume_discover_done
.endif
.Lvolume_discover_bad:
    stc
.Lvolume_discover_done:
    lea rsp, [rsp + 8]
    pop rbp
    pop rbx
    ret

# RDI is the inner v1 sector count and RSI is its physical start sector.
# At base zero, volume_mount has already read the header into VOLUME_BUFFER.
volume_mount_inner:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    cld
    mov rbx, [r12 + CTX_WORKSPACE]
    call volume_unpublish
    mov rbp, rdi
    mov [rbx + VOLUME_BASE], rsi
    lea r13, [rbx + VOLUME_BUFFER]
    test rsi, rsi
    jz .Lvolume_mount_header
    mov rdi, rsi
    mov rsi, r13
    call volume_read_sector
    jc .Lvolume_mount_bad
.Lvolume_mount_header:
    movabs rax, VOLUME_MAGIC
    cmp qword ptr [r13], rax
    jne .Lvolume_mount_bad
    cmp dword ptr [r13 + 8], 1
    jne .Lvolume_mount_bad
    mov r14d, [r13 + 12]
    cmp r14d, VOLUME_ENTRIES
    ja .Lvolume_mount_bad
    mov r15d, [r13 + 16]
    lea rdi, [r13 + 20]
    mov ecx, VOLUME_SECTOR_BYTES - 20
    xor eax, eax
    repe scasb
    jne .Lvolume_mount_bad

    lea r13, [rbx + VOLUME_DIRECTORY]
    mov rdi, [rbx + VOLUME_BASE]
    inc rdi
    mov rsi, r13
    call volume_read_sector
    jc .Lvolume_mount_bad
    mov rdi, r13
    mov esi, VOLUME_SECTOR_BYTES
    call volume_crc32
    cmp eax, r15d
    jne .Lvolume_mount_bad

    xor r15d, r15d
.Lvolume_directory_entry:
    cmp r15d, r14d
    jae .Lvolume_check_padding
    mov rdi, r13
    call volume_validate_name
    jc .Lvolume_mount_bad
    mov rax, [r13 + VOLUME_LBA_FIELD]
    cmp rax, 2
    jb .Lvolume_mount_bad
    cmp rax, rbp
    jae .Lvolume_mount_bad
    mov edx, [r13 + VOLUME_LENGTH_FIELD]
    dec edx
    cmp edx, VOLUME_SECTOR_BYTES - 1
    ja .Lvolume_mount_bad
    mov rdx, [r13 + VOLUME_RESERVED_FIELD]
    or rdx, [r13 + VOLUME_RESERVED_FIELD + 8]
    jne .Lvolume_mount_bad

    lea r9, [rbx + VOLUME_DIRECTORY]
.Lvolume_check_duplicate:
    cmp r9, r13
    jae .Lvolume_next_entry
    cmp rax, [r9 + VOLUME_LBA_FIELD]
    je .Lvolume_mount_bad
    mov rdi, r13
    mov rsi, r9
    mov ecx, VOLUME_NAME_BYTES / 8
    repe cmpsq
    je .Lvolume_mount_bad
    add r9, VOLUME_ENTRY_BYTES
    jmp .Lvolume_check_duplicate
.Lvolume_next_entry:
    inc r15d
    add r13, VOLUME_ENTRY_BYTES
    jmp .Lvolume_directory_entry

.Lvolume_check_padding:
    mov ecx, VOLUME_ENTRIES
    sub ecx, r14d
    shl ecx, 6
    jz .Lvolume_publish
    mov rdi, r13
    xor eax, eax
    repe scasb
    jne .Lvolume_mount_bad
.Lvolume_publish:
    lea rax, [r14 + 1]  # Count + 1 leaves zero as the unmounted state.
    mov [rbx + VOLUME_STATE], rax
    clc
    jmp .Lvolume_mount_done
.Lvolume_mount_bad:
    call volume_unpublish
    stc
.Lvolume_mount_done:
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# RBX addresses the filesystem workspace.
volume_unpublish:
    mov qword ptr [rbx + VOLUME_STATE], 0
    mov qword ptr [rbx + VOLUME_BASE], 0
    mov qword ptr [rbx + VOLUME_GENERATION], 0
    mov dword ptr [rbx + VOLUME_FORMAT], 0
    mov dword ptr [rbx + VOLUME_NEXT_OBJECT_ID], 0
    lea rax, [rbx + VOLUME_DIRECTORY]
    mov [rbx + VOLUME_DIR_PTR], rax
    ret

# RDI addresses one directory entry. Reject empty and reserved path names,
# whitespace/control bytes, slash and backslash, and nonzero NUL padding.
volume_validate_name:
    cmp word ptr [rdi], 0x002e
    je .Lvolume_bad_name
    cmp word ptr [rdi], 0x2e2e
    jne .Lvolume_name_begin
    cmp byte ptr [rdi + 2], 0
    je .Lvolume_bad_name
.Lvolume_name_begin:
    cmp byte ptr [rdi], 0
    je .Lvolume_bad_name
    mov ecx, VOLUME_NAME_BYTES
.Lvolume_name_byte:
    mov al, [rdi]
    test al, al
    jz .Lvolume_name_padding
    cmp al, 0x21
    jb .Lvolume_bad_name
    cmp al, 0x7e
    ja .Lvolume_bad_name
    cmp al, '/'
    je .Lvolume_bad_name
    cmp al, 0x5c
    je .Lvolume_bad_name
    inc rdi
    dec ecx
    jnz .Lvolume_name_byte
.Lvolume_bad_name:
    stc
    ret
.Lvolume_name_padding:
    repe scasb
    jne .Lvolume_bad_name
    clc
    ret

# RDI is a trusted NUL-padded root filename. Return its table index in RAX
# with carry clear, or carry set when the volume or file is absent.
volume_find:
    mov rdx, [r12 + CTX_WORKSPACE]
    mov r9, rdi
    mov r8, [rdx + VOLUME_STATE]
    mov r10d, [rdx + VOLUME_FORMAT]
    mov rdx, [rdx + VOLUME_DIR_PTR]
    xor eax, eax
.Lvolume_find_next:
    cmp r8, 1
    jbe .Lvolume_not_found
    dec r8
    cmp r10d, VOLUME_TYPED
    jne .Lvolume_find_compare
    cmp word ptr [rdx + VOLUME_TYPED_PARENT], VOLUME_ROOT_ID
    jne .Lvolume_find_skip
    cmp byte ptr [rdx + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lvolume_find_skip
.Lvolume_find_compare:
    mov rdi, r9
    mov rsi, rdx
    mov ecx, VOLUME_NAME_BYTES / 8
    repe cmpsq
    je .Lvolume_find_done
.Lvolume_find_skip:
    inc eax
    add rdx, VOLUME_ENTRY_BYTES
    jmp .Lvolume_find_next
.Lvolume_find_done:
    clc
    ret
.Lvolume_not_found:
    stc
    ret

# RDI is a trusted NUL-padded name, RSI a kernel buffer of at least one sector.
# The boot checks use this interface. VFS resolves the name only at open time.
volume_read:
    push rsi
    call volume_find
    pop rsi
    jc .Lvolume_read_missing
    mov rdi, rax
    mov edx, VOLUME_SECTOR_BYTES
    jmp volume_read_index
.Lvolume_read_missing:
    xor eax, eax
    stc
    ret

# RDI is a directory index, RSI trusted output, RDX its byte capacity.
# An insufficient capacity leaves the mount valid. A failed data check
# invalidates it. Only checked logical bytes are copied to another buffer.
# A caller using VFS_IO_BUFFER directly may consume it only on success.
volume_read_index:
.if !INVARIANT_INSTALLED_DISK
    mov rax, [r12 + CTX_WORKSPACE]
    cmp byte ptr [rax + VOLUME_IS_V6], 0
    jne volume_v6_read_whole
.endif
    push rbx
    push rbp
    push r13
    push r14
    push r15
    cld
    mov rbx, [r12 + CTX_WORKSPACE]
    mov r13, rsi
    mov rax, [rbx + VOLUME_STATE]
    test rax, rax
    jz .Lvolume_read_bad
    dec rax
    cmp rdi, rax
    jae .Lvolume_read_bad
    shl rdi, 6
    lea r14, [rbx + VOLUME_DIRECTORY + rdi]
    mov ebp, [r14 + VOLUME_LENGTH_FIELD]
    cmp rbp, rdx
    ja .Lvolume_read_bad
    cmp dword ptr [rbx + VOLUME_FORMAT], VOLUME_TYPED
    jne .Lvolume_read_flat
    cmp byte ptr [r14 + VOLUME_TYPED_KIND], VOLUME_KIND_FILE
    jne .Lvolume_read_bad
    test ebp, ebp
    jz .Lvolume_read_empty
    test r13, r13
    jz .Lvolume_read_bad

    lea r15, [rbx + VFS_IO_BUFFER]
    mov rdi, [r14 + VOLUME_LBA_FIELD]
    add rdi, [rbx + VOLUME_BASE]
    mov rsi, r15
    lea edx, [rbp + VOLUME_SECTOR_BYTES - 1]
    shr edx, 9
    call volume_read_sector_run
    jc .Lvolume_read_invalidate
    mov rdi, r14
    mov rsi, r15
    call volume_check_typed_extent
    jc .Lvolume_read_invalidate
    cmp r13, r15
    je .Lvolume_read_success
    mov rsi, r15
    jmp .Lvolume_read_copy
.Lvolume_read_flat:
    test r13, r13
    jz .Lvolume_read_bad
    call .Lvolume_read_cached_sector
    jc .Lvolume_read_invalidate
    lea rdi, [rbx + VOLUME_BUFFER]
    mov esi, ebp
    call volume_crc32
    cmp eax, [r14 + VOLUME_CRC_FIELD]
    jne .Lvolume_read_invalidate
    lea rsi, [rbx + VOLUME_BUFFER]
.Lvolume_read_copy:
    mov rdi, r13
    mov ecx, ebp
    rep movsb
.Lvolume_read_success:
.Lvolume_read_empty:
    mov eax, ebp
    clc
    jmp .Lvolume_read_done

.Lvolume_read_invalidate:
    call volume_unpublish
.Lvolume_read_bad:
    xor eax, eax
    stc
.Lvolume_read_done:
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret
.Lvolume_read_cached_sector:
    mov rdi, [r14 + VOLUME_LBA_FIELD]
    add rdi, [rbx + VOLUME_BASE]
    lea rsi, [rbx + VOLUME_BUFFER]
    jmp volume_read_sector

# RDI volume-relative first sector, RSI trusted output, RDX sector count.
# Callers reserve enough space for every sector, including the final tail.
volume_read_sector_run:
    test rdx, rdx
    jz .Lvolume_run_bad
    cmp rdx, VOLUME_TYPED_V5_FILE_BYTES / VOLUME_SECTOR_BYTES
    ja .Lvolume_run_bad
    push r13
    push r14
    push r15
    mov r13, rdi
    mov r14, rsi
    mov r15, rdx
.Lvolume_run_next:
    mov rdi, r13
    mov rsi, r14
    call volume_read_sector
    jc .Lvolume_run_done
    inc r13
    add r14, VOLUME_SECTOR_BYTES
    dec r15
    jnz .Lvolume_run_next
    clc
.Lvolume_run_done:
    pop r15
    pop r14
    pop r13
    ret
.Lvolume_run_bad:
    stc
    ret

# RDI is a validated nonempty typed record, RSI its full rounded extent.
# Return the logical byte length only when the CRC and final tail match.
volume_check_typed_extent:
    push r13
    push r14
    push r15
    mov r13, rdi
    mov r14, rsi
    mov r15d, [r13 + VOLUME_LENGTH_FIELD]
    mov rdi, r14
    mov esi, r15d
    call volume_crc32
    cmp eax, [r13 + VOLUME_CRC_FIELD]
    jne .Lvolume_check_extent_bad
    mov ecx, r15d
    neg ecx
    and ecx, VOLUME_SECTOR_BYTES - 1
    jz .Lvolume_check_extent_ok
    lea rdi, [r14 + r15]
    xor eax, eax
    repe scasb
    jne .Lvolume_check_extent_bad
.Lvolume_check_extent_ok:
    mov eax, r15d
    clc
    jmp .Lvolume_check_extent_done
.Lvolume_check_extent_bad:
    stc
.Lvolume_check_extent_done:
    pop r15
    pop r14
    pop r13
    ret

# Reflected IEEE CRC-32. RDI bytes, RSI length, EAX result.
volume_crc32:
    mov eax, -1
    call volume_crc32_update
    not eax
    ret

# Continue a reflected checksum using an uncomplemented EAX state.
volume_crc32_update:
    test rsi, rsi
    jz .Lvolume_crc_done
.Lvolume_crc_byte:
    movzx edx, byte ptr [rdi]
    xor eax, edx
    mov ecx, 8
.Lvolume_crc_bit:
    shr eax, 1
    jnc .Lvolume_crc_next_bit
    xor eax, 0xedb88320
.Lvolume_crc_next_bit:
    dec ecx
    jnz .Lvolume_crc_bit
    inc rdi
    dec rsi
    jnz .Lvolume_crc_byte
.Lvolume_crc_done:
    ret
