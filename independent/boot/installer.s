.intel_syntax noprefix
.text

.equ INST_ST_BOOT_SERVICES, 96
.equ INST_BS_ALLOCATE_PAGES, 40
.equ INST_BS_FREE_PAGES, 48
.equ INST_BS_HANDLE_PROTOCOL, 152
.equ INST_LI_DEVICE_HANDLE, 24
.equ INST_FS_OPEN_VOLUME, 8
.equ INST_FILE_OPEN, 8
.equ INST_FILE_CLOSE, 16
.equ INST_FILE_READ, 32
.equ INST_HEADER_BYTES, 24
.equ INST_RECORD_BYTES, 520
.equ INST_RECORD_LIMIT, 1024
.equ INST_READ_LIMIT, INST_HEADER_BYTES + INST_RECORD_BYTES * INST_RECORD_LIMIT + 1
.equ INST_READ_PAGES, (INST_READ_LIMIT + 4095) / 4096
.equ INST_LAST_LBA, 131071
.equ INST_VOLUME_LBA, 129024
.equ INST_LOADED_IMAGE, 40
.equ INST_FILESYSTEM, 48
.equ INST_ROOT, 56
.equ INST_FILE, 64
.equ INST_PAGES, 72
.equ INST_FILE_BYTES, 80
.equ INST_STATUS, 88

.macro inst_call object, method, error
    lea rbx, [rip + \error]
    call qword ptr [\object + \method]
    test rax, rax
    jnz .Linst_failed
.endm

# EFI application entry. The file and target IO use UEFI Boot Services.
installer_entry:
    push rbx
    push rsi
    push rdi
    push r12
    push r13
    push r14
    push r15
    sub rsp, 96
    cld
    mov r14, rcx
    mov r12, [rdx + INST_ST_BOOT_SERVICES]
    xor r15d, r15d
    mov qword ptr [rsp + INST_ROOT], 0
    mov qword ptr [rsp + INST_FILE], 0
    call serial_init
    lea rsi, [rip + inst_entry_message]
    call serial_string

    mov rcx, r14
    lea rdx, [rip + inst_loaded_image_guid]
    lea r8, [rsp + INST_LOADED_IMAGE]
    inst_call r12, INST_BS_HANDLE_PROTOCOL, inst_media_error
    mov rax, [rsp + INST_LOADED_IMAGE]
    mov r13, [rax + INST_LI_DEVICE_HANDLE]
    mov rcx, r13
    lea rdx, [rip + inst_filesystem_guid]
    lea r8, [rsp + INST_FILESYSTEM]
    inst_call r12, INST_BS_HANDLE_PROTOCOL, inst_media_error
    mov rcx, [rsp + INST_FILESYSTEM]
    lea rdx, [rsp + INST_ROOT]
    inst_call rcx, INST_FS_OPEN_VOLUME, inst_media_error
    mov rcx, [rsp + INST_ROOT]
    lea rdx, [rsp + INST_FILE]
    lea r8, [rip + inst_payload_path]
    mov r9d, 1
    mov qword ptr [rsp + 32], 0
    inst_call rcx, INST_FILE_OPEN, inst_media_error

    xor ecx, ecx              # AllocateAnyPages
    mov edx, 2                # EfiLoaderData
    mov r8d, INST_READ_PAGES
    lea r9, [rsp + INST_PAGES]
    inst_call r12, INST_BS_ALLOCATE_PAGES, inst_buffer_error
    mov r15, [rsp + INST_PAGES]
    mov qword ptr [rsp + INST_FILE_BYTES], INST_READ_LIMIT
    mov rcx, [rsp + INST_FILE]
    lea rdx, [rsp + INST_FILE_BYTES]
    mov r8, r15
    inst_call rcx, INST_FILE_READ, inst_media_error
    lea rdi, [rsp + INST_FILE]
    call inst_close
    lea rdi, [rsp + INST_ROOT]
    call inst_close

    mov rdi, r15
    mov rsi, [rsp + INST_FILE_BYTES]
    call inst_validate_payload
    lea rbx, [rip + inst_payload_error]
    jc .Linst_failed
    lea rsi, [rip + inst_verified_message]
    call serial_string
    lea rdi, [r15 + INST_HEADER_BYTES]
    mov esi, [r15 + 12]
    call install_target
    test rax, rax
    jz .Linst_success
    lea rsi, [rip + inst_target_code]
    mov r14, rax
    call serial_string
    mov rax, r14
    call serial_hex64
    lea rsi, [rip + inst_newline]
    call serial_string
    lea rbx, [rip + inst_target_error]
.Linst_failed:
    mov rsi, rbx
    call serial_string
    mov qword ptr [rsp + INST_STATUS], 1
    jmp .Linst_cleanup
.Linst_success:
    mov qword ptr [rsp + INST_STATUS], 0
.Linst_cleanup:
    lea rdi, [rsp + INST_FILE]
    call inst_close
    lea rdi, [rsp + INST_ROOT]
    call inst_close
    test r15, r15
    jz .Linst_finish
    mov rcx, r15
    mov edx, INST_READ_PAGES
    call qword ptr [r12 + INST_BS_FREE_PAGES]
.Linst_finish:
    cmp qword ptr [rsp + INST_STATUS], 0
    jne .Linst_rejected
    lea rsi, [rip + inst_success_message]
    call serial_string
    mov eax, 0x11             # QEMU debug-exit, status 35
    mov dx, 0xf4
    out dx, eax
    xor eax, eax
    jmp .Linst_return
.Linst_rejected:
    mov eax, 0x12             # QEMU debug-exit, status 37
    mov dx, 0xf4
    out dx, eax
    movabs rax, 0x8000000000000001
.Linst_return:
    add rsp, 96
    pop r15
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbx
    ret

# RDI points to an optional EFI_FILE_PROTOCOL handle slot.
inst_close:
    sub rsp, 40
    mov rcx, [rdi]
    test rcx, rcx
    jz .Linst_closed
    mov qword ptr [rdi], 0
    call qword ptr [rcx + INST_FILE_CLOSE]
.Linst_closed:
    add rsp, 40
    ret

# Validate the complete payload before any target can be opened for writing.
# The CRC detects corruption. The dedicated VM and marked target scope
# which disk this installer can modify.
inst_validate_payload:
    cmp rsi, INST_HEADER_BYTES
    jb .Linst_payload_bad
    movabs rax, 0x3130534e49564e49  # INVINS01
    cmp [rdi], rax
    jne .Linst_payload_bad
    cmp dword ptr [rdi + 8], 1
    jne .Linst_payload_bad
    cmp dword ptr [rdi + 20], 0
    jne .Linst_payload_bad
    mov edx, [rdi + 12]
    cmp edx, 3
    jb .Linst_payload_bad
    cmp edx, INST_RECORD_LIMIT
    ja .Linst_payload_bad
    imul rax, rdx, INST_RECORD_BYTES
    add rax, INST_HEADER_BYTES
    cmp rax, rsi
    jne .Linst_payload_bad
    mov r8d, [rdi + 16]
    add rdi, INST_HEADER_BYTES
    sub esi, INST_HEADER_BYTES
    push rdi
    call inst_crc32
    pop rdi
    cmp eax, r8d
    jne .Linst_payload_bad
    cmp qword ptr [rdi], 0
    jne .Linst_payload_bad
    cmp word ptr [rdi + 8 + 510], 0xaa55
    jne .Linst_payload_bad
    cmp byte ptr [rdi + 8 + 450], 0xee
    jne .Linst_payload_bad
    cmp dword ptr [rdi + 8 + 454], 1
    jne .Linst_payload_bad
    cmp dword ptr [rdi + 8 + 458], INST_LAST_LBA
    jne .Linst_payload_bad
    movabs r10, 0x5452415020494645  # EFI PART
    cmp qword ptr [rdi + INST_RECORD_BYTES], 1
    jne .Linst_payload_bad
    cmp [rdi + INST_RECORD_BYTES + 8], r10
    jne .Linst_payload_bad

    xor r9d, r9d
    xor r11d, r11d
    add rdi, INST_RECORD_BYTES
    dec edx
.Linst_check_records:
    mov rax, [rdi]
    cmp rax, r9
    jbe .Linst_payload_bad
    cmp rax, INST_LAST_LBA
    ja .Linst_payload_bad
    mov r9, rax
    cmp eax, INST_VOLUME_LBA
    jne .Linst_record_checked
    movabs rax, 0x3530304c53564e49  # INVSL005
    cmp [rdi + 8], rax
    je .Linst_volume_found
    movabs rax, 0x3430304c53564e49  # INVSL004
    cmp [rdi + 8], rax
    je .Linst_volume_found
    movabs rax, 0x3330304c53564e49  # INVSL003
    cmp [rdi + 8], rax
    je .Linst_volume_found
    movabs rax, 0x3230304c53564e49  # INVSL002
    cmp [rdi + 8], rax
    jne .Linst_payload_bad
.Linst_volume_found:
    mov r11d, 1
.Linst_record_checked:
    add rdi, INST_RECORD_BYTES
    dec edx
    jnz .Linst_check_records
    cmp r9d, INST_LAST_LBA
    jne .Linst_payload_bad
    cmp [rdi - INST_RECORD_BYTES + 8], r10
    jne .Linst_payload_bad
    test r11d, r11d
    jz .Linst_payload_bad
    clc
    ret
.Linst_payload_bad:
    stc
    ret

# Reflected IEEE CRC-32 over RDI/ESI. Preserve the record count and expected CRC.
inst_crc32:
    mov eax, -1
.Linst_crc_byte:
    movzx ecx, byte ptr [rdi]
    xor eax, ecx
    mov ecx, 8
.Linst_crc_bit:
    shr eax, 1
    jnc .Linst_crc_next
    xor eax, 0xedb88320
.Linst_crc_next:
    loop .Linst_crc_bit
    inc rdi
    dec esi
    jnz .Linst_crc_byte
    not eax
    ret

.include "boot/install_target.inc"
.include "boot/serial.inc"

.p2align 3
inst_loaded_image_guid:
    .long 0x5b1b31a1
    .word 0x9562, 0x11d2
    .byte 0x8e, 0x3f, 0, 0xa0, 0xc9, 0x69, 0x72, 0x3b
inst_filesystem_guid:
    .long 0x964e5b22
    .word 0x6459, 0x11d2
    .byte 0x8e, 0x39, 0, 0xa0, 0xc9, 0x69, 0x72, 0x3b
inst_payload_path: .short 92, 73, 78, 83, 84, 65, 76, 76, 46, 66, 73, 78, 0
inst_entry_message: .asciz "INV installer: UEFI application started\r\n"
inst_verified_message: .asciz "INV installer: payload and sector bounds verified\r\n"
inst_success_message: .asciz "INV installer: native disk installation complete\r\n"
inst_media_error: .asciz "INV installer error: cannot read installation media\r\n"
inst_buffer_error: .asciz "INV installer error: cannot allocate payload buffer\r\n"
inst_payload_error: .asciz "INV installer error: invalid installation payload\r\n"
inst_target_error: .asciz "INV installer error: target rejected or disk write failed\r\n"
inst_target_code: .asciz "INV installer: target status 0x"
inst_newline: .asciz "\r\n"
