.intel_syntax noprefix
.text

.equ KL_PAGE, 4096
.equ KL_MAX, 65536
.equ KL_OLD_OBJECT_MAX, 2048
.equ KL_OBJECT_HEADER, 28
.equ KL_IMAGE_HEADER, 16
.equ KL_SYMBOL_LIMIT, 16
.equ KL_FIX_LIMIT, 256
.equ KL_NO_ENTRY, 0xffffffff
.equ KL_INPUT, 0x40004000
.equ KL_OUTPUT, 0x40005000
.equ KL_META, 0x40006000
.equ KL_FIRST, KL_META
.equ KL_SECOND, KL_META + 64
.equ KL_DESTINATION, KL_META + 128
.equ KL_TOKEN, KL_META + 136
.equ KL_SIZE, KL_META + 144
.equ KL_ERROR, KL_META + 148
.equ KL_FIRST_SYMBOLS, 0x40007000
.equ KL_SECOND_SYMBOLS, KL_FIRST_SYMBOLS + 2048
.equ KL_FIRST_FIXUPS, 0x40008000
.equ KL_SECOND_FIXUPS, KL_FIRST_FIXUPS + 2048
.equ KL_DATA_PAGES, 5
.equ M_HANDLE, 0
.equ M_CODELEN, 8
.equ M_EXPORTS, 12
.equ M_IMPORTS, 16
.equ M_SYMBOLS, 20
.equ M_FIX_COUNT, 24
.equ M_FILESZ, 28
.equ M_IMAGE_BASE, 32
.equ M_SYM_BASE, 36
.equ M_FIX_BASE, 40
.equ S_LENGTH, 64
.equ S_VALUE, 68
.equ S_BYTES, 72
.equ NL_REGISTER_COUNT, 68

image:
    .long 0x32585649, 2, image_end - image, entry - image, KL_DATA_PAGES

entry:
    cld
    mov dword ptr [KL_ERROR], 1
    test rdi, rdi
    jz .Lio
    test rsi, rsi
    jz .Lio
    test rdx, rdx
    jz .Lio
    mov [KL_FIRST + M_HANDLE], rdi
    mov [KL_SECOND + M_HANDLE], rdx
    mov [KL_DESTINATION], rsi
    mov qword ptr [KL_TOKEN], 0
    mov dword ptr [KL_FIRST + M_SYM_BASE], KL_FIRST_SYMBOLS
    mov dword ptr [KL_SECOND + M_SYM_BASE], KL_SECOND_SYMBOLS
    mov dword ptr [KL_FIRST + M_FIX_BASE], KL_FIRST_FIXUPS
    mov dword ptr [KL_SECOND + M_FIX_BASE], KL_SECOND_FIXUPS
    mov dword ptr [KL_FIRST + M_IMAGE_BASE], 0

    mov r12d, KL_FIRST
    call kl_parse
    jc .Lexit
    mov r12d, KL_SECOND
    call kl_parse
    jc .Lexit
    mov eax, [KL_FIRST + M_CODELEN]
    mov [KL_SECOND + M_IMAGE_BASE], eax
    add eax, [KL_SECOND + M_CODELEN]
    cmp eax, KL_MAX
    ja .Lexit
    mov [KL_SIZE], eax

    mov r13d, KL_FIRST
    call kl_resolve
    jc .Lexit
    xchg r12, r13
    call kl_resolve
    jc .Lexit

    mov rdi, [KL_DESTINATION]
    mov esi, [KL_SIZE]
    mov rdx, [KL_FIRST + M_HANDLE]
    mov eax, 45  # V6 begin
    int 0x80
    cmp rax, -30
    je .Llegacy
    cmp rax, -38
    je .Llegacy
    test rax, rax
    jle .Lio
    mov [KL_TOKEN], rax
    jmp .Lemit_start
.Llegacy:
    cmp dword ptr [KL_FIRST + M_FILESZ], KL_OLD_OBJECT_MAX
    ja .Lexit
    cmp dword ptr [KL_SECOND + M_FILESZ], KL_OLD_OBJECT_MAX
    ja .Lexit
    cmp dword ptr [KL_SIZE], KL_PAGE
    ja .Lexit
.Lemit_start:
    xor r14d, r14d
.Lemit_next:
    mov r15d, [KL_SIZE]
    sub r15d, r14d
    mov eax, KL_PAGE
    cmp r15d, eax
    cmova r15d, eax
    call kl_fill_output
    jc .Lio
    call kl_patch_page
    test r14d, r14d
    jnz .Lemit_store
    mov eax, [KL_SIZE]
    mov [KL_OUTPUT + 8], eax
    mov dword ptr [KL_OUTPUT + 12], KL_IMAGE_HEADER
.Lemit_store:
    mov rdi, [KL_TOKEN]
    test rdi, rdi
    jz .Lemit_legacy
    mov esi, KL_OUTPUT
    mov edx, r15d
    mov r10d, r14d
    mov eax, 46  # V6 append
    int 0x80
    cmp rax, r15
    jne .Lio
    add r14d, r15d
    cmp r14d, [KL_SIZE]
    jb .Lemit_next
    mov ebx, KL_PAGE
.Lcommit_next:
    mov rdi, [KL_TOKEN]
    mov eax, 47  # V6 commit step
    int 0x80
    test rax, rax
    jz .Lsuccess
    cmp rax, 1
    jne .Lio
    dec ebx
    jnz .Lcommit_next
    jmp .Lio
.Lemit_legacy:
    mov rdi, [KL_DESTINATION]
    mov esi, KL_OUTPUT
    mov edx, r15d
    mov eax, 17
    int 0x80
    cmp rax, r15
    jne .Lio
.Lsuccess:
    mov dword ptr [KL_ERROR], 0
    jmp .Lexit
.Lio:
    mov dword ptr [KL_ERROR], 2
    mov rdi, [KL_TOKEN]
    test rdi, rdi
    jz .Lexit
    mov eax, 48  # V6 abort
    int 0x80
.Lexit:
    mov edi, [KL_ERROR]
    mov eax, 1
    int 0x80
    ud2

# Read exactly R10 bytes at EBX into the input page. Advance EBX on success.
kl_read_field:
    cmp ebx, KL_MAX
    ja .Lfield_invalid
    mov eax, KL_MAX
    sub eax, ebx
    cmp r10d, eax
    ja .Lfield_invalid
    call kl_probe
    cmp rax, r10
    jne .Lfield_mismatch
    add ebx, r10d
    clc
    ret
.Lfield_mismatch:
    test rax, rax
    jns .Lfield_invalid
    cmp rax, -22
    je .Lfield_invalid
    mov dword ptr [KL_ERROR], 2
.Lfield_invalid:
    stc
    ret

kl_probe:
    mov rdi, [r12 + M_HANDLE]
    mov esi, ebx
    mov edx, KL_INPUT
    mov eax, 13
    int 0x80
    ret

# Copy names and relocation records into bounded private tables. The
# mixed code/data body is never retained in full.
kl_parse:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    xor ebx, ebx
    mov r10d, KL_OBJECT_HEADER
    call kl_read_field
    jc .Lparse_done
    cmp dword ptr [KL_INPUT], 0x4f4b5649  # IVKO
    jne .Lparse_bad
    cmp dword ptr [KL_INPUT + 4], 1
    jne .Lparse_bad
    mov r15d, [KL_INPUT + 8]
    test r15d, r15d
    jz .Lparse_bad
    cmp r15d, KL_MAX - KL_OBJECT_HEADER
    ja .Lparse_bad
    mov [r12 + M_CODELEN], r15d
    mov eax, [KL_INPUT + 16]
    mov edx, [KL_INPUT + 20]
    cmp eax, KL_SYMBOL_LIMIT
    ja .Lparse_bad
    cmp edx, KL_SYMBOL_LIMIT
    ja .Lparse_bad
    mov [r12 + M_EXPORTS], eax
    mov [r12 + M_IMPORTS], edx
    add eax, edx
    cmp eax, KL_SYMBOL_LIMIT
    ja .Lparse_bad
    mov [r12 + M_SYMBOLS], eax
    mov eax, [KL_INPUT + 24]
    cmp eax, KL_FIX_LIMIT
    ja .Lparse_bad
    mov [r12 + M_FIX_COUNT], eax

    xor ebp, ebp
    cmp r12d, KL_FIRST
    jne .Lparse_entryless
    mov ebp, KL_IMAGE_HEADER
    cmp r15d, ebp
    jbe .Lparse_bad
    cmp [KL_INPUT + 12], ebp
    jne .Lparse_bad
    mov r10d, KL_IMAGE_HEADER
    call kl_read_field
    jc .Lparse_done
    sub ebx, KL_IMAGE_HEADER
    cmp dword ptr [KL_INPUT], 0x314b5649  # IVK1
    jne .Lparse_bad
    cmp dword ptr [KL_INPUT + 4], 1
    jne .Lparse_bad
    cmp qword ptr [KL_INPUT + 8], 0
    jne .Lparse_bad
    jmp .Lparse_symbol_start
