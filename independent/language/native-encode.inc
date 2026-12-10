# RDI/RSI mnemonic span, RDX/RCX operand span, R8 logical destination
# (zero in the measuring pass). Return encoded length in RAX or carry.
native_encode:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 32
    mov r14, rdx
    mov r15, rcx
    mov rbp, r8
    mov rbx, rsp
    call native_word_key
    jc .Lencode_bad
    lea rdi, [rip + native_mnemonics]
.Lencode_lookup:
    mov edx, [rdi]
    test edx, edx
    jz .Lencode_bad
    cmp eax, edx
    je .Lencode_found
    add rdi, 8
    jmp .Lencode_lookup
.Lencode_found:
    movzx ecx, byte ptr [rdi + 4]
    movzx r13d, word ptr [rdi + 5]
    cmp ecx, 2
    jb .Lencode_fixed
    je .Lencode_stack
    cmp ecx, 3
    je .Lencode_pair
    cmp ecx, 6
    je .Lencode_interrupt

    mov byte ptr [rbx], r13b
    inc rbx
    cmp ecx, 5
    jne .Lencode_branch_target
    mov eax, r13d
    shr eax, 8
    mov [rbx], al
    inc rbx
.Lencode_branch_target:
    mov rdi, r14
    mov rsi, r15
.Lencode_rel32:
    cmp rdi, rsi
    je .Lencode_bad
    xor eax, eax
    test rbp, rbp
    jz .Lencode_rel32_store
    call native_resolve_label
    jc .Lencode_external_rel32
    lea rdx, [rbx + 4]
    sub rdx, rsp
    add rdx, rbp
    sub rax, rdx
    jmp .Lencode_rel32_store
.Lencode_external_rel32:
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OBJECT_CODE
    jne .Lencode_bad
    call native_find_declaration
    jc .Lencode_bad
    cmp byte ptr [r10 + NAS_DECL_KIND], NAS_IMPORT
    jne .Lencode_bad
    mov edx, [NAS_METADATA + NAS_RELOC_CURSOR]
    lea ecx, [rdx + 8]
    cmp ecx, NAS_LEGACY_END
    ja .Lencode_bad
    mov [NAS_METADATA + NAS_RELOC_CURSOR], ecx
    inc dword ptr [NAS_METADATA + NAS_RELOC_COUNT]
    mov eax, ebx
    sub eax, esp
    add eax, ebp
    sub eax, NAS_OBJECT_CODE
    mov [rdx], eax
    movzx eax, word ptr [r10 + NAS_DECL_INDEX]
    mov [rdx + 4], eax
    xor eax, eax
.Lencode_rel32_store:
    mov [rbx], eax
    add rbx, 4
    jmp .Lencode_done

.Lencode_fixed:
    cmp r14, r15
    jne .Lencode_bad
    mov [rbx], r13w
    lea rbx, [rbx + rcx + 1]
    jmp .Lencode_done
.Lencode_interrupt:
    mov rdi, r14
    mov rsi, r15
    call native_operand_value
    jc .Lencode_bad
    test edx, edx
    jnz .Lencode_bad
    cmp rax, 128
    jne .Lencode_bad
    mov word ptr [rbx], 0x80cd
    add rbx, 2
    jmp .Lencode_done
.Lencode_stack:
    mov rdi, r14
    mov rsi, r15
    call native_register
    jc .Lencode_bad
    test eax, 16
    jz .Lencode_bad
    mov r12d, eax
    mov edi, eax
    and edi, 15
    xor esi, esi
    call native_rex
    and r12d, 7
    or r12d, r13d
    mov [rbx], r12b
    inc rbx
    jmp .Lencode_done

.Lencode_pair:
    mov rdi, r14
    mov rsi, r14
.Lencode_find_comma:
    cmp rsi, r15
    je .Lencode_bad
    cmp byte ptr [rsi], ','
    je .Lencode_comma
    inc rsi
    jmp .Lencode_find_comma
.Lencode_comma:
    lea r14, [rsi + 1]
    call native_trim
    call native_register
    jc .Lencode_left_memory
    mov r12d, eax
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jc .Lencode_right_nonregister
    cmp r13b, 0x8d
    je .Lencode_bad
    mov ecx, eax
    xor ecx, r12d
    test ecx, 16
    jnz .Lencode_bad
    mov r14d, eax
    mov edi, r12d
    mov esi, eax
    call native_rex
    mov [rbx], r13b
    and r12d, 7
    and r14d, 7
    lea eax, [r12 + r14 * 8 + 0xc0]
    mov [rbx + 1], al
    add rbx, 2
    jmp .Lencode_done

.Lencode_left_memory:
    cmp r13b, 0x89
    je .Lencode_parse_left_memory
    cmp r13b, 0x39
    jne .Lencode_bad
.Lencode_parse_left_memory:
    call native_memory
    jc .Lencode_bad
    # Keep operands beyond the space reserved for the encoded instruction.
    mov [rsp + 12], eax
    mov [rsp + 16], edx
    mov [rsp + 20], ecx
    mov [rsp + 24], r8d
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jc .Lencode_bad
    mov r12d, eax
    mov eax, [rsp + 12]
    mov edx, [rsp + 16]
    mov ecx, [rsp + 20]
    mov r8d, [rsp + 24]
    jmp .Lencode_memory

.Lencode_right_nonregister:
    cmp r13b, 0x89
    je .Lencode_parse_right_memory
    cmp r13b, 0x39
    je .Lencode_parse_right_memory
    cmp r13b, 0x8d
    jne .Lencode_bad
.Lencode_parse_right_memory:
    call native_memory
    jc .Lencode_move_literal
    cmp r13b, 0x8d
    je .Lencode_memory
    or r13b, 2  # MOV/CMP with a register destination.
.Lencode_memory:
    call native_emit_memory
    jc .Lencode_bad
    test edx, edx
    jnz .Lencode_rel32
    jmp .Lencode_done

.Lencode_move_literal:
    cmp r13b, 0x89
    jne .Lencode_bad
    call native_operand_value
    jc .Lencode_bad
    test r12d, 16
    jnz .Lencode_limit_qword
    test edx, edx
    jz .Lencode_unsigned_dword
    mov r8d, 0x80000000
    jmp .Lencode_signed_literal
.Lencode_unsigned_dword:
    mov r8d, 0xffffffff
    cmp rax, r8
    ja .Lencode_bad
    jmp .Lencode_literal
.Lencode_limit_qword:
    test edx, edx
    jz .Lencode_literal
    movabs r8, 0x8000000000000000
.Lencode_signed_literal:
    cmp rax, r8
    ja .Lencode_bad
    neg rax
.Lencode_literal:
    mov r14, rax
    mov edi, r12d
    xor esi, esi
    call native_rex
    mov eax, r12d
    and eax, 7
    or eax, 0xb8
    mov [rbx], al
    inc rbx
    test r12d, 16
    jnz .Lencode_qword
    mov [rbx], r14d
    add rbx, 4
    jmp .Lencode_done
.Lencode_qword:
    mov [rbx], r14
    add rbx, 8
.Lencode_done:
    mov rax, rbx
    sub rax, rsp
    test rbp, rbp
    jz .Lencode_success
    lea rcx, [rbp + rax]
    cmp ecx, [NAS_METADATA + NAS_OUTPUT_LIMIT]
    ja .Lencode_bad
    mov rdi, rbp
    mov rsi, rsp
    mov rcx, rax
    rep movsb
.Lencode_success:
    clc
    jmp .Lencode_return
.Lencode_bad:
    stc
.Lencode_return:
    lea rsp, [rsp + 32]
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

# RDI is the encoded r/m operand and RSI the reg field. The indexed entry
# takes a precomputed REX.X bit in EDX.
native_rex:
    xor edx, edx
native_rex_indexed:
    mov eax, edi
    and eax, 16
    shr eax, 1
    and edi, 8
    shr edi, 3
    and esi, 8
    shr esi, 1
    or eax, edi
    or eax, esi
    or eax, edx
    jz .Lnative_rex_done
    or al, 0x40
    mov [rbx], al
    inc rbx
.Lnative_rex_done:
    ret

# Return the register index, with bit four set for 64-bit registers.
# The input pointers stay intact so a failed name can be parsed as a literal.
native_register:
    call native_word_key
    jc .Lnative_register_bad
    lea rdx, [rip + native_register_names]
    xor ecx, ecx
.Lnative_register_lookup:
    cmp eax, [rdx + rcx * 4]
    je .Lnative_register_found
    inc ecx
    cmp ecx, 32
    jb .Lnative_register_lookup
.Lnative_register_bad:
    stc
    ret
.Lnative_register_found:
    mov eax, ecx
    clc
    ret

# Pack a one-to-four-byte ASCII token for the case-insensitive tables.
native_word_key:
    mov rdx, rsi
    sub rdx, rdi
    dec rdx
    cmp rdx, 3
    ja .Lnative_key_bad
    xor r8d, r8d
