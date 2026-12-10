.intel_syntax noprefix
.text

.equ PE_PAGE, 4096
.equ PE_PAGES, 4
.equ PE_FILE_ALIGNMENT, 512
.equ PE_BUFFER, 0x40004000
.equ PE_BUFFER_BYTES, PE_PAGES * PE_PAGE
.equ PE_PAYLOAD_MAX, PE_BUFFER_BYTES - 2 * PE_FILE_ALIGNMENT

image:
    .long 0x32585649, 2, image_end - image, entry - image, PE_PAGES

pe_header:
    .ascii "MZ"
    .zero 0x3c - (. - pe_header)
    .long 0x80
    .zero 0x80 - (. - pe_header)
    .ascii "PE\0\0"
    .short 0x8664, 2
    .long 0, 0, 0
    .short 240, 0x22
pe_optional:
    .short 0x20b, 0
.equ pe_code_size, . - pe_header
    .long 0, PE_FILE_ALIGNMENT, 0
    .long PE_PAGE, PE_PAGE
    .quad 0x400000
    .long PE_PAGE, PE_FILE_ALIGNMENT
    .zero 56 - (. - pe_optional)
.equ pe_image_size, . - pe_header
    .long 0, PE_FILE_ALIGNMENT, 0
    .short 10, 0x0140
    .quad 0, 0, 0, 0
    .long 0, 16
    .zero 5 * 8
.equ pe_reloc_directory_rva, . - pe_header
    .long 0, 12
    .zero 240 - (. - pe_optional)

    .ascii ".text\0\0\0"
.equ pe_text_virtual_size, . - pe_header
    .long 0, PE_PAGE
.equ pe_text_raw_size, . - pe_header
    .long 0, PE_FILE_ALIGNMENT
    .long 0, 0, 0, 0x60000020
    .ascii ".reloc\0\0"
    .long 12
.equ pe_reloc_rva, . - pe_header
    .long 0, PE_FILE_ALIGNMENT
.equ pe_reloc_file_offset, . - pe_header
    .long 0, 0, 0, 0, 0x42000040
    .zero PE_FILE_ALIGNMENT - (. - pe_header)

entry:
    cld
    test rdi, rdi
    jz .Lio
    test rsi, rsi
    jz .Lio
    mov r12, rdi
    mov r13, rsi
    mov edi, PE_BUFFER
    xor eax, eax
    mov ecx, PE_BUFFER_BYTES / 8
    rep stosq
    xor r14d, r14d

.Lread_page:
    lea edx, [r14 + PE_BUFFER + PE_FILE_ALIGNMENT]
    mov r15d, edx
    and r15d, PE_PAGE - 1
    neg r15d
    add r15d, PE_PAGE
    mov eax, PE_PAYLOAD_MAX
    sub eax, r14d
    cmp r15d, eax
    cmova r15d, eax
    mov rdi, r12
    mov esi, r14d
    mov r10d, r15d
    mov eax, 13
    int 0x80
    cmp rax, r15
    ja .Lio
    add r14d, eax
    cmp eax, r15d
    jb .Lbuild
    cmp r14d, PE_PAYLOAD_MAX
    jb .Lread_page

    # A one-byte EOF probe after a full payload uses the header area.
    mov rdi, r12
    mov esi, r14d
    mov edx, PE_BUFFER
    mov r10d, 1
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lio
    jnz .Linvalid

.Lbuild:
    test r14d, r14d
    jz .Linvalid
    mov edi, PE_BUFFER
    lea rsi, [rip + pe_header]
    mov ecx, PE_FILE_ALIGNMENT / 8
    rep movsq

    lea r8d, [r14 + PE_FILE_ALIGNMENT - 1]
    and r8d, -PE_FILE_ALIGNMENT
    lea r9d, [r14 + 2 * PE_PAGE - 1]
    and r9d, -PE_PAGE
    lea eax, [r9 + PE_PAGE]
    mov [PE_BUFFER + pe_image_size], eax
    mov [PE_BUFFER + pe_code_size], r8d
    mov [PE_BUFFER + pe_reloc_directory_rva], r9d
    mov [PE_BUFFER + pe_text_virtual_size], r14d
    mov [PE_BUFFER + pe_text_raw_size], r8d
    mov [PE_BUFFER + pe_reloc_rva], r9d
    lea eax, [r8 + PE_FILE_ALIGNMENT]
    mov [PE_BUFFER + pe_reloc_file_offset], eax
    mov dword ptr [rax + PE_BUFFER], PE_PAGE
    mov dword ptr [rax + PE_BUFFER + 4], 12
    lea ebx, [rax + PE_FILE_ALIGNMENT]

    # Build page-contained {address, length} pairs on the private stack.
    sub rsp, PE_PAGES * 16
    mov rsi, rsp
    mov rdi, rsp
    mov r8d, PE_BUFFER
    mov r9d, ebx
    xor edx, edx
.Lslice:
    mov ecx, PE_PAGE
    cmp ecx, r9d
    cmova ecx, r9d
    mov [rdi], r8
    mov [rdi + 8], rcx
    inc edx
    add rdi, 16
    add r8d, PE_PAGE
    sub r9d, ecx
    jnz .Lslice

    mov rdi, r13
    mov eax, 43
    int 0x80
    add rsp, PE_PAGES * 16
    cmp rax, rbx
    jne .Lio
    xor edi, edi
    jmp .Lexit
.Linvalid:
    mov edi, 1
    jmp .Lexit
.Lio:
    mov edi, 2
.Lexit:
    mov eax, 1
    int 0x80
    ud2

image_end:
