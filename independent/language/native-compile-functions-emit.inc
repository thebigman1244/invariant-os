# Consume the contextual function name following call. Record its typed
# call site in the global table before emitting an unresolved rel32 call.
nc_fn_emit_call:
    sub rsp, 8
    call nc_lex
    call nc_fn_find
    test eax, eax
    jz .Lfn_call_bad
    cmp eax, [r12 + NC_FN_TOTAL]
    jae .Lfn_call_bad
    mov r8d, eax
    imul eax, eax, NC_FN_STRIDE
    lea r9, [r12 + NC_FN_TABLE + rax]
    movzx ecx, word ptr [r9 + NC_FN_ARGC]
    mov rdx, [r12 + NC_DEPTH]
    cmp rdx, rcx
    jb .Lfn_call_bad
    sub rdx, rcx
    cmp rdx, NC_TYPES_MAX
    jae .Lfn_call_bad
    test ecx, ecx
    jz .Lfn_call_typed
    lea rdi, [r12 + NC_TYPES + rdx]
    mov esi, [r9 + NC_FN_TYPES]
    repe cmpsb
    jne .Lfn_call_bad
.Lfn_call_typed:
    mov eax, [r12 + NC_FN_CALL_TOTAL]
    cmp eax, NC_FN_CALL_MAX
    jae .Lfn_call_bad
    mov ecx, 6
    call nc_reserve
    jc .Lfn_call_bad

    lea rdi, [NC_FN_CALLS + rax * NC_FN_CALL_STRIDE]
    lea r11d, [r15 + 1]
    mov [rdi + NC_FN_CALL_PATCH], r11d
    mov r11, [r12 + NC_DEPTH]
    mov [rdi + NC_FN_CALL_DEPTH], r11w
    mov [rdi + NC_FN_CALL_CALLEE], r8w
    inc dword ptr [r12 + NC_FN_CALL_TOTAL]
    mov al, [r9 + NC_FN_RESULT]
    mov [r12 + NC_TYPES + rdx], al
    inc rdx
    mov [r12 + NC_DEPTH], rdx
    mov byte ptr [r15], 0xe8
    mov dword ptr [r15 + 1], 0
    mov byte ptr [r15 + 5], 0x50
    add r15, 6
    clc
    jmp .Lfn_call_done
.Lfn_call_bad:
    stc
.Lfn_call_done:
    lea rsp, [rsp + 8]
    ret

# A function ends with one value matching its declared result type.
# Like the hosted compiler, its return removes the original arguments.
nc_fn_emit_return:
    sub rsp, 8
    test ecx, ecx
    jz .Lfn_return_bad
    mov rdx, [r12 + NC_FN_CURRENT]
    lea rax, [r12 + NC_FN_TABLE]
    cmp rdx, rax
    jbe .Lfn_return_bad
    cmp qword ptr [r12 + NC_DEPTH], 1
    jne .Lfn_return_bad
    mov al, [rdx + NC_FN_RESULT]
    cmp [r12 + NC_TYPES], al
    jne .Lfn_return_bad

    movzx r8d, word ptr [rdx + NC_FN_ARGC]
    mov ecx, 3
    test r8d, r8d
    jz .Lfn_return_reserve
    mov ecx, 5
.Lfn_return_reserve:
    call nc_reserve
    jc .Lfn_return_bad
    mov word ptr [r15], 0xc958  # pop rax; leave
    mov byte ptr [r15 + 2], 0xc3
    test r8d, r8d
    jz .Lfn_return_emit
    mov byte ptr [r15 + 2], 0xc2
    shl r8d, 3
    mov [r15 + 3], r8w
.Lfn_return_emit:
    add r15, rcx
    mov qword ptr [r12 + NC_DEPTH], 0
    mov byte ptr [r12 + NC_EXITED], 1
    clc
    jmp .Lfn_return_done
.Lfn_return_bad:
    stc
.Lfn_return_done:
    lea rsp, [rsp + 8]
    ret