.Lnative_key_byte:
    shl r8d, 8
    movzx eax, byte ptr [rdi + rdx]
    cmp al, 'A'
    jb .Lnative_key_pack
    cmp al, 'Z'
    ja .Lnative_key_pack
    or al, 32
.Lnative_key_pack:
    or r8d, eax
    dec edx
    jns .Lnative_key_byte
    mov eax, r8d
    clc
    ret
.Lnative_key_bad:
    stc
    ret

# Read a complete optionally signed decimal or hexadecimal token. Return
# its unsigned magnitude in RAX and a negative flag in EDX.
native_immediate:
    xor r11d, r11d
    cmp rdi, rsi
    jae .Lnative_immediate_bad
    cmp byte ptr [rdi], '-'
    jne .Lnative_immediate_plus
    mov r11d, 1
    inc rdi
    jmp .Lnative_immediate_base
.Lnative_immediate_plus:
    cmp byte ptr [rdi], '+'
    jne .Lnative_immediate_base
    inc rdi
.Lnative_immediate_base:
    mov r8d, 10
    lea rax, [rdi + 2]
    cmp rax, rsi
    ja .Lnative_immediate_begin
    movzx eax, word ptr [rdi]
    or ah, 32
    cmp ax, 0x7830
    jne .Lnative_immediate_begin
    add rdi, 2
    mov r8d, 16
.Lnative_immediate_begin:
    cmp rdi, rsi
    jae .Lnative_immediate_bad
    xor r10d, r10d
.Lnative_immediate_digit:
    movzx r9d, byte ptr [rdi]
    mov edx, r9d
    sub r9d, '0'
    cmp r9d, 9
    jbe .Lnative_immediate_accumulate
    or edx, 32
    lea r9d, [rdx - 'a' + 10]
    cmp r9d, 10
    jb .Lnative_immediate_bad
.Lnative_immediate_accumulate:
    cmp r9d, r8d
    jae .Lnative_immediate_bad
    mov rax, r10
    mul r8
    jc .Lnative_immediate_bad
    add rax, r9
    jc .Lnative_immediate_bad
    mov r10, rax
    inc rdi
    cmp rdi, rsi
    jb .Lnative_immediate_digit
    mov edx, r11d
    clc
    ret
.Lnative_immediate_bad:
    stc
    ret

# Resolve an exact case-sensitive constant name in RDI..RSI, keeping the
# input span intact. Return its signed value in RAX or set carry.
native_find_constant:
    push rdi
    push rsi
    mov edx, esi
    sub edx, edi
    mov r10d, NAS_METADATA + NAS_CONSTANTS
    mov r11d, [NAS_METADATA + NAS_CONST_END]
.Lconstant_lookup:
    cmp r10d, r11d
    jae .Lconstant_missing
    cmp edx, [r10 + NAS_CONST_NAME_LEN]
    jne .Lconstant_next
    mov rdi, [rsp + 8]
    mov esi, [r10]
    mov ecx, edx
    repe cmpsb
    jne .Lconstant_next
    mov rax, [r10 + NAS_CONST_VALUE]
    clc
    jmp .Lconstant_lookup_done
.Lconstant_next:
    add r10d, NAS_CONST_STRIDE
    jmp .Lconstant_lookup
.Lconstant_missing:
    stc
.Lconstant_lookup_done:
    pop rsi
    pop rdi
    ret

# Keep the immediate encoder's original sign-and-magnitude interface.
native_operand_value:
    call native_find_constant
    jc native_immediate
    xor edx, edx
    test rax, rax
    jns .Loperand_value_done
    neg rax
    mov edx, 1
.Loperand_value_done:
    clc
    ret

# Evaluate a source-ordered signed expression. The first term may carry
# a literal sign. Later signs are operators, with overflow checked at
# each step. The operand cursor and subtotal survive term parsing.
native_eval_constant:
    push rbx
    push rbp
    push r12
    push r13
    mov r13, rsi
    xor ebp, ebp
.Lequ_term:
    mov rsi, r13
    call native_trim
    cmp rdi, rsi
    jae .Lequ_bad
    mov r12, rdi
    mov al, [r12]
    cmp al, '+'
    je .Lequ_unary
    cmp al, '-'
    jne .Lequ_scan
.Lequ_unary:
    test ebp, ebp
    jnz .Lequ_bad
    inc r12
.Lequ_scan:
    cmp r12, rsi
    jae .Lequ_read_term
    mov al, [r12]
    cmp al, ' '
    je .Lequ_read_term
    cmp al, 9
    je .Lequ_read_term
    cmp al, '+'
    je .Lequ_read_term
    cmp al, '-'
    je .Lequ_read_term
    inc r12
    jmp .Lequ_scan
.Lequ_read_term:
    mov rsi, r12
    call native_equ_term
    jc .Lequ_bad
    test ebp, ebp
    jz .Lequ_seed
    cmp ebp, '+'
    jne .Lequ_subtract
    add rbx, rax
    jo .Lequ_bad
    jmp .Lequ_operator
.Lequ_subtract:
    sub rbx, rax
    jo .Lequ_bad
    jmp .Lequ_operator
.Lequ_seed:
    mov rbx, rax
.Lequ_operator:
    mov rdi, r12
    mov rsi, r13
    call native_trim
    cmp rdi, rsi
    je .Lequ_success
    movzx ebp, byte ptr [rdi]
    inc rdi
    cmp ebp, '+'
    je .Lequ_term
    cmp ebp, '-'
    je .Lequ_term
.Lequ_bad:
    stc
    jmp .Lequ_done
.Lequ_success:
    mov rax, rbx
    clc
.Lequ_done:
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

native_equ_term:
    call native_operand_value
    jc .Lequ_term_bad
    test edx, edx
    jz .Lequ_positive
    movabs rcx, 0x8000000000000000
    cmp rax, rcx
    ja .Lequ_term_bad
    neg rax
    jmp .Lequ_term_ok
.Lequ_positive:
    test rax, rax
    js .Lequ_term_bad
.Lequ_term_ok:
    clc
    ret
.Lequ_term_bad:
    stc
    ret

# Four-byte mnemonic, encoding form, and up to two opcode bytes.
.macro native_mnemonic word, form, first, second=0
.Lnative_mnemonic_name\@:
    .ascii "\word"
    .if (. - .Lnative_mnemonic_name\@) > 4
        .error "native mnemonic table name exceeds four bytes"
    .endif
    .zero 4 - (. - .Lnative_mnemonic_name\@)
    .byte \form, \first, \second, 0
.endm

native_mnemonics:
    native_mnemonic nop, 0, 0x90
    native_mnemonic ret, 0, 0xc3
    native_mnemonic ud2, 1, 0x0f, 0x0b
    native_mnemonic push, 2, 0x50
    native_mnemonic pop, 2, 0x58
    native_mnemonic mov, 3, 0x89
    native_mnemonic lea, 3, 0x8d
    native_mnemonic add, 3, 0x01
    native_mnemonic sub, 3, 0x29
    native_mnemonic xor, 3, 0x31
    native_mnemonic cmp, 3, 0x39
    native_mnemonic test, 3, 0x85
    native_mnemonic jmp, 4, 0xe9
    native_mnemonic call, 4, 0xe8
    native_mnemonic jo, 5, 0x0f, 0x80
    native_mnemonic jno, 5, 0x0f, 0x81
    native_mnemonic jb, 5, 0x0f, 0x82
    native_mnemonic jae, 5, 0x0f, 0x83
    native_mnemonic je, 5, 0x0f, 0x84
    native_mnemonic jne, 5, 0x0f, 0x85
    native_mnemonic jz, 5, 0x0f, 0x84
    native_mnemonic jnz, 5, 0x0f, 0x85
    native_mnemonic jc, 5, 0x0f, 0x82
    native_mnemonic jnc, 5, 0x0f, 0x83
    native_mnemonic jbe, 5, 0x0f, 0x86
    native_mnemonic ja, 5, 0x0f, 0x87
    native_mnemonic jl, 5, 0x0f, 0x8c
    native_mnemonic jge, 5, 0x0f, 0x8d
    native_mnemonic jle, 5, 0x0f, 0x8e
    native_mnemonic jg, 5, 0x0f, 0x8f
    native_mnemonic int, 6, 0xcd
    .long 0
.purgem native_mnemonic

native_register_names:
    .ascii "eax\0ecx\0edx\0ebx\0esp\0ebp\0esi\0edi\0"
    .ascii "r8d\0r9d\0r10dr11dr12dr13dr14dr15d"
    .ascii "rax\0rcx\0rdx\0rbx\0rsp\0rbp\0rsi\0rdi\0"
    .ascii "r8\0\0r9\0\0r10\0r11\0r12\0r13\0r14\0r15\0"
