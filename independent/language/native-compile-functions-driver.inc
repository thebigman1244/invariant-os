.equ NC_GUEST_STACK_SLOTS, NC_PAGE_BYTES / 8
.equ NC_GUEST_FRAME_SLOTS, 2

# RBX points to the current routine. Preserve RBX and the caller's count.
nc_compile_routine:
    mov [r12 + NC_FN_CURRENT], rbx
    mov qword ptr [r12 + NC_LOCALS], 0
    mov qword ptr [r12 + NC_PROLOGUE], 0
    mov byte ptr [r12 + NC_EXITED], 0
    mov [rbx + NC_FN_CODE], r15d
    mov ax, [r12 + NC_FN_CALL_TOTAL]
    mov [rbx + NC_FN_CALL_FIRST], ax
    movzx ecx, word ptr [rbx + NC_FN_ARGC]
    mov [r12 + NC_DEPTH], rcx
    mov [rbx + NC_FN_PEAK], cx
    test ecx, ecx
    jz .Lroutine_frame
    mov esi, [rbx + NC_FN_TYPES]
    lea rdi, [r12 + NC_TYPES]
    rep movsb
.Lroutine_frame:
    cmp word ptr [rbx + NC_FN_NAME_LEN], 0
    je .Lroutine_locals
    mov ecx, 1
    call nc_reserve
    jc .Lroutine_bad
    mov byte ptr [r15], 0x55  # push rbp
    inc r15
.Lroutine_locals:
    test byte ptr [rbx + NC_FN_FLAGS], 1
    jz .Lroutine_frame_only
    mov ecx, 10
    call nc_reserve
    jc .Lroutine_bad
    mov dword ptr [r15], 0x48e58948
    mov word ptr [r15 + 4], 0xec81
    lea rax, [r15 + 6]
    mov [r12 + NC_PROLOGUE], rax
    add r15, 10
    jmp .Lroutine_args
.Lroutine_frame_only:
    cmp word ptr [rbx + NC_FN_NAME_LEN], 0
    je .Lroutine_parse
    mov ecx, 3
    call nc_reserve
    jc .Lroutine_bad
    mov word ptr [r15], 0x8948  # mov rbp, rsp
    mov byte ptr [r15 + 2], 0xe5
    add r15, 3
.Lroutine_args:
    movzx edx, word ptr [rbx + NC_FN_ARGC]
    lea ecx, [rdx + 2*rdx]
    add ecx, ecx
    call nc_reserve
    jc .Lroutine_bad
.Lroutine_arg:
    test edx, edx
    jz .Lroutine_parse
    dec edx
    mov word ptr [r15], 0xb5ff  # push qword ptr [rbp + disp32]
    lea eax, [rdx * 8 + NC_GUEST_FRAME_SLOTS * 8]
    mov [r15 + 2], eax
    add r15, 6
    jmp .Lroutine_arg
.Lroutine_parse:
    mov r13d, [rbx + NC_FN_BODY]
    xor ecx, ecx
    call nc_parse_block
    jc .Lroutine_bad
    cmp byte ptr [r12 + NC_EXITED], 1
    jne .Lroutine_bad
    call nc_finish_frame
    mov ax, [r12 + NC_FN_CALL_TOTAL]
    sub ax, [rbx + NC_FN_CALL_FIRST]
    mov [rbx + NC_FN_CALL_COUNT], ax
    mov ax, [r12 + NC_LOCALS]
    cmp word ptr [rbx + NC_FN_NAME_LEN], 0
    je .Lroutine_fixed
    add eax, NC_GUEST_FRAME_SLOTS
.Lroutine_fixed:
    mov [rbx + NC_FN_FIXED], ax
    clc
    ret
.Lroutine_bad:
    stc
    ret

# Resolve stack use from leaves toward callers. All routines are checked,
# including uncalled functions. Calls with no unresolved dependencies keep
# their cost, so each productive pass removes at least one routine.
nc_fn_check_graph:
.Lgraph_pass:
    lea rbx, [r12 + NC_FN_TABLE]
    mov ebp, [r12 + NC_FN_TOTAL]
    xor r9d, r9d  # Unresolved routines
    xor r10d, r10d  # Newly resolved routines
.Lgraph_routine:
    cmp word ptr [rbx + NC_FN_COST], 0
    jne .Lgraph_next
    movzx r8d, word ptr [rbx + NC_FN_FIXED]
    movzx eax, word ptr [rbx + NC_FN_PEAK]
    add r8d, eax
    movzx ecx, word ptr [rbx + NC_FN_CALL_COUNT]
    movzx esi, word ptr [rbx + NC_FN_CALL_FIRST]
    lea esi, [NC_FN_CALLS + rsi * NC_FN_CALL_STRIDE]
.Lgraph_call:
    test ecx, ecx
    jz .Lgraph_store
    movzx eax, word ptr [rsi + NC_FN_CALL_CALLEE]
    imul eax, NC_FN_STRIDE
    movzx eax, word ptr [r12 + rax + NC_FN_TABLE + NC_FN_COST]
    test eax, eax
    jz .Lgraph_defer
    movzx edx, word ptr [rsi + NC_FN_CALL_DEPTH]
    add eax, edx
    movzx edx, word ptr [rbx + NC_FN_FIXED]
    add eax, edx
    cmp eax, r8d
    cmova r8d, eax
    add esi, NC_FN_CALL_STRIDE
    dec ecx
    jmp .Lgraph_call
.Lgraph_store:
    cmp r8d, NC_GUEST_STACK_SLOTS
    ja .Lgraph_bad
    mov [rbx + NC_FN_COST], r8w
    inc r10d
    jmp .Lgraph_next
.Lgraph_defer:
    inc r9d
.Lgraph_next:
    add rbx, NC_FN_STRIDE
    dec ebp
    jnz .Lgraph_routine
    test r9d, r9d
    jz .Lgraph_patch
    test r10d, r10d
    jnz .Lgraph_pass
.Lgraph_bad:
    stc
    ret
.Lgraph_patch:
    mov ecx, [r12 + NC_FN_CALL_TOTAL]
    mov esi, NC_FN_CALLS
.Lgraph_patch_next:
    test ecx, ecx
    jz .Lgraph_done
    movzx eax, word ptr [rsi + NC_FN_CALL_CALLEE]
    imul eax, NC_FN_STRIDE
    mov edx, [r12 + rax + NC_FN_TABLE + NC_FN_CODE]
    mov eax, [rsi + NC_FN_CALL_PATCH]
    call nc_patch
    add esi, NC_FN_CALL_STRIDE
    dec ecx
    jmp .Lgraph_patch_next
.Lgraph_done:
    clc
    ret
