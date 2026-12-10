.intel_syntax noprefix
.text

.equ KL_PAGE, 4096
.equ KL_MAX, 65536
.equ KL_OLD_OBJECT_MAX, 2048
.equ KL_OBJECT_HEADER, 28
.equ KL_IMAGE_HEADER, 16
.equ KL_V1_SYMBOL_LIMIT, 16
.equ KL_V2_SYMBOL_LIMIT, 28
.equ KL_CALL32, 0
.equ KL_DIFF32, 1
.equ KL_LEA32, 2
.equ KL_JMP32, 3
.equ KL_JCC32, 4
.equ KL_LEFT_IMPORT, 1
.equ KL_RIGHT_IMPORT, 2
.equ KL_IMPORT_FLAGS, KL_LEFT_IMPORT | KL_RIGHT_IMPORT
# S_VALUE carries this bit for V2 header or payload-end exports.
.equ KL_BOUNDARY, 0x80000000
.equ KL_FIX_LIMIT, 256
.equ KL_NO_ENTRY, 0xffffffff
.equ KL_INPUT, 0x40004000
.equ KL_OUTPUT, 0x40005000
.equ KL_META, 0x40006000
.equ KL_FIRST, KL_META
.equ KL_MODULE_BYTES, 64
.equ KL_MODULE_LIMIT, 6
.equ KL_SECOND, KL_FIRST + KL_MODULE_BYTES
.equ KL_SCALARS, KL_FIRST + KL_MODULE_LIMIT * KL_MODULE_BYTES
.equ KL_DESTINATION, KL_SCALARS
.equ KL_TOKEN, KL_SCALARS + 8
.equ KL_SIZE, KL_SCALARS + 16
.equ KL_ERROR, KL_SCALARS + 20
.equ KL_MODULE_COUNT, KL_SCALARS + 24
.equ KL_BUNDLED, KL_SCALARS + 28
.equ KL_READER, KL_SCALARS + 32
.equ KL_TABLES, 0x40007000
.equ KL_DATA_PAGES, 3 + KL_MODULE_LIMIT
.equ KL_BUNDLE_HEADER, 16
.equ KL_BUNDLE_RECORD, 8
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
.equ M_FILE_START, 44
.equ M_EXTENT_SIZE, 48
.equ M_VERSION, 52
.equ S_LENGTH, 64
.equ S_VALUE, 68
.equ S_BYTES, 72
.equ NL_REGISTER_COUNT, 68
.if KL_V2_SYMBOL_LIMIT * S_BYTES > 2048 || KL_FIX_LIMIT * 8 > 2048
    .error "IVKO metadata exceeds its private module page"
.endif
.if KL_READER + KL_MODULE_BYTES > KL_TABLES || KL_DATA_PAGES > 9
    .error "IVKO bundle exceeds the volume task's private pages"
.endif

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
    mov [KL_READER + M_HANDLE], rdx
    mov [KL_DESTINATION], rsi
    mov qword ptr [KL_TOKEN], 0
    mov dword ptr [KL_MODULE_COUNT], 2
    mov dword ptr [KL_SIZE], 0
    mov dword ptr [KL_BUNDLED], 0
    call kl_second_input
    jc .Lexit

    xor r14d, r14d
    mov r12d, KL_FIRST
.Lparse_module:
    mov eax, r14d
    shl eax, 12
    add eax, KL_TABLES
    mov [r12 + M_SYM_BASE], eax
    add eax, 2048
    mov [r12 + M_FIX_BASE], eax
    mov eax, [KL_SIZE]
    mov [r12 + M_IMAGE_BASE], eax
    call kl_parse
    jc .Lexit
    mov eax, [KL_SIZE]
    add eax, [r12 + M_CODELEN]
    cmp eax, KL_MAX
    ja .Lexit
    mov [KL_SIZE], eax
    add r12d, KL_MODULE_BYTES
    inc r14d
    cmp r14d, [KL_MODULE_COUNT]
    jb .Lparse_module

    mov r12d, KL_FIRST
    mov r13d, [KL_MODULE_COUNT]
.Lresolve_module:
    call kl_resolve
    jc .Lexit
    add r12d, KL_MODULE_BYTES
    dec r13d
    jnz .Lresolve_module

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
    cmp dword ptr [KL_BUNDLED], 0
    jne .Lexit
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