.Lparse_entryless:
    cmp dword ptr [KL_INPUT + 12], KL_NO_ENTRY
    jne .Lparse_bad

.Lparse_symbol_start:
    add ebx, r15d
    mov r13d, [r12 + M_SYM_BASE]
    xor r15d, r15d
.Lparse_symbol:
    cmp r15d, [r12 + M_SYMBOLS]
    je .Lparse_fixups_start
    cmp r15d, [r12 + M_EXPORTS]
    jae .Lparse_import
    mov r10d, 5
    call kl_read_field
    jc .Lparse_done
    mov eax, [KL_INPUT]
    cmp eax, ebp
    jb .Lparse_bad
    cmp eax, [r12 + M_CODELEN]
    jae .Lparse_bad
    mov [r13 + S_VALUE], eax
    movzx r10d, byte ptr [KL_INPUT + 4]
    jmp .Lparse_name
.Lparse_import:
    mov r10d, 1
    call kl_read_field
    jc .Lparse_done
    movzx r10d, byte ptr [KL_INPUT]
.Lparse_name:
    lea eax, [r10 - 1]
    cmp eax, 62
    ja .Lparse_bad
    mov [r13 + S_LENGTH], r10d
    call kl_read_field
    jc .Lparse_done
    mov edi, KL_INPUT
    lea r14d, [rdi + r10]
    mov ecx, r10d
    call nl_symbol
    jc .Lparse_done
    mov esi, KL_INPUT
    mov rdi, r13
    mov ecx, [r13 + S_LENGTH]
    rep movsb
    add r13, S_BYTES
    inc r15d
    jmp .Lparse_symbol

.Lparse_fixups_start:
    mov r13d, [r12 + M_FIX_BASE]
    mov ebp, 1
    mov r15d, [r12 + M_FIX_COUNT]
.Lparse_fixup:
    test r15d, r15d
    jz .Lparse_eof
    mov r10d, 8
    call kl_read_field
    jc .Lparse_done
    mov eax, [KL_INPUT]
    cmp eax, ebp
    jb .Lparse_bad
    mov ecx, [r12 + M_CODELEN]
    lea rdx, [rax + 4]
    cmp rdx, rcx
    ja .Lparse_bad
    mov edx, [KL_INPUT + 4]
    cmp edx, [r12 + M_IMPORTS]
    jae .Lparse_bad
    mov [r13], eax
    mov [r13 + 4], edx
    lea ebp, [rax + 5]
    push rbx
    lea ebx, [rax + KL_OBJECT_HEADER - 1]
    mov r10d, 5
    call kl_read_field
    pop rbx
    jc .Lparse_done
    cmp byte ptr [KL_INPUT], 0xe8
    jne .Lparse_bad
    cmp dword ptr [KL_INPUT + 1], 0
    jne .Lparse_bad
    add r13, 8
    dec r15d
    jmp .Lparse_fixup
.Lparse_eof:
    mov r10d, 1
    call kl_probe
    test rax, rax
    jnz .Lfield_mismatch_parse
    mov [r12 + M_FILESZ], ebx
    clc
    jmp .Lparse_done
.Lfield_mismatch_parse:
    test rax, rax
    jns .Lparse_bad
    cmp rax, -22
    je .Lparse_bad
    mov dword ptr [KL_ERROR], 2
.Lparse_bad:
    stc
.Lparse_done:
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# R12 current module, R13 peer. Resolve imports and replace the fixup
# records with final global offsets and displacements.
kl_resolve:
    push rbx
    push rbp
    push r14
    push r15
    mov ebx, [r12 + M_SYM_BASE]
    imul r14d, [r12 + M_SYMBOLS], S_BYTES
    add r14d, ebx
    imul r15d, [r13 + M_EXPORTS], S_BYTES
    add r15d, [r13 + M_SYM_BASE]
    xor ebp, ebp
.Lresolve_symbol:
    cmp rbx, r14
    je .Lresolve_fixups
    mov edi, [r12 + M_SYM_BASE]
    mov rcx, r14
    mov rsi, rbx
    mov edx, [rbx + S_LENGTH]
    call kl_find
    cmp rax, rbx
    jne .Lresolve_bad
    mov edi, [r13 + M_SYM_BASE]
    mov rcx, r15
    mov rsi, rbx
    mov edx, [rbx + S_LENGTH]
    call kl_find
    cmp ebp, [r12 + M_EXPORTS]
    jae .Lresolve_import
    test rax, rax
    jnz .Lresolve_bad
    jmp .Lresolve_advance
.Lresolve_import:
    test rax, rax
    jz .Lresolve_bad
    mov eax, [rax + S_VALUE]
    add eax, [r13 + M_IMAGE_BASE]
    mov [rbx + S_VALUE], eax
.Lresolve_advance:
    add rbx, S_BYTES
    inc ebp
    jmp .Lresolve_symbol

.Lresolve_fixups:
    mov ebx, [r12 + M_FIX_BASE]
    mov ecx, [r12 + M_FIX_COUNT]
.Lresolve_fix:
    test ecx, ecx
    jz .Lresolve_ok
    mov eax, [rbx]
    add eax, [r12 + M_IMAGE_BASE]
    mov edx, [rbx + 4]
    add edx, [r12 + M_EXPORTS]
    imul edx, S_BYTES
    add edx, [r12 + M_SYM_BASE]
    mov edx, [rdx + S_VALUE]
    sub edx, eax
    sub edx, 4
    mov [rbx], eax
    mov [rbx + 4], edx
    add rbx, 8
    dec ecx
    jmp .Lresolve_fix
.Lresolve_bad:
    stc
    jmp .Lresolve_done
.Lresolve_ok:
    clc
.Lresolve_done:
    pop r15
    pop r14
    pop rbp
    pop rbx
    ret

# Search checked fixed-length symbol records RDI..RCX for RSI/EDX.
kl_find:
    mov r8, rdi
    mov r9, rcx
    mov r10, rsi
.Lfind_record:
    cmp r8, r9
    jae .Lfind_none
    cmp edx, [r8 + S_LENGTH]
    jne .Lfind_next
    mov rdi, r8
    mov rsi, r10
    mov ecx, edx
    repe cmpsb
    je .Lfind_hit
.Lfind_next:
    add r8, S_BYTES
    jmp .Lfind_record
.Lfind_hit:
    mov rax, r8
    ret
.Lfind_none:
    xor eax, eax
    ret

# Fill output from the logical concatenation of the two code spans.
# R14 is the output byte offset and R15 is the length of this page.
kl_fill_output:
    push rbx
    push rbp
    push r12
    push r13
    mov r13d, r14d
    mov ebx, r15d
    mov ebp, KL_OUTPUT
.Lfill_read:
    mov esi, r13d
    mov r12d, KL_FIRST
    cmp esi, [KL_FIRST + M_CODELEN]
    jb .Lfill_pick
    sub esi, [KL_FIRST + M_CODELEN]
    mov r12d, KL_SECOND
.Lfill_pick:
    mov r10d, [r12 + M_CODELEN]
    sub r10d, esi
    cmp r10d, ebx
    cmova r10d, ebx
    add esi, KL_OBJECT_HEADER
    mov rdi, [r12 + M_HANDLE]
    mov edx, ebp
    mov eax, 13
    int 0x80
    cmp rax, r10
    jne .Lfill_bad
    add ebp, eax
    add r13d, eax
    sub ebx, eax
    jnz .Lfill_read
    clc
    jmp .Lfill_done
.Lfill_bad:
    stc
.Lfill_done:
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

# Apply just the bytes overlapping this output page. A fixup straddling
# a seam is applied in both slices without crossing a user page.
kl_patch_page:
    mov edi, KL_FIRST_FIXUPS
    mov esi, [KL_FIRST + M_FIX_COUNT]
    call kl_patch_records
    mov edi, KL_SECOND_FIXUPS
    mov esi, [KL_SECOND + M_FIX_COUNT]
kl_patch_records:
    test esi, esi
    jz .Lpatch_done
    lea r8d, [r14 + r15]
.Lpatch_record:
    mov r10d, [rdi]
    cmp r10d, r8d
    jae .Lpatch_done
    lea eax, [r10 + 4]
    cmp eax, r14d
    jbe .Lpatch_advance
    mov edx, [rdi + 4]
    mov ecx, 4
.Lpatch_byte:
    cmp r10d, r8d
    jae .Lpatch_done
    mov eax, r10d
    sub eax, r14d
    jb .Lpatch_next_byte
    mov [KL_OUTPUT + rax], dl
.Lpatch_next_byte:
    shr edx, 8
    inc r10d
    dec ecx
    jnz .Lpatch_byte
.Lpatch_advance:
    add rdi, 8
    dec esi
    jnz .Lpatch_record
.Lpatch_done:
    ret

# Validate a counted ASCII symbol and return the next record address.
# RDI symbol, ECX length, R14 checked end of the object.
nl_symbol:
    lea rax, [rcx - 1]
    cmp rax, 62
    ja .Lsymbol_bad
    lea r11, [rdi + rcx]
    cmp r11, r14
    ja .Lsymbol_bad

    mov rsi, rdi
    mov al, [rsi]
    cmp al, '_'
    je .Lsymbol_advance
    or al, 32
    sub al, 'a'
    cmp al, 25
    ja .Lsymbol_bad
.Lsymbol_advance:
    inc rsi
    cmp rsi, r11
    je .Lsymbol_reserved
    mov al, [rsi]
    cmp al, '_'
    je .Lsymbol_advance
    sub al, '0'
    cmp al, 9
    jbe .Lsymbol_advance
    add al, '0'
    or al, 32
    sub al, 'a'
    cmp al, 25
    jbe .Lsymbol_advance
    jmp .Lsymbol_bad

.Lsymbol_reserved:
    cmp ecx, 4
    ja .Lsymbol_ok
    xor eax, eax
.Lsymbol_key:
    shl eax, 8
    mov al, [rdi + rcx - 1]
    or al, 32
    dec ecx
    jnz .Lsymbol_key
    lea rdi, [rip + nl_registers]
    mov ecx, NL_REGISTER_COUNT
    repne scasd
    je .Lsymbol_bad
.Lsymbol_ok:
    mov rax, r11
    clc
    ret
.Lsymbol_bad:
    stc
    ret

nl_registers:
    .ascii "eax\0ecx\0edx\0ebx\0esp\0ebp\0esi\0edi\0"
    .ascii "r8d\0r9d\0r10dr11dr12dr13dr14dr15d"
    .ascii "rax\0rcx\0rdx\0rbx\0rsp\0rbp\0rsi\0rdi\0"
    .ascii "r8\0\0r9\0\0r10\0r11\0r12\0r13\0r14\0r15\0"
    .ascii "ax\0\0cx\0\0dx\0\0bx\0\0sp\0\0bp\0\0si\0\0di\0\0"
    .ascii "r8w\0r9w\0r10wr11wr12wr13wr14wr15w"
    .ascii "al\0\0cl\0\0dl\0\0bl\0\0spl\0bpl\0sil\0dil\0"
    .ascii "r8b\0r9b\0r10br11br12br13br14br15b"
    .ascii "ah\0\0ch\0\0dh\0\0bh\0\0"
nl_registers_end:
.if (nl_registers_end - nl_registers) != NL_REGISTER_COUNT * 4
    .error "native linker register table size mismatch"
.endif

image_end:
