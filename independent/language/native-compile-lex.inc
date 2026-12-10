.equ NC_LEX_SLOT_LIMIT, 64
.equ NC_LOCAL_STRIDE, 16
.equ NC_LOCAL_NAME_LENGTH, 8
.equ NC_LOCAL_TYPE, 12
.equ NC_LOCAL_MUTABLE, 13

# Read the next token from R13..R14. Return RDI..RSI and advance R13.
# At EOF the span is empty. Only RAX and flags are scratch.
nc_lex:
.Lnc_lex_skip:
    cmp r13, r14
    jae .Lnc_lex_eof
    mov al, [r13]
    cmp al, '#'
    je .Lnc_lex_comment
    call nc_is_space
    jnc .Lnc_lex_start
    inc r13
    jmp .Lnc_lex_skip
.Lnc_lex_comment:
    inc r13
    cmp r13, r14
    jae .Lnc_lex_eof
    cmp byte ptr [r13], 10
    jne .Lnc_lex_comment
    jmp .Lnc_lex_skip
.Lnc_lex_start:
    mov rdi, r13
    inc r13
    cmp al, '{'
    je .Lnc_lex_done
    cmp al, '}'
    je .Lnc_lex_done
.Lnc_lex_word:
    cmp r13, r14
    jae .Lnc_lex_done
    mov al, [r13]
    cmp al, '#'
    je .Lnc_lex_done
    cmp al, '{'
    je .Lnc_lex_done
    cmp al, '}'
    je .Lnc_lex_done
    call nc_is_space
    jc .Lnc_lex_done
    inc r13
    jmp .Lnc_lex_word
.Lnc_lex_eof:
    mov rdi, r14
.Lnc_lex_done:
    mov rsi, r13
    ret

# Preserve AL and set carry for ASCII whitespace.
nc_is_space:
    cmp al, ' '
    je .Lnc_space_yes
    cmp al, 9
    jb .Lnc_space_no
    cmp al, 13
    jbe .Lnc_space_yes
    cmp al, 28
    jb .Lnc_space_no
    cmp al, 31
    ja .Lnc_space_no
.Lnc_space_yes:
    stc
    ret
.Lnc_space_no:
    clc
    ret

# Convert a complete signed decimal token. Reject leading zeros, '+' and
# values outside signed 64 bits. RDI/RSI are preserved.
nc_integer:
    mov r9, rdi
    xor ecx, ecx
    cmp r9, rsi
    jae .Lnc_int_bad
    cmp byte ptr [r9], '-'
    jne .Lnc_int_first
    inc ecx
    inc r9
    cmp r9, rsi
    jae .Lnc_int_bad
.Lnc_int_first:
    cmp byte ptr [r9], '0'
    jne .Lnc_int_begin
    lea rax, [r9 + 1]
    cmp rax, rsi
    jne .Lnc_int_bad
.Lnc_int_begin:
    xor eax, eax
    movabs r8, 922337203685477580  # floor(2^63 / 10)
.Lnc_int_digit:
    movzx edx, byte ptr [r9]
    sub edx, '0'
    cmp edx, 9
    ja .Lnc_int_bad
    cmp rax, r8
    ja .Lnc_int_bad
    imul rax, rax, 10
    add rax, rdx
    inc r9
    cmp r9, rsi
    jb .Lnc_int_digit
    test ecx, ecx
    jz .Lnc_int_positive
    movabs r8, 0x8000000000000000
    cmp rax, r8
    ja .Lnc_int_bad
    neg rax
    jmp .Lnc_int_ok
.Lnc_int_positive:
    test rax, rax
    js .Lnc_int_bad
.Lnc_int_ok:
    clc
    ret
.Lnc_int_bad:
    stc
    ret

# Process a let/get/var/set token. ECX is nonzero in the outer task body.
# Return the local slot in RAX and EDX=0 for a store or 1 for a load.
nc_local:
    push rbx
    push rbp
    movzx ebx, byte ptr [rdi]
    mov ebp, ecx
    call nc_lex
    call nc_check_local_name
    jc .Lnc_local_bad
    call nc_find_local

    mov r9, [r12 + NC_LOCALS]
    mov rcx, [r12 + NC_DEPTH]
    mov r10, rax
    shl r10, 4
    lea r10, [r12 + r10 + NC_LOCALS_TABLE]
    cmp bl, 'g'
    je .Lnc_local_get
    cmp bl, 's'
    je .Lnc_local_set

    test ebp, ebp
    jz .Lnc_local_bad
    cmp rax, r9
    jne .Lnc_local_bad
    cmp r9, NC_LEX_SLOT_LIMIT
    jae .Lnc_local_bad
    test rcx, rcx
    jz .Lnc_local_bad
    dec rcx
    sub rsi, rdi
    mov [r10], rdi
    mov [r10 + NC_LOCAL_NAME_LENGTH], esi
    mov dl, [r12 + rcx + NC_TYPES]
    mov [r10 + NC_LOCAL_TYPE], dl
    cmp bl, 'v'
    sete byte ptr [r10 + NC_LOCAL_MUTABLE]
    inc qword ptr [r12 + NC_LOCALS]
    jmp .Lnc_local_store

.Lnc_local_get:
    cmp rax, r9
    jae .Lnc_local_bad
    cmp rcx, NC_LEX_SLOT_LIMIT
    jae .Lnc_local_bad
    mov dl, [r10 + NC_LOCAL_TYPE]
    mov [r12 + rcx + NC_TYPES], dl
    inc qword ptr [r12 + NC_DEPTH]
    mov edx, 1
    jmp .Lnc_local_ok

.Lnc_local_set:
    cmp rax, r9
    jae .Lnc_local_bad
    cmp byte ptr [r10 + NC_LOCAL_MUTABLE], 1
    jne .Lnc_local_bad
    test rcx, rcx
    jz .Lnc_local_bad
    dec rcx
    mov dl, [r12 + rcx + NC_TYPES]
    cmp dl, [r10 + NC_LOCAL_TYPE]
    jne .Lnc_local_bad
.Lnc_local_store:
    mov [r12 + NC_DEPTH], rcx
    xor edx, edx
.Lnc_local_ok:
    clc
    jmp .Lnc_local_done
.Lnc_local_bad:
    stc
.Lnc_local_done:
    pop rbp
    pop rbx
    ret

# Reject nonidentifiers and hosted reserved local names. Keep RDI/RSI intact.
nc_check_local_name:
    cmp rdi, rsi
    jae .Lnc_name_bad
    mov r8, rdi
    mov al, [r8]
.Lnc_name_letter:
    cmp al, '_'
    je .Lnc_name_continue
    or al, 0x20
    sub al, 'a'
    cmp al, 'z' - 'a'
    ja .Lnc_name_bad
.Lnc_name_continue:
    inc r8
    cmp r8, rsi
    jae .Lnc_name_reserved
    mov al, [r8]
    sub al, '0'
    cmp al, 9
    jbe .Lnc_name_continue
    add al, '0'
    jmp .Lnc_name_letter

.Lnc_name_reserved:
    mov r9, rsi
    sub r9, rdi
    lea r10, [rip + nc_reserved_names]
.Lnc_reserved_next:
    movzx ecx, byte ptr [r10]
    test ecx, ecx
    jz .Lnc_name_ok
    inc r10
    lea r11, [r10 + rcx]
    cmp r9, rcx
    jne .Lnc_reserved_advance
    call nc_equal_name
    je .Lnc_name_bad
.Lnc_reserved_advance:
    mov r10, r11
    jmp .Lnc_reserved_next
.Lnc_name_bad:
    stc
    ret
.Lnc_name_ok:
    clc
    ret

# Return the first matching local index, or NC_LOCALS when absent.
nc_find_local:
    mov r9, rsi
    sub r9, rdi
    xor eax, eax
    lea r8, [r12 + NC_LOCALS_TABLE]
.Lnc_find_next:
    cmp rax, [r12 + NC_LOCALS]
    jae .Lnc_find_done
    cmp r9d, [r8 + NC_LOCAL_NAME_LENGTH]
    jne .Lnc_find_advance
    mov r10, [r8]
    mov ecx, r9d
    call nc_equal_name
    je .Lnc_find_done
.Lnc_find_advance:
    inc eax
    add r8, NC_LOCAL_STRIDE
    jmp .Lnc_find_next
.Lnc_find_done:
    ret

# Compare ECX name bytes at RDI and R10, preserving both token pointers.
nc_equal_name:
    push rdi
    push rsi
    mov rsi, r10
    repe cmpsb
    pop rsi
    pop rdi
    ret

nc_reserved_names:
    .byte 3
    .ascii "add"
    .byte 3
    .ascii "sub"
    .byte 3
    .ascii "mul"
    .byte 2
    .ascii "eq"
    .byte 2
    .ascii "ne"
    .byte 2
    .ascii "lt"
    .byte 2
    .ascii "le"
    .byte 2
    .ascii "gt"
    .byte 2
    .ascii "ge"
    .byte 4
    .ascii "task"
    .byte 6
    .ascii "status"
    .byte 4
    .ascii "bool"
    .byte 3
    .ascii "i64"
    .byte 9
    .ascii "to_status"
    .byte 2
    .ascii "if"
    .byte 4
    .ascii "else"
    .byte 4
    .ascii "exit"
    .byte 3
    .ascii "let"
    .byte 3
    .ascii "get"
    .byte 0
