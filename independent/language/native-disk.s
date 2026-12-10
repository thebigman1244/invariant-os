.intel_syntax noprefix
.text

.equ SECTOR, 512
.equ PAGE, 4096
.equ DATA_PAGES, 9
# The output buffer holds 17 fixed records and up to 44 file sectors.
.equ KERNEL_LIMIT, 36 * SECTOR
.equ ARTIFACT_INPUT, 0x40004000
.equ OUTPUT, ARTIFACT_INPUT + PAGE
.equ DATA_END, ARTIFACT_INPUT + DATA_PAGES * PAGE
# The output may use part of the final page. Its last two sectors are
# private scratch for sector construction and transaction metadata.
.equ TEMP, DATA_END - 2 * SECTOR
.equ OUTPUT_BYTES, TEMP - OUTPUT
.equ GPT_TABLE_CRC, TEMP + SECTOR
.equ ZERO_SECTOR_CRC, GPT_TABLE_CRC + 4
.equ V5_HEADER_CRC, ZERO_SECTOR_CRC + 4
.equ EFI_HANDLE, TEMP + SECTOR + 16
.equ KERNEL_HANDLE, EFI_HANDLE + 8
.equ KERNEL_HEADER, KERNEL_HANDLE + 8
.equ KERNEL_HEADER_BYTES, 16
.if KERNEL_HEADER + KERNEL_HEADER_BYTES > DATA_END
    .error "kernel header exceeds packager scratch"
.endif
.equ HEADER_BYTES, 24
.equ RECORD_BYTES, SECTOR + 8
.equ FIXED_RECORDS, 17
.equ FILE_SECTORS, (OUTPUT_BYTES - HEADER_BYTES) / RECORD_BYTES - FIXED_RECORDS
.equ LEGACY_OUTPUT_PAGES, 4
.equ LEGACY_FILE_SECTORS, (LEGACY_OUTPUT_PAGES * PAGE - HEADER_BYTES) / RECORD_BYTES - FIXED_RECORDS
.equ COMMIT_LIMIT, 512
.equ SYS_EXIT, 1
.equ SYS_READ, 13
.equ SYS_REPLACE_SLICES, 43
.equ SYS_STREAM_BEGIN, 45
.equ SYS_STREAM_APPEND, 46
.equ SYS_STREAM_COMMIT, 47
.equ SYS_STREAM_ABORT, 48
.if FILE_SECTORS != (PAGE + KERNEL_LIMIT) / SECTOR || FILE_SECTORS + 5 > SECTOR / 4
    .error "installer payload and single-sector FAT chain bounds disagree"
.endif
.equ LAST_LBA, 131071
.equ BACKUP_TABLE, LAST_LBA - 32
.equ ESP_FIRST, 2048
.equ ESP_LAST, 129023
.equ FAT_FIRST, ESP_FIRST + 32
.equ FAT_SECTORS, 996
.equ DATA_FIRST, FAT_FIRST + 2 * FAT_SECTORS
.equ FAT_CLUSTERS, ESP_LAST - DATA_FIRST + 1
.equ FILE_FIRST, DATA_FIRST + 3
.equ VOLUME_FIRST, ESP_LAST + 1
.equ VOLUME_SLOT_SECTORS, 122
.equ VOLUME_LAST, VOLUME_FIRST + 2 * (VOLUME_SLOT_SECTORS + 1)
.equ VOLUME_FOOTER_LBA, VOLUME_FIRST + 1 + VOLUME_SLOT_SECTORS
.equ VOLUME_FOOTER_FIELDS, 16 + 4 * VOLUME_SLOT_SECTORS
.equ END_CHAIN, 0x0fffffff

image:
    .long 0x32585649, 2, image_end - image, entry - image, DATA_PAGES

entry:
    cld
    test rdi, rdi
    jz .Lio
    test rsi, rsi
    jz .Lio
    test rdx, rdx
    jz .Lio
    mov r12, rsi
    mov [EFI_HANDLE], rdi
    push rdx
    mov edx, ARTIFACT_INPUT
    mov r8d, PAGE
    call read_artifact
    pop rdi
    test rax, rax
    js .Lio
    mov r13d, eax
    mov [KERNEL_HANDLE], rdi
    xor esi, esi
    mov edx, KERNEL_HEADER
    mov r10d, KERNEL_HEADER_BYTES
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    js .Lio
    cmp eax, KERNEL_HEADER_BYTES
    jne .Linvalid
    mov r14d, [KERNEL_HEADER + 8]

    # These artifacts use the fixed EFI wrapper and IVK1 loader ABI.
    cmp r13d, 3 * SECTOR
    jb .Linvalid
    cmp r13d, PAGE
    ja .Linvalid
    test r13d, SECTOR - 1
    jnz .Linvalid
    cmp word ptr [ARTIFACT_INPUT], 0x5a4d
    jne .Linvalid
    cmp dword ptr [ARTIFACT_INPUT + 0x3c], 0x80
    jne .Linvalid
    cmp dword ptr [ARTIFACT_INPUT + 0x80], 0x00004550
    jne .Linvalid
    cmp dword ptr [ARTIFACT_INPUT + 0x84], 0x00028664
    jne .Linvalid
    cmp word ptr [ARTIFACT_INPUT + 0x98], 0x020b
    jne .Linvalid
    cmp word ptr [ARTIFACT_INPUT + 0xdc], 10
    jne .Linvalid
    lea eax, [r13 - 2 * SECTOR]
    cmp [ARTIFACT_INPUT + 0x9c], eax
    jne .Linvalid

    cmp r14d, KERNEL_HEADER_BYTES
    jbe .Linvalid
    cmp r14d, KERNEL_LIMIT
    ja .Linvalid
    cmp dword ptr [KERNEL_HEADER], 0x314b5649
    jne .Linvalid
    cmp dword ptr [KERNEL_HEADER + 4], 1
    jne .Linvalid
    mov eax, [KERNEL_HEADER + 12]
    cmp eax, KERNEL_HEADER_BYTES
    jb .Linvalid
    cmp eax, r14d
    jae .Linvalid

    mov ebx, r13d
    shr ebx, 9
    lea ebp, [r14 + SECTOR - 1]
    shr ebp, 9
    lea eax, [rbx + rbp]
    cmp eax, FILE_SECTORS
    ja .Linvalid

    # GPT CRC covers all 32 table sectors, including the empty tail.
    mov edi, OUTPUT
    xor eax, eax
    mov ecx, OUTPUT_BYTES / 8
    rep stosq
    lea rsi, [rip + gpt_table]
    mov edi, OUTPUT
    call copy_sector
    mov edi, OUTPUT
    mov ecx, 32 * SECTOR
    call checksum
    mov [GPT_TABLE_CRC], eax

    mov r15d, OUTPUT + HEADER_BYTES
    xor eax, eax
    lea rsi, [rip + protective_mbr]
    call emit_sector
    mov eax, 1
    call emit_gpt_header
    mov eax, 2
    lea rsi, [rip + gpt_table]
    call emit_sector

    mov eax, ESP_FIRST
    lea rsi, [rip + boot_sector]
    call emit_sector
    call clear_sector
    mov dword ptr [TEMP], 0x41615252
    mov dword ptr [TEMP + 484], 0x61417272
    lea eax, [rbx + rbp + 5]
    mov [TEMP + 492], eax
    mov ecx, FAT_CLUSTERS + 2
    sub ecx, eax
    mov [TEMP + 488], ecx
    mov dword ptr [TEMP + 508], 0xaa550000
    mov eax, ESP_FIRST + 1
    call emit_temp
    mov eax, ESP_FIRST + 6
    lea rsi, [rip + boot_sector]
    call emit_sector
    mov eax, ESP_FIRST + 7
    call emit_temp

    call clear_sector
    mov dword ptr [TEMP], 0x0ffffff8
    mov dword ptr [TEMP + 4], END_CHAIN
    mov dword ptr [TEMP + 8], END_CHAIN
    mov dword ptr [TEMP + 12], END_CHAIN
    mov dword ptr [TEMP + 16], END_CHAIN
    mov eax, 5
    lea edx, [rbx + 5]
    call fill_chain
    lea edx, [rax + rbp]
    call fill_chain
    mov eax, FAT_FIRST
    call emit_temp
    mov eax, FAT_FIRST + FAT_SECTORS
    call emit_temp

    lea rsi, [rip + root_directory]
    call stage_sector
    lea eax, [rbx + 5]
    mov [TEMP + 64 + 26], ax
    mov [TEMP + 64 + 28], r14d
    mov eax, DATA_FIRST
    call emit_temp
    mov eax, DATA_FIRST + 1
    lea rsi, [rip + efi_directory]
    call emit_sector
    lea rsi, [rip + boot_directory]
    call stage_sector
    mov [TEMP + 64 + 28], r13d
    mov eax, DATA_FIRST + 2
    call emit_temp
    mov eax, FILE_FIRST
    mov esi, ARTIFACT_INPUT
    mov edx, ebx
    call emit_extent
    # EFI bytes are already staged. Reuse the one aligned input page
    # for the kernel, padding the final sector with zeroes before emission.
    xor r11d, r11d
.Lkernel_page:
    mov edi, ARTIFACT_INPUT
    xor eax, eax
    mov ecx, PAGE / 8
    rep stosq
    mov r9d, r14d
    sub r9d, r11d
    mov eax, PAGE
    cmp r9d, eax
    cmova r9d, eax
    mov rdi, [KERNEL_HANDLE]
    mov esi, r11d
    mov edx, ARTIFACT_INPUT
    mov r10d, r9d
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    js .Lio
    cmp eax, r9d
    jne .Linvalid
    test r11d, r11d
    jnz .Lemit_kernel_page
    mov rax, [KERNEL_HEADER]
    cmp rax, [ARTIFACT_INPUT]
    jne .Linvalid
    mov rax, [KERNEL_HEADER + 8]
    cmp rax, [ARTIFACT_INPUT + 8]
    jne .Linvalid
.Lemit_kernel_page:
    mov eax, r11d
    shr eax, 9
    lea eax, [rax + rbx + FILE_FIRST]
    lea edx, [r9 + SECTOR - 1]
    shr edx, 9
    mov esi, ARTIFACT_INPUT
    call emit_extent
    add r11d, r9d
    cmp r11d, r14d
    jb .Lkernel_page

    mov rdi, [KERNEL_HANDLE]
    mov esi, r14d
    mov edx, ARTIFACT_INPUT
    mov r10d, 1
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    js .Lio
    jnz .Linvalid

    # A fresh V5 root has one committed empty generation.
    call clear_sector
    mov edi, TEMP
    mov ecx, SECTOR
    call checksum
    mov [ZERO_SECTOR_CRC], eax
    movabs rax, 0x3530304c53564e49  # INVSL005
    mov [TEMP], rax
    mov eax, VOLUME_FIRST
    call emit_temp
    movabs rax, 0x3530305346564e49  # INVFS005
    mov [TEMP], rax
    mov dword ptr [TEMP + 8], 5
    mov eax, [ZERO_SECTOR_CRC]
    mov [TEMP + 16], eax
    mov dword ptr [TEMP + 20], 2
    mov edi, TEMP
    mov ecx, SECTOR
    call checksum
    mov [V5_HEADER_CRC], eax
    mov eax, VOLUME_FIRST + 1
    call emit_temp
    call clear_sector
    movabs rax, 0x35304d4f43564e49  # INVCOM05
    mov [TEMP], rax
    mov qword ptr [TEMP + 8], 1
    mov eax, [V5_HEADER_CRC]
    mov [TEMP + 16], eax
    mov eax, [ZERO_SECTOR_CRC]
    mov edi, TEMP + 20
    mov ecx, VOLUME_SLOT_SECTORS - 1
    rep stosd
    mov edi, TEMP
    mov ecx, VOLUME_FOOTER_FIELDS
    call checksum
    mov [TEMP + VOLUME_FOOTER_FIELDS], eax
    mov eax, VOLUME_FOOTER_LBA
    call emit_temp

    mov eax, BACKUP_TABLE
    lea rsi, [rip + gpt_table]
    call emit_sector
    mov eax, LAST_LBA
    call emit_gpt_header

    mov r13d, r15d
    sub r13d, OUTPUT
    movabs rax, 0x3130534e49564e49  # INVINS01
    mov [OUTPUT], rax
    mov dword ptr [OUTPUT + 8], 1
    mov dword ptr [OUTPUT + 20], 0
    lea eax, [r13 - HEADER_BYTES]
    xor edx, edx
    mov ecx, RECORD_BYTES
    div ecx
    mov [OUTPUT + 12], eax
    lea ecx, [r13 - HEADER_BYTES]
    mov edi, OUTPUT + HEADER_BYTES
    call checksum
    mov [OUTPUT + 16], eax

    mov rdi, r12
    mov esi, r13d
    mov rdx, [EFI_HANDLE]
    mov eax, SYS_STREAM_BEGIN
    int 0x80
    cmp rax, -30
    je .Llegacy
    cmp rax, -38
    je .Llegacy
    test rax, rax
    jle .Lio
    mov r15, rax
    xor ebp, ebp
.Lstream_next:
    mov ebx, r13d
    sub ebx, ebp
    mov eax, PAGE
    cmp ebx, eax
    cmova ebx, eax
    mov rdi, r15
    lea esi, [OUTPUT + rbp]
    mov edx, ebx
    mov r10d, ebp
    mov eax, SYS_STREAM_APPEND
    int 0x80
    cmp rax, rbx
    jne .Lstream_abort
    add ebp, ebx
    cmp ebp, r13d
    jb .Lstream_next

    mov ebx, COMMIT_LIMIT
.Lstream_commit:
    mov rdi, r15
    mov eax, SYS_STREAM_COMMIT
    int 0x80
    test rax, rax
    jz .Lsuccess
    cmp rax, 1
    jne .Lstream_abort
    dec ebx
    jnz .Lstream_commit
.Lstream_abort:
    mov rdi, r15
    mov eax, SYS_STREAM_ABORT
    int 0x80
    jmp .Lio

.Llegacy:
    # Non-streaming volumes retain the original input and record limits.
    cmp r14d, PAGE
    ja .Linvalid
    lea eax, [rbx + rbp]
    cmp eax, LEGACY_FILE_SECTORS
    ja .Linvalid
    sub rsp, LEGACY_OUTPUT_PAGES * 16
    mov rsi, rsp
    mov rdi, rsp
    mov r8d, OUTPUT
    mov r9d, r13d
    xor edx, edx
.Lslice:
    mov ecx, PAGE
    cmp ecx, r9d
    cmova ecx, r9d
    mov [rdi], r8
    mov [rdi + 8], rcx
    inc edx
    add rdi, 16
    add r8d, PAGE
    sub r9d, ecx
    jnz .Lslice
    mov rdi, r12
    mov eax, SYS_REPLACE_SLICES
    int 0x80
    add rsp, LEGACY_OUTPUT_PAGES * 16
    cmp rax, r13
    jne .Lio
.Lsuccess:
    xor edi, edi
    jmp .Lexit
.Linvalid:
    mov edi, 1
    jmp .Lexit
.Lio:
    mov edi, 2
.Lexit:
    mov eax, SYS_EXIT
    int 0x80
    ud2

# RDI owns the read handle, EDX is the destination, and R8D is its
# page-multiple capacity. Return capacity + 1 for a larger artifact.
read_artifact:
    xor esi, esi
    mov r9d, edx
    mov r10d, PAGE
.Lread_page:
    lea edx, [r9 + rsi]
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    js .Lread_return
    add esi, eax
    cmp rax, PAGE
    jb .Lread_size
    cmp esi, r8d
    jb .Lread_page
    mov edx, TEMP
    mov r10d, 1
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    js .Lread_return
    add esi, eax
.Lread_size:
    mov eax, esi
.Lread_return:
    ret

# EAX is the first cluster, EDX the exclusive end. Return the end in EAX.
fill_chain:
    lea ecx, [rax + 1]
    cmp ecx, edx
    je .Lchain_last
    mov [TEMP + rax * 4], ecx
    inc eax
    jmp fill_chain
.Lchain_last:
    mov dword ptr [TEMP + rax * 4], END_CHAIN
    inc eax
    ret

# Append initialized sectors only. EAX is the first LBA, EDX the count.
emit_extent:
    sub rsp, 8
.Lextent_next:
    mov rdi, rsi
    mov r8d, eax
    xor eax, eax
    mov ecx, SECTOR / 8
    repe scasq
    mov eax, r8d
    jne .Lextent_emit
    add rsi, SECTOR
    jmp .Lextent_advance
.Lextent_emit:
    call emit_sector
.Lextent_advance:
    inc eax
    dec edx
    jnz .Lextent_next
    add rsp, 8
    ret

emit_gpt_header:
    push rax
    lea rsi, [rip + gpt_header]
    call stage_sector
    cmp dword ptr [rsp], 1
    je .Lgpt_checksum
    mov dword ptr [TEMP + 24], LAST_LBA
    mov dword ptr [TEMP + 32], 1
    mov dword ptr [TEMP + 72], BACKUP_TABLE
.Lgpt_checksum:
    mov eax, [GPT_TABLE_CRC]
    mov [TEMP + 88], eax
    mov edi, TEMP
    mov ecx, 92
    call checksum
    mov [TEMP + 16], eax
    pop rax
    jmp emit_temp

clear_sector:
    mov edi, TEMP
    xor eax, eax
    mov ecx, SECTOR / 8
    rep stosq
    ret

emit_temp:
    mov esi, TEMP
emit_sector:
    cmp r15, TEMP - RECORD_BYTES
    ja .Linvalid
    mov [r15], rax
    lea rdi, [r15 + 8]
    mov ecx, SECTOR / 8
    rep movsq
    mov r15, rdi
    ret

stage_sector:
    mov edi, TEMP
copy_sector:
    mov ecx, SECTOR / 8
    rep movsq
    ret

# Reflected IEEE CRC32 for the nonempty span RDI/ECX.
checksum:
    mov eax, -1
.Lcrc_byte:
    xor al, [rdi]
    mov edx, 8
.Lcrc_bit:
    shr eax, 1
    jnc .Lcrc_next
    xor eax, 0xedb88320
.Lcrc_next:
    dec edx
    jnz .Lcrc_bit
    inc rdi
    dec ecx
    jnz .Lcrc_byte
    not eax
    ret

protective_mbr:
    .zero 446
    .byte 0, 0, 2, 0, 0xee, 0xff, 0xff, 0xff
    .long 1, LAST_LBA
    .zero 510 - (. - protective_mbr)
    .short 0xaa55

gpt_header:
    .ascii "EFI PART"
    .long 0x00010000, 92, 0, 0
    .quad 1, LAST_LBA, 34, BACKUP_TABLE - 1
    .long 0x7b01c43f
    .short 0x1338, 0x598b
    .byte 0x83, 0x49, 0x31, 0xd8, 0x36, 0x40, 0x1c, 0x61
    .quad 2
    .long 128, 128, 0
    .zero SECTOR - (. - gpt_header)

gpt_table:
    .long 0xc12a7328
    .short 0xf81f, 0x11d2
    .byte 0xba, 0x4b, 0x00, 0xa0, 0xc9, 0x3e, 0xc9, 0x3b
    .long 0x2691c69e
    .short 0x0d8b, 0x5edc
    .byte 0xbc, 0x86, 0x9a, 0x2b, 0xcf, 0x45, 0x84, 0xbd
    .quad ESP_FIRST, ESP_LAST, 0
    .short 69, 70, 73, 32, 83, 121, 115, 116, 101, 109  # EFI System
    .zero 128 - (. - gpt_table)
    .long 0x0963b5e0
    .short 0x23fa, 0x56e5
    .byte 0xaa, 0xe2, 0xfc, 0x1f, 0xdf, 0x5c, 0x0b, 0xc9
    .long 0x0e6c396d
    .short 0xb12d, 0x52f0
    .byte 0x81, 0xd6, 0x9b, 0xb1, 0xa5, 0xe5, 0xe5, 0x9b
    .quad VOLUME_FIRST, VOLUME_LAST, 0
    .short 73, 110, 118, 97, 114, 105, 97, 110, 116, 32, 86, 111, 108, 117, 109, 101
    .zero SECTOR - (. - gpt_table)

boot_sector:
    .byte 0xeb, 0x58, 0x90
    .ascii "INVARNT "
    .short SECTOR
    .byte 1
    .short 32
    .byte 2
    .short 0, 0
    .byte 0xf8
    .short 0, 63, 255
    .long ESP_FIRST, ESP_LAST - ESP_FIRST + 1, FAT_SECTORS
    .short 0, 0
    .long 2
    .short 1, 6
    .zero 64 - (. - boot_sector)
    .byte 0x80, 0, 0x29
    .long 0x494e5601
    .ascii "INVARIANT  FAT32   "
    .byte 0xeb, 0xfe
    .zero SECTOR - 2 - (. - boot_sector)
    .short 0xaa55

.macro fat_entry name, attributes, cluster=0
    .ascii "\name"
    .byte \attributes, 0, 0
    .short 0, 0x21, 0x21, 0, 0, 0x21, \cluster
    .long 0
.endm
root_directory:
    fat_entry "INVARIANT  ", 0x08
    fat_entry "EFI        ", 0x10, 3
    fat_entry "KERNEL  BIN", 0x20
    .zero SECTOR - (. - root_directory)
efi_directory:
    fat_entry ".          ", 0x10, 3
    fat_entry "..         ", 0x10
    fat_entry "BOOT       ", 0x10, 4
    .zero SECTOR - (. - efi_directory)
boot_directory:
    fat_entry ".          ", 0x10, 4
    fat_entry "..         ", 0x10, 3
    fat_entry "BOOTX64 EFI", 0x20, 5
    .zero SECTOR - (. - boot_directory)
.purgem fat_entry
image_end:
