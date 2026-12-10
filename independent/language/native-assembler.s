.intel_syntax noprefix
.text

.equ NAS_SOURCE, 0x40004000
.equ NAS_SOURCE_BYTES, 2048
.equ NAS_OUTPUT, NAS_SOURCE + NAS_SOURCE_BYTES
.equ NAS_END, 0x40005000
.equ NAS_EXEC_CODE, NAS_OUTPUT + 16
.equ NAS_OBJECT_CODE, NAS_OUTPUT + 28
.equ NAS_LABEL_LIMIT, 64
.equ NAS_LABEL_STRIDE, 16
.equ NAS_SYMBOL_BYTES, 63
.equ NAS_DECL_LIMIT, 256
.equ NAS_DECL_STRIDE, 8
.equ NAS_DECL_NAME, 0
.equ NAS_DECL_LENGTH, 4
.equ NAS_DECL_KIND, 5
.equ NAS_DECL_INDEX, 6
.equ NAS_EXPORT, 0
.equ NAS_IMPORT, 1

# The scheduled IVX1 ABI enters with a private stack at 0x40003000.
.equ NAS_INPUT_HANDLE, 0
.equ NAS_OUTPUT_HANDLE, 8
.equ NAS_SOURCE_END, 16
.equ NAS_ENTRY_START, 24
.equ NAS_ENTRY_END, 32
.equ NAS_LABEL_END, 40
.equ NAS_PASS, 48
.equ NAS_CODE_START, 52
.equ NAS_SOURCE_START, 56
.equ NAS_DECL_END, 60
.equ NAS_EXPORT_COUNT, 64
.equ NAS_IMPORT_COUNT, 68
.equ NAS_RELOC_CURSOR, 72
.equ NAS_RELOC_COUNT, 76
.equ NAS_LABELS, 80
.equ NAS_DECLARATIONS, NAS_LABELS + NAS_LABEL_LIMIT * NAS_LABEL_STRIDE
.equ NAS_METADATA_BYTES, NAS_DECLARATIONS + NAS_DECL_LIMIT * NAS_DECL_STRIDE
.equ NAS_METADATA, 0x40003000 - NAS_METADATA_BYTES

native_image:
    .long 0x31585649, 1, native_image_end - native_image
    .long native_main - native_image

native_main:
    cld
    sub rsp, NAS_METADATA_BYTES
    mov r12, rsp
    test rdi, rdi
    jz .Lio_error
    test rsi, rsi
    jz .Lio_error
    mov [r12 + NAS_INPUT_HANDLE], rdi
    mov [r12 + NAS_OUTPUT_HANDLE], rsi
    xor esi, esi
    mov edx, NAS_SOURCE
    mov r10d, NAS_SOURCE_BYTES
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lio_error
    cmp rax, NAS_SOURCE_BYTES
    ja .Lio_error
    lea rax, [rax + NAS_SOURCE]
    mov [r12 + NAS_SOURCE_END], rax
    jne .Lfirst_pass

    # Check EOF without overwriting any source bytes.
    mov rdi, [r12 + NAS_INPUT_HANDLE]
    mov esi, NAS_SOURCE_BYTES
    mov edx, NAS_OUTPUT
    mov r10d, 1
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lio_error
    jnz .Lassembly_error

.Lfirst_pass:
    call native_select_mode
    mov qword ptr [r12 + NAS_ENTRY_START], 0
    mov dword ptr [r12 + NAS_PASS], 1
    lea rax, [r12 + NAS_LABELS]
    mov [r12 + NAS_LABEL_END], rax
    lea eax, [r12 + NAS_DECLARATIONS]
    mov [r12 + NAS_DECL_END], eax
    mov qword ptr [r12 + NAS_EXPORT_COUNT], 0
    mov dword ptr [r12 + NAS_RELOC_COUNT], 0
    call native_pass
    jc .Lassembly_error
    mov r13, rax
    cmp r13d, [r12 + NAS_CODE_START]
    je .Lassembly_error
    mov r14d, -1
    mov rdi, [r12 + NAS_ENTRY_START]
    test rdi, rdi
    jz .Lvalidate_labels
    mov rsi, [r12 + NAS_ENTRY_END]
    call native_resolve_label
    jc .Lassembly_error
    mov r14d, eax

.Lvalidate_labels:
    # Label addresses are monotonic. A trailing label cannot name an
    # instruction, so checking the final table entry covers them all.
    mov rdx, [r12 + NAS_LABEL_END]
    lea rax, [r12 + NAS_LABELS]
    cmp rdx, rax
    je .Lprepare_output
    cmp [rdx - NAS_LABEL_STRIDE + 12], r13d
    jae .Lassembly_error

.Lprepare_output:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    jne .Lprepare_executable
    call native_object_symbols
    jc .Lassembly_error
    jmp .Lsecond_pass
.Lprepare_executable:
    cmp r14d, -1
    je .Lassembly_error

.Lsecond_pass:
    mov dword ptr [r12 + NAS_PASS], 2
    call native_pass
    jc .Lassembly_error
    cmp rax, r13
    jne .Lassembly_error

    mov esi, NAS_OUTPUT
    mov dword ptr [rsi + 4], 1
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    je .Lobject_header
    mov dword ptr [rsi], 0x31585649  # IVX1
    sub r13d, NAS_OUTPUT
    sub r14d, NAS_OUTPUT
    mov [rsi + 8], r13d
    mov [rsi + 12], r14d
    jmp .Lwrite_output
.Lobject_header:
    mov dword ptr [rsi], 0x4f585649  # IVXO
    sub r13d, NAS_OBJECT_CODE
    cmp r14d, -1
    je .Lobject_entry_ready
    sub r14d, NAS_OBJECT_CODE
.Lobject_entry_ready:
    mov [rsi + 8], r13d
    mov [rsi + 12], r14d
    mov rax, [r12 + NAS_EXPORT_COUNT]
    mov [rsi + 16], rax
    mov eax, [r12 + NAS_RELOC_COUNT]
    mov [rsi + 24], eax
    mov r13d, [r12 + NAS_RELOC_CURSOR]
    sub r13d, NAS_OUTPUT
.Lwrite_output:
    mov rdi, [r12 + NAS_OUTPUT_HANDLE]
    mov edx, r13d
    mov eax, 17
    int 0x80
    cmp rax, r13
    jne .Lio_error
    xor edi, edi
    jmp .Lexit
.Lassembly_error:
    mov edi, 1
    jmp .Lexit
.Lio_error:
    mov edi, 2
.Lexit:
    mov eax, 1
    int 0x80
    ud2

# Use R13 for the source cursor, R14 for its end, and R15 for the output
# cursor. The first pass records labels and sizes. Only the second emits.
native_pass:
    push rbx
    push r13
    push r14
    push r15
    sub rsp, 8
    mov r13d, [r12 + NAS_SOURCE_START]
    mov r14, [r12 + NAS_SOURCE_END]
    mov r15d, [r12 + NAS_CODE_START]
.Lnext_line:
    cmp r13, r14
    jae .Lpass_success
    call native_read_line
    cmp rdi, rsi
    je .Lnext_line

    # A label may be followed by horizontal whitespace before its colon.
    call native_identifier
    jc .Lparse_instruction
    mov rdx, rax
.Llabel_space:
    cmp rax, rsi
    jae .Lparse_instruction
    mov cl, [rax]
    cmp cl, ' '
    je .Llabel_space_next
    cmp cl, 9
    jne .Lcheck_colon
.Llabel_space_next:
    inc rax
    jmp .Llabel_space
.Lcheck_colon:
    cmp cl, ':'
    jne .Lparse_instruction
    inc rax
    mov [rsp], rax
    mov rbx, rsi
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Llabel_recorded

    mov rsi, rdx
    call native_register
    jnc .Lpass_error
    call native_resolve_label
    jnc .Lpass_error
    mov r10, [r12 + NAS_LABEL_END]
    cmp r10, NAS_METADATA + NAS_DECLARATIONS
    jae .Lpass_error
    mov [r10], rdi
    sub rsi, rdi
    mov [r10 + 8], esi
    mov [r10 + 12], r15d
    add r10, NAS_LABEL_STRIDE
    mov [r12 + NAS_LABEL_END], r10
.Llabel_recorded:
    mov rdi, [rsp]
    mov rsi, rbx
    call native_trim
    cmp rdi, rsi
    je .Lnext_line

.Lparse_instruction:
    mov rcx, rsi
    mov rdx, rdi
.Lscan_mnemonic:
    cmp rdx, rcx
    jae .Lmnemonic_end
    mov al, [rdx]
    cmp al, ' '
    je .Lmnemonic_end
    cmp al, 9
    je .Lmnemonic_end
    inc rdx
    jmp .Lscan_mnemonic
.Lmnemonic_end:
    mov rsi, rdx
.Lskip_operand_space:
    cmp rdx, rcx
    jae .Lmnemonic_ready
    mov al, [rdx]
    cmp al, ' '
    je .Loperand_space_next
    cmp al, 9
    jne .Lmnemonic_ready
.Loperand_space_next:
    inc rdx
    jmp .Lskip_operand_space
.Lmnemonic_ready:
    cmp byte ptr [rdi], '.'
    je .Lparse_directive
    xor r8d, r8d
    cmp dword ptr [r12 + NAS_PASS], 1
    cmovne r8, r15
    call native_encode
    jc .Lpass_error
    dec rax
    cmp rax, 9
    ja .Lpass_error
    lea r15, [r15 + rax + 1]
    cmp r15, NAS_END
    ja .Lpass_error
    jmp .Lnext_line

.Lparse_directive:
    mov rax, rsi
    sub rax, rdi
    cmp eax, 6
    je .Lentry_directive
    cmp eax, 7
    jne .Lpass_error
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    jne .Lpass_error
    mov eax, [rdi + 1]
    or eax, 0x20202020
    movzx r9d, word ptr [rdi + 5]
    or r9w, 0x2020
    xor r8d, r8d
    cmp eax, 0x626f6c67  # glob
    jne .Lcheck_extern
    cmp r9w, 0x6c61     # al
    jne .Lpass_error
    jmp .Lsymbol_directive
.Lcheck_extern:
    cmp eax, 0x65747865  # exte
    jne .Lpass_error
    cmp r9w, 0x6e72     # rn
    jne .Lpass_error
    mov r8d, NAS_IMPORT
.Lsymbol_directive:
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Lnext_line
    mov rdi, rdx
    mov rsi, rcx
    call native_record_declaration
    jc .Lpass_error
    jmp .Lnext_line

.Lentry_directive:
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x72746e65  # entr
    jne .Lpass_error
    mov al, [rdi + 5]
    or al, 0x20
    cmp al, 'y'
    jne .Lpass_error
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Lnext_line
    cmp qword ptr [r12 + NAS_ENTRY_START], 0
    jne .Lpass_error
    mov rdi, rdx
    mov rsi, rcx
    call native_identifier
    jc .Lpass_error
    cmp rax, rsi
    jne .Lpass_error
    mov [r12 + NAS_ENTRY_START], rdi
    mov [r12 + NAS_ENTRY_END], rsi
    jmp .Lnext_line

.Lpass_success:
    mov rax, r15
    clc
    jmp .Lpass_leave
.Lpass_error:
    stc
.Lpass_leave:
    lea rsp, [rsp + 8]
    pop r15
    pop r14
    pop r13
    pop rbx
    ret

# Consume an exact .object mode line before either pass.
native_select_mode:
    mov dword ptr [r12 + NAS_CODE_START], NAS_EXEC_CODE
    mov dword ptr [r12 + NAS_SOURCE_START], NAS_SOURCE
    mov r13d, NAS_SOURCE
    mov r14, [r12 + NAS_SOURCE_END]
.Lselect_mode_line:
    cmp r13, r14
    jae .Lselect_mode_done
    call native_read_line
    cmp rdi, rsi
    je .Lselect_mode_line
    sub rsi, rdi
    cmp rsi, 7
    jne .Lselect_mode_done
    cmp byte ptr [rdi], '.'
    jne .Lselect_mode_done
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x656a626f  # obje
    jne .Lselect_mode_done
    mov ax, [rdi + 5]
    or ax, 0x2020
    cmp ax, 0x7463      # ct
    jne .Lselect_mode_done
    mov dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    mov [r12 + NAS_SOURCE_START], r13d
.Lselect_mode_done:
    ret

# Consume one physical line. Return its trimmed, comment-free span.
native_read_line:
    mov rdi, r13
    mov rsi, r13
    xor ebx, ebx
.Lscan_line:
    cmp rsi, r14
    jae .Lline_scanned
    mov al, [rsi]
    cmp al, 10
    je .Lline_scanned
    cmp al, 13
    je .Lline_scanned
    test rbx, rbx
    jnz .Lscan_next
    cmp al, '#'
    je .Lcomment
    cmp al, ';'
    jne .Lscan_next
.Lcomment:
    mov rbx, rsi
.Lscan_next:
    inc rsi
    jmp .Lscan_line
.Lline_scanned:
    lea r13, [rsi + 1]
    test rbx, rbx
    cmovnz rsi, rbx
    jmp native_trim

# RDI..RSI is the complete symbol name, R8D selects export or import.
native_record_declaration:
    push r8
    call native_identifier
    jc .Ldeclaration_bad
    cmp rax, rsi
    jne .Ldeclaration_bad
    sub rax, rdi
    cmp eax, NAS_SYMBOL_BYTES
    ja .Ldeclaration_bad
    call native_register
    jnc .Ldeclaration_bad
    call native_find_declaration
    jnc .Ldeclaration_bad
    mov r10d, [r12 + NAS_DECL_END]
    cmp r10d, NAS_METADATA + NAS_METADATA_BYTES
    jae .Ldeclaration_bad
    mov r8d, [rsp]
    mov [r10 + NAS_DECL_NAME], edi
    mov [r10 + NAS_DECL_LENGTH], dl
    mov [r10 + NAS_DECL_KIND], r8b
    lea rax, [r12 + NAS_EXPORT_COUNT + r8 * 4]
    mov ecx, [rax]
    mov [r10 + NAS_DECL_INDEX], cx
    inc dword ptr [rax]
    add r10d, NAS_DECL_STRIDE
    mov [r12 + NAS_DECL_END], r10d
    clc
    jmp .Ldeclaration_done
.Ldeclaration_bad:
    stc
.Ldeclaration_done:
    pop r8
    ret

# Find a case-sensitive declaration. Preserve the input span and return its
# length in EDX and the record address in R10 when there is a match.
native_find_declaration:
    push rdi
    push rsi
    mov edx, esi
    sub edx, edi
    mov r10d, NAS_METADATA + NAS_DECLARATIONS
    mov r11d, [NAS_METADATA + NAS_DECL_END]
.Ldecl_find_next:
    cmp r10d, r11d
    jae .Ldecl_find_missing
    movzx eax, byte ptr [r10 + NAS_DECL_LENGTH]
    cmp edx, eax
    jne .Ldecl_find_advance
    mov rdi, [rsp + 8]
    mov esi, [r10 + NAS_DECL_NAME]
    mov ecx, edx
    repe cmpsb
    jne .Ldecl_find_advance
    clc
    jmp .Ldecl_find_done
.Ldecl_find_advance:
    add r10d, NAS_DECL_STRIDE
    jmp .Ldecl_find_next
.Ldecl_find_missing:
    stc
.Ldecl_find_done:
    pop rsi
    pop rdi
    ret

# Serialize exports followed by imports after reserving the precise code span.
native_object_symbols:
    mov r15, r13
    xor r8d, r8d
    call native_emit_symbols
    jc .Lobject_symbols_done
    mov r8d, NAS_IMPORT
    call native_emit_symbols
    jc .Lobject_symbols_done
    mov [r12 + NAS_RELOC_CURSOR], r15d
.Lobject_symbols_done:
    ret

native_emit_symbols:
    mov ebx, NAS_METADATA + NAS_DECLARATIONS
.Lemit_symbol:
    cmp ebx, [r12 + NAS_DECL_END]
    jae .Lemit_symbols_done
    cmp byte ptr [rbx + NAS_DECL_KIND], r8b
    jne .Lemit_symbol_next
    mov edi, [rbx + NAS_DECL_NAME]
    movzx ecx, byte ptr [rbx + NAS_DECL_LENGTH]
    lea rsi, [rdi + rcx]
    call native_resolve_label

    # Exports must name local labels. Imports must have no local definition.
    setnc dl
    xor dl, r8b
    jz .Lemit_symbols_bad
    movzx ecx, byte ptr [rbx + NAS_DECL_LENGTH]
    mov esi, [rbx + NAS_DECL_NAME]
    mov rdi, r15
    test r8b, r8b
    jnz .Lemit_symbol_name
    add rdi, 4
.Lemit_symbol_name:
    lea rdx, [rdi + rcx + 1]
    cmp edx, NAS_END
    ja .Lemit_symbols_bad
    test r8b, r8b
    jnz .Lemit_symbol_copy
    sub eax, NAS_OBJECT_CODE
    mov [r15], eax
.Lemit_symbol_copy:
    mov [rdi], cl
    inc rdi
    rep movsb
    mov r15, rdi
.Lemit_symbol_next:
    add ebx, NAS_DECL_STRIDE
    jmp .Lemit_symbol
.Lemit_symbols_bad:
    stc
    ret
.Lemit_symbols_done:
    clc
    ret

# Strip ASCII spaces and tabs from the two ends of RDI..RSI.
native_trim:
.Ltrim_first:
    cmp rdi, rsi
    jae .Ltrim_done
    mov al, [rdi]
    cmp al, ' '
    je .Ltrim_first_next
    cmp al, 9
    jne .Ltrim_last
.Ltrim_first_next:
    inc rdi
    jmp .Ltrim_first
.Ltrim_last:
    cmp rsi, rdi
    jbe .Ltrim_done
    mov al, [rsi - 1]
    cmp al, ' '
    je .Ltrim_last_next
    cmp al, 9
    jne .Ltrim_done
.Ltrim_last_next:
    dec rsi
    jmp .Ltrim_last
.Ltrim_done:
    ret

# RDI..RSI is a counted ASCII span. Return the end of its identifier
# prefix in RAX, or carry when the first byte is invalid or absent.
native_identifier:
    mov rax, rdi
    cmp rax, rsi
    jae .Lidentifier_fail
    mov cl, [rax]
    cmp cl, '_'
    je .Lidentifier_next
    or cl, 0x20
    sub cl, 'a'
    cmp cl, 25
    ja .Lidentifier_fail
.Lidentifier_next:
    inc rax
    cmp rax, rsi
    jae .Lidentifier_done
    mov cl, [rax]
    cmp cl, '_'
    je .Lidentifier_next
    sub cl, '0'
    cmp cl, 9
    jbe .Lidentifier_next
    add cl, '0'
    or cl, 0x20
    sub cl, 'a'
    cmp cl, 25
    jbe .Lidentifier_next
.Lidentifier_done:
    clc
    ret
.Lidentifier_fail:
    stc
    ret

# RDI..RSI is a counted label. Return its absolute target in the output
# buffer or set carry. Preserve RDI, RSI, R8, R9 and callee-saved registers.
native_resolve_label:
    push rdi
    push rsi
    mov rdx, rsi
    sub rdx, rdi
    jz .Lresolve_missing
    mov r10d, NAS_METADATA + NAS_LABELS
    mov r11, [NAS_METADATA + NAS_LABEL_END]
.Lresolve_next:
    cmp r10, r11
    jae .Lresolve_missing
    cmp edx, [r10 + 8]
    jne .Lresolve_advance
    mov rdi, [rsp + 8]
    mov rsi, [r10]
    mov ecx, edx
    repe cmpsb
    jne .Lresolve_advance
    mov eax, [r10 + 12]
    clc
    jmp .Lresolve_done
.Lresolve_advance:
    add r10, NAS_LABEL_STRIDE
    jmp .Lresolve_next
.Lresolve_missing:
    stc
.Lresolve_done:
    pop rsi
    pop rdi
    ret

.include "language/native-encode.inc"
native_image_end:
