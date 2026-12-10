# Inventory leading function declarations and the final task before emission.
# R13 begins at the source cursor and reaches EOF on success. R12/R14/R15,
# RBX and RBP are preserved. Carry denotes invalid or oversized source.
nc_fn_inventory:
    push rbx
    push rbp
    mov dword ptr [r12 + NC_FN_TOTAL], 1
    mov dword ptr [r12 + NC_FN_IO_FLAGS], 0
    mov ebp, NC_FN_PARAMETER_POOL

.Lfnscan_declaration:
    call nc_lex
    mov rax, rsi
    sub rax, rdi
    cmp eax, 2
    jne .Lfnscan_task
    cmp word ptr [rdi], 0x6e66  # fn
    jne .Lfnscan_bad
    mov eax, [r12 + NC_FN_TOTAL]
    cmp eax, NC_FN_MAX
    jae .Lfnscan_bad
    imul ebx, eax, NC_FN_STRIDE
    lea rbx, [r12 + rbx + NC_FN_TABLE]

    call nc_lex
    call nc_fn_check_name
    jc .Lfnscan_bad
    call nc_fn_find
    test eax, eax
    jnz .Lfnscan_bad
    mov [rbx + NC_FN_NAME], edi
    mov rax, rsi
    sub rax, rdi
    mov [rbx + NC_FN_NAME_LEN], ax
    mov word ptr [rbx + NC_FN_ARGC], 0
    mov [rbx + NC_FN_TYPES], ebp

.Lfnscan_parameters:
    call nc_lex
    mov rax, rsi
    sub rax, rdi
    cmp eax, 2
    jne .Lfnscan_parameter
    cmp word ptr [rdi], 0x3e2d  # ->
    je .Lfnscan_result
.Lfnscan_parameter:
    call nc_fn_read_type
    jc .Lfnscan_bad
    cmp word ptr [rbx + NC_FN_ARGC], NC_TYPES_MAX
    jae .Lfnscan_bad
    cmp ebp, NC_FN_PARAMETER_POOL + NC_FN_PARAMETER_MAX
    jae .Lfnscan_bad
    mov [rbp], al
    inc ebp
    inc word ptr [rbx + NC_FN_ARGC]
    jmp .Lfnscan_parameters

.Lfnscan_result:
    call nc_lex
    call nc_fn_read_type
    jc .Lfnscan_bad
    mov [rbx + NC_FN_RESULT], al
    nc_require open, .Lfnscan_bad
    call nc_fn_inventory_body
    jc .Lfnscan_bad
    inc dword ptr [r12 + NC_FN_TOTAL]
    jmp .Lfnscan_declaration

.Lfnscan_task:
    cmp eax, 4
    jne .Lfnscan_bad
    cmp dword ptr [rdi], 0x6b736174  # task
    jne .Lfnscan_bad
    nc_require status, .Lfnscan_bad
    nc_require open, .Lfnscan_bad
    lea rbx, [r12 + NC_FN_TABLE]
    mov word ptr [rbx + NC_FN_ARGC], 0
    mov byte ptr [rbx + NC_FN_RESULT], NC_STATUS
    call nc_fn_inventory_body
    jc .Lfnscan_bad
    call nc_lex
    cmp rdi, rsi
    jne .Lfnscan_bad
    clc
    jmp .Lfnscan_done

.Lfnscan_bad:
    stc
.Lfnscan_done:
    pop rbp
    pop rbx
    ret

nc_fn_inventory_body:
    mov [rbx + NC_FN_BODY], r13d
    call nc_fn_scan_body
    jc .Lfnscan_body_done
    mov [rbx + NC_FN_FLAGS], al
    and eax, 6
    or [r12 + NC_FN_IO_FLAGS], eax
    clc
.Lfnscan_body_done:
    ret

# Scan to the matching close and classify usage without interpreting types.
# Explicit names after call/let/var/get/set never count as executable words.
nc_fn_scan_body:
    mov ecx, 1
    xor r8d, r8d
.Lfnscan_word:
    call nc_lex
    mov r9, rsi
    sub r9, rdi
    jz .Lfnscan_unbalanced
    cmp r9d, 1
    je .Lfnscan_delimiter
    cmp r9d, 3
    je .Lfnscan_bindings
    cmp r9d, 4
    je .Lfnscan_call
    cmp r9d, 10
    je .Lfnscan_input
    cmp r9d, 12
    je .Lfnscan_output
    jmp .Lfnscan_word

.Lfnscan_delimiter:
    cmp byte ptr [rdi], '{'
    je .Lfnscan_open
    cmp byte ptr [rdi], '}'
    jne .Lfnscan_word
    dec ecx
    jnz .Lfnscan_word
    mov eax, r8d
    clc
    ret
.Lfnscan_open:
    inc ecx
    cmp ecx, NC_NEST_MAX + 1
    jbe .Lfnscan_word
.Lfnscan_unbalanced:
    stc
    ret

.Lfnscan_bindings:
    movzx eax, word ptr [rdi]
    movzx edx, byte ptr [rdi + 2]
    shl edx, 16
    or eax, edx
    cmp eax, 0x74656c  # let
    je .Lfnscan_local
    cmp eax, 0x726176  # var
    je .Lfnscan_local
    cmp eax, 0x746567  # get
    je .Lfnscan_skip_name
    cmp eax, 0x746573  # set
    jne .Lfnscan_word
    jmp .Lfnscan_skip_name
.Lfnscan_local:
    cmp ecx, 1
    jne .Lfnscan_skip_name
    or r8d, 1
    jmp .Lfnscan_skip_name
.Lfnscan_call:
    cmp dword ptr [rdi], 0x6c6c6163  # call
    jne .Lfnscan_word
.Lfnscan_skip_name:
    call nc_lex
    cmp rdi, rsi
    je .Lfnscan_unbalanced
    cmp byte ptr [rdi], '{'
    je .Lfnscan_unbalanced
    cmp byte ptr [rdi], '}'
    je .Lfnscan_unbalanced
    jmp .Lfnscan_word

.Lfnscan_input:
    movabs rax, 0x65725f7475706e69  # input_re
    cmp [rdi], rax
    jne .Lfnscan_word
    cmp word ptr [rdi + 8], 0x6461  # ad
    jne .Lfnscan_word
    or r8d, 2
    jmp .Lfnscan_word
.Lfnscan_output:
    movabs rax, 0x775f74757074756f  # output_w
    cmp [rdi], rax
    jne .Lfnscan_word
    cmp dword ptr [rdi + 8], 0x65746972  # rite
    jne .Lfnscan_word
    or r8d, 4
    jmp .Lfnscan_word

# RDI..RSI names a routine. Return its declaration-order index or zero.
# Preserve the token span and all callee-saved registers.
nc_fn_find:
    mov r8d, [r12 + NC_FN_TOTAL]
    mov edx, esi
    sub edx, edi
    mov eax, 1
    lea r11, [r12 + NC_FN_TABLE + NC_FN_STRIDE]
.Lfnscan_find:
    cmp eax, r8d
    jae .Lfnscan_missing
    movzx ecx, word ptr [r11 + NC_FN_NAME_LEN]
    cmp ecx, edx
    jne .Lfnscan_next
    mov r10d, [r11 + NC_FN_NAME]
    call nc_equal_name
    je .Lfnscan_found
.Lfnscan_next:
    add r11, NC_FN_STRIDE
    inc eax
    jmp .Lfnscan_find
.Lfnscan_missing:
    xor eax, eax
.Lfnscan_found:
    ret

nc_fn_check_name:
    call nc_check_local_name
    jc .Lfnscan_name_bad
    mov rax, rsi
    sub rax, rdi
    cmp eax, 2
    jne .Lfnscan_name_call
    cmp word ptr [rdi], 0x6e66  # fn
    je .Lfnscan_name_bad
    jmp .Lfnscan_name_ok
.Lfnscan_name_call:
    cmp eax, 4
    jne .Lfnscan_name_return
    cmp dword ptr [rdi], 0x6c6c6163  # call
    je .Lfnscan_name_bad
    jmp .Lfnscan_name_ok
.Lfnscan_name_return:
    cmp eax, 6
    jne .Lfnscan_name_ok
    cmp dword ptr [rdi], 0x75746572  # retu
    jne .Lfnscan_name_ok
    cmp word ptr [rdi + 4], 0x6e72  # rn
    je .Lfnscan_name_bad
.Lfnscan_name_ok:
    clc
    ret
.Lfnscan_name_bad:
    stc
    ret

# Read the type of an already lexed token. Return the type code or carry.
nc_fn_read_type:
    mov rax, rsi
    sub rax, rdi
    cmp eax, 3
    jne .Lfnscan_type_bool
    cmp word ptr [rdi], 0x3669  # i6
    jne .Lfnscan_type_bad
    cmp byte ptr [rdi + 2], '4'
    jne .Lfnscan_type_bad
    mov eax, NC_I64
    jmp .Lfnscan_type_ok
.Lfnscan_type_bool:
    cmp eax, 4
    jne .Lfnscan_type_status
    cmp dword ptr [rdi], 0x6c6f6f62  # bool
    jne .Lfnscan_type_bad
    mov eax, NC_BOOL
    jmp .Lfnscan_type_ok
.Lfnscan_type_status:
    cmp eax, 6
    jne .Lfnscan_type_bad
    cmp dword ptr [rdi], 0x74617473  # stat
    jne .Lfnscan_type_bad
    cmp word ptr [rdi + 4], 0x7375  # us
    jne .Lfnscan_type_bad
    mov eax, NC_STATUS
.Lfnscan_type_ok:
    clc
    ret
.Lfnscan_type_bad:
    stc
    ret