# The second handle can hold a single IVKO or the checked IVKB envelope.
# Keep the envelope reader separate from its bounded member records.
kl_second_input:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov r12d, KL_READER
    xor ebx, ebx
    mov r10d, 4
    call kl_read_field
    jc .Lbundle_done
    cmp dword ptr [KL_INPUT], 0x4f4b5649  # IVKO
    je .Lbundle_ok
    cmp dword ptr [KL_INPUT], 0x424b5649  # IVKB
    jne .Lbundle_bad
    xor ebx, ebx
    mov r10d, KL_BUNDLE_HEADER
    call kl_read_field
    jc .Lbundle_done
    cmp dword ptr [KL_INPUT + 4], 1
    jne .Lbundle_bad
    mov r15d, [KL_INPUT + 8]
    lea eax, [r15 - 1]
    cmp eax, KL_MODULE_LIMIT - 2
    ja .Lbundle_bad
    mov r14d, [KL_INPUT + 12]
    cmp r14d, KL_MAX
    ja .Lbundle_bad
    lea ebp, [r15 * KL_BUNDLE_RECORD + KL_BUNDLE_HEADER]
    cmp ebp, r14d
    ja .Lbundle_bad
    mov ebx, r14d
    mov r10d, 1
    call kl_probe
    test rax, rax
    jnz .Lbundle_probe_error
    lea eax, [r15 + 1]
    mov [KL_MODULE_COUNT], eax
    mov dword ptr [KL_BUNDLED], 1

    mov ebx, KL_BUNDLE_HEADER
    mov r13d, KL_SECOND
.Lbundle_member:
    mov r10d, KL_BUNDLE_RECORD
    call kl_read_field
    jc .Lbundle_done
    cmp [KL_INPUT], ebp
    jne .Lbundle_bad
    mov edx, [KL_INPUT + 4]
    cmp edx, KL_OBJECT_HEADER
    jbe .Lbundle_bad
    mov eax, r14d
    sub eax, ebp
    cmp edx, eax
    ja .Lbundle_bad
    mov [r13 + M_FILE_START], ebp
    mov [r13 + M_EXTENT_SIZE], edx
    mov rax, [r12 + M_HANDLE]
    mov [r13 + M_HANDLE], rax
    add ebp, edx
    add r13d, KL_MODULE_BYTES
    dec r15d
    jnz .Lbundle_member
    cmp ebp, r14d
    jne .Lbundle_bad
.Lbundle_ok:
    clc
    jmp .Lbundle_done
.Lbundle_probe_error:
    test rax, rax
    jns .Lbundle_bad
    cmp rax, -22
    je .Lbundle_bad
    mov dword ptr [KL_ERROR], 2
.Lbundle_bad:
    stc
.Lbundle_done:
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

# Read exactly R10 bytes at EBX into the input page. Advance EBX on success.
kl_read_field:
    mov eax, [r12 + M_EXTENT_SIZE]
    mov edx, KL_MAX
    test eax, eax
    cmovz eax, edx
    cmp ebx, eax
    ja .Lfield_invalid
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
    add esi, [r12 + M_FILE_START]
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
    mov eax, [KL_INPUT + 4]
    lea edx, [rax - 1]
    cmp edx, 1
    ja .Lparse_bad
    mov [r12 + M_VERSION], eax
    mov r15d, [KL_INPUT + 8]
    test r15d, r15d
    jz .Lparse_bad
    cmp r15d, KL_MAX - KL_OBJECT_HEADER
    ja .Lparse_bad
    mov [r12 + M_CODELEN], r15d
    mov eax, [KL_INPUT + 16]
    mov edx, [KL_INPUT + 20]
    mov ecx, KL_V1_SYMBOL_LIMIT
    mov edi, KL_V2_SYMBOL_LIMIT
    cmp dword ptr [r12 + M_VERSION], 2
    cmove ecx, edi
    cmp eax, ecx
    ja .Lparse_bad
    cmp edx, ecx
    ja .Lparse_bad
    mov [r12 + M_EXPORTS], eax
    mov [r12 + M_IMPORTS], edx
    add eax, edx
    cmp eax, ecx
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
    jae .Lparse_export_span
    test eax, eax
    jnz .Lparse_bad
    jmp .Lparse_export_boundary
.Lparse_export_span:
    cmp eax, [r12 + M_CODELEN]
    ja .Lparse_bad
    jne .Lparse_export_store
.Lparse_export_boundary:
    cmp dword ptr [r12 + M_VERSION], 2
    jne .Lparse_bad
    or eax, KL_BOUNDARY
.Lparse_export_store:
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
    # EBP tracks the end of the preceding footprint. The first module
    # reserves its IVK1 header before any fixup can be admitted.
    mov r15d, [r12 + M_FIX_COUNT]
.Lparse_fixup:
    test r15d, r15d
    jz .Lparse_eof
    mov r10d, 8
    call kl_read_field
    jc .Lparse_done
    cmp dword ptr [r12 + M_VERSION], 2
    je .Lparse_fixup_v2

    # V1's two DWORDs normalize to V2 CALL32 after these range checks.
    mov eax, [KL_INPUT]
    cmp eax, KL_MAX
    jae .Lparse_bad
    mov ecx, [KL_INPUT + 4]
    cmp ecx, [r12 + M_IMPORTS]
    jae .Lparse_bad
    mov edx, 1
    jmp .Lparse_footprint

.Lparse_fixup_v2:
    movzx eax, word ptr [KL_INPUT]
    movzx ecx, byte ptr [KL_INPUT + 2]
    cmp ecx, KL_JCC32
    ja .Lparse_bad
    cmp ecx, KL_DIFF32
    je .Lparse_difference
    lea rdx, [rip + kl_relocation_prefixes]
    movzx edx, byte ptr [rdx + rcx]
    cmp byte ptr [KL_INPUT + 3], 0
    jne .Lparse_bad
    cmp word ptr [KL_INPUT + 6], 0
    jne .Lparse_bad
    movzx ecx, word ptr [KL_INPUT + 4]
    cmp ecx, [r12 + M_IMPORTS]
    jae .Lparse_bad
    jmp .Lparse_footprint

.Lparse_difference:
    movzx r8d, byte ptr [KL_INPUT + 3]
    lea ecx, [r8 - 1]
    cmp ecx, KL_IMPORT_FLAGS - 1
    ja .Lparse_bad
    movzx ecx, word ptr [KL_INPUT + 4]
    test r8b, KL_LEFT_IMPORT
    jz .Lparse_left_local
    cmp ecx, [r12 + M_IMPORTS]
    jae .Lparse_bad
    jmp .Lparse_right_term
.Lparse_left_local:
    cmp ecx, [r12 + M_CODELEN]
    ja .Lparse_bad
.Lparse_right_term:
    movzx ecx, word ptr [KL_INPUT + 6]
    test r8b, KL_RIGHT_IMPORT
    jz .Lparse_right_local
    cmp ecx, [r12 + M_IMPORTS]
    jae .Lparse_bad
    jmp .Lparse_data_field
.Lparse_right_local:
    cmp ecx, [r12 + M_CODELEN]
    ja .Lparse_bad
.Lparse_data_field:
    xor edx, edx

.Lparse_footprint:
    mov ecx, eax
    sub ecx, edx
    jc .Lparse_bad
    cmp ecx, ebp
    jb .Lparse_bad
    lea ebp, [rax + 4]
    cmp ebp, [r12 + M_CODELEN]
    ja .Lparse_bad
    mov rax, [KL_INPUT]
    mov [r13], rax
    push rbx
    lea ebx, [rcx + KL_OBJECT_HEADER]
    lea r10d, [rdx + 4]
    call kl_read_field
    pop rbx
    jc .Lparse_done
    cmp dword ptr [KL_INPUT + r10 - 4], 0
    jne .Lparse_bad
    cmp r10d, 4
    je .Lparse_fixup_checked
    cmp r10d, 5
    je .Lparse_near_prefix
    cmp r10d, 6
    je .Lparse_jcc_prefix
    # Accept REX.W with optional R, then LEA with a RIP-relative ModRM.
    mov eax, [KL_INPUT]
    and eax, 0x00c7fffb
    cmp eax, 0x00058d48
    jne .Lparse_bad
    jmp .Lparse_fixup_checked
.Lparse_near_prefix:
    cmp byte ptr [r13 + 2], KL_JMP32
    sete al
    add al, 0xe8
    cmp byte ptr [KL_INPUT], al
    jne .Lparse_bad
    jmp .Lparse_fixup_checked
.Lparse_jcc_prefix:
    movzx eax, word ptr [KL_INPUT]
    and eax, 0xf0ff
    cmp eax, 0x800f
    jne .Lparse_bad
.Lparse_fixup_checked:
    add r13, 8
    dec r15d
    jmp .Lparse_fixup
.Lparse_eof:
    mov eax, [r12 + M_EXTENT_SIZE]
    test eax, eax
    jz .Lparse_probe_eof
    cmp ebx, eax
    jne .Lparse_bad
    jmp .Lparse_exact
.Lparse_probe_eof:
    mov r10d, 1
    call kl_probe
    test rax, rax
    jnz .Lfield_mismatch_parse
.Lparse_exact:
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

# Instruction bytes before each relocation field, indexed by wire kind.
kl_relocation_prefixes:
    .byte 1, 0, 3, 1, 2
.if (. - kl_relocation_prefixes) != KL_JCC32 + 1
    .error "IVKO relocation kinds do not match the prefix table"
.endif

# R12 current module. Resolve imports and replace the fixup
# records with final global offsets and displacements.
kl_resolve:
    push rbx
    push rbp
    push r14
    push r15
    mov ebx, [r12 + M_SYM_BASE]
    imul r14d, [r12 + M_SYMBOLS], S_BYTES
    add r14d, ebx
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
    mov rsi, rbx
    mov edx, [rbx + S_LENGTH]
    call kl_global_export
    jc .Lresolve_bad
    cmp ebp, [r12 + M_EXPORTS]
    jae .Lresolve_import
    cmp rax, rbx
    jne .Lresolve_bad
    jmp .Lresolve_advance
.Lresolve_import:
    test rax, rax
    jz .Lresolve_bad
    mov eax, [rax + S_VALUE]
    add eax, [r11 + M_IMAGE_BASE]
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
    movzx eax, word ptr [rbx]
    add eax, [r12 + M_IMAGE_BASE]
    movzx edx, word ptr [rbx + 4]
    cmp byte ptr [rbx + 2], KL_DIFF32
    je .Lresolve_difference

    call kl_import_value
    test edx, edx
    jns .Lresolve_pc_targets
    cmp byte ptr [rbx + 2], KL_LEA32
    jne .Lresolve_bad
    and edx, ~KL_BOUNDARY
.Lresolve_pc_targets:
    mov r15d, edx
    lea edx, [rax + 4]
    jmp .Lresolve_value

.Lresolve_difference:
    test byte ptr [rbx + 3], KL_LEFT_IMPORT
    jz .Lresolve_left_local
    call kl_import_value
    and edx, ~KL_BOUNDARY
    jmp .Lresolve_difference_right
.Lresolve_left_local:
    add edx, [r12 + M_IMAGE_BASE]
.Lresolve_difference_right:
    mov r15d, edx
    movzx edx, word ptr [rbx + 6]
    test byte ptr [rbx + 3], KL_RIGHT_IMPORT
    jz .Lresolve_right_local
    call kl_import_value
    and edx, ~KL_BOUNDARY
    jmp .Lresolve_value
.Lresolve_right_local:
    add edx, [r12 + M_IMAGE_BASE]

.Lresolve_value:
    sub r15, rdx
    movsxd rdx, r15d
    cmp rdx, r15
    jne .Lresolve_bad
    mov [rbx], eax
    mov [rbx + 4], r15d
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

# EDX is a validated import index. Return its image-relative offset
# with the address-only bit inherited from its export, if present.
kl_import_value:
    add edx, [r12 + M_EXPORTS]
    imul edx, S_BYTES
    add edx, [r12 + M_SYM_BASE]
    mov edx, [rdx + S_VALUE]
    ret

# RSI/EDX is one checked name. Return the unique global record in RAX
# and its module in R11, zero when absent, or carry for duplicates.
kl_global_export:
    push rbx
    push rbp
    push r14
    mov ebx, KL_FIRST
    mov ebp, [KL_MODULE_COUNT]
    xor r14d, r14d
.Lglobal_module:
    mov edi, [rbx + M_SYM_BASE]
    imul ecx, [rbx + M_EXPORTS], S_BYTES
    add ecx, edi
    call kl_find
    test rax, rax
    jz .Lglobal_next
    test r14, r14
    jnz .Lglobal_duplicate
    mov r14, rax
    mov r11, rbx
.Lglobal_next:
    add ebx, KL_MODULE_BYTES
    dec ebp
    jnz .Lglobal_module
    mov rax, r14
    clc
    jmp .Lglobal_done
.Lglobal_duplicate:
    stc
.Lglobal_done:
    pop r14
    pop rbp
    pop rbx
    ret

# Search checked fixed-length symbol records RDI..RCX for RSI/EDX.
kl_find:
    push rsi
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
    pop rsi
    ret
.Lfind_none:
    xor eax, eax
    pop rsi
    ret

# Fill output from the logical concatenation of the module code spans.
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
.Lfill_module:
    cmp esi, [r12 + M_CODELEN]
    jb .Lfill_pick
    sub esi, [r12 + M_CODELEN]
    add r12d, KL_MODULE_BYTES
    jmp .Lfill_module
.Lfill_pick:
    mov r10d, [r12 + M_CODELEN]
    sub r10d, esi
    cmp r10d, ebx
    cmova r10d, ebx
    add esi, KL_OBJECT_HEADER
    add esi, [r12 + M_FILE_START]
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
    push rbx
    push rbp
    mov ebx, KL_FIRST
    mov ebp, [KL_MODULE_COUNT]
.Lpatch_module:
    mov edi, [rbx + M_FIX_BASE]
    mov esi, [rbx + M_FIX_COUNT]
    call kl_patch_records
    add ebx, KL_MODULE_BYTES
    dec ebp
    jnz .Lpatch_module
    pop rbp
    pop rbx
    ret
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
