.equ NC_EMIT_LOCAL, 255
.equ NC_EMIT_EXIT, 254
.equ NC_EMIT_CALL, 253
.equ NC_EMIT_RETURN, 252

# RDI/RSI identify the operation token, ECX is nonzero in the outer body.
# Update the operand types and emit native instructions, or set carry.
nc_emit:
    push rbx
    push rbp
    mov ebp, ecx
    mov r10, rdi
    mov r11, rsi
    mov r9, rsi
    sub r9, rdi
    lea rbx, [rip + nc_operations]
.Lemit_lookup:
    movzx ecx, byte ptr [rbx]
    test ecx, ecx
    jz .Lemit_integer
    cmp rcx, r9
    jne .Lemit_next
    mov rsi, r10
    lea rdi, [rbx + 6]
    repe cmpsb
    je .Lemit_found
.Lemit_next:
    movzx eax, byte ptr [rbx]
    movzx edx, byte ptr [rbx + 3]
    lea rbx, [rbx + rax + 6]
    add rbx, rdx
    jmp .Lemit_lookup

.Lemit_integer:
    mov rdi, r10
    mov rsi, r11
    call nc_integer
    jc .Lemit_bad
    mov rbx, rax
    mov rdx, [r12 + NC_DEPTH]
    cmp rdx, NC_TYPES_MAX
    jae .Lemit_bad
    mov byte ptr [r12 + rdx + NC_TYPES], 1
    inc qword ptr [r12 + NC_DEPTH]
    mov ecx, 11
    call nc_reserve
    jc .Lemit_bad
    mov word ptr [r15], 0xb848
    mov [r15 + 2], rbx
    mov byte ptr [r15 + 10], 0x50
    add r15, 11
    jmp .Lemit_ok

.Lemit_found:
    movzx ecx, byte ptr [rbx + 1]
    cmp ecx, NC_EMIT_LOCAL
    je .Lemit_local
    cmp ecx, NC_EMIT_EXIT
    je .Lemit_exit
    cmp ecx, NC_EMIT_CALL
    je .Lemit_call
    cmp ecx, NC_EMIT_RETURN
    je .Lemit_function_return
    mov rdx, [r12 + NC_DEPTH]
    cmp rdx, rcx
    jb .Lemit_bad
    sub rdx, rcx
    lea rdi, [r12 + rdx + NC_TYPES]
    test ecx, ecx
    jz .Lemit_result
    mov al, 1
    repe scasb
    jne .Lemit_bad
.Lemit_result:
    mov al, [rbx + 2]
    test al, al
    jz .Lemit_depth
    cmp rdx, NC_TYPES_MAX
    jae .Lemit_bad
    mov [r12 + rdx + NC_TYPES], al
    inc rdx
.Lemit_depth:
    mov [r12 + NC_DEPTH], rdx
    jmp .Lemit_template
.Lemit_exit:
    test ebp, ebp
    jz .Lemit_bad
    lea rax, [r12 + NC_FN_TABLE]
    cmp [r12 + NC_FN_CURRENT], rax
    jne .Lemit_bad
    cmp qword ptr [r12 + NC_DEPTH], 1
    jne .Lemit_bad
    cmp byte ptr [r12 + NC_TYPES], 3
    jne .Lemit_bad
    mov qword ptr [r12 + NC_DEPTH], 0
    mov byte ptr [r12 + NC_EXITED], 1
.Lemit_template:
    movzx ecx, byte ptr [rbx + 3]
    call nc_reserve
    jc .Lemit_bad
    movzx eax, byte ptr [rbx]
    lea rsi, [rbx + rax + 6]
    mov rdi, r15
    movzx ecx, byte ptr [rbx + 3]
    rep movsb
    mov rsi, rdi
    movzx eax, byte ptr [rbx + 4]
    test eax, eax
    jz .Lemit_advance
    lea rdi, [r15 + rax - 1]
    call nc_add_trap
    movzx eax, byte ptr [rbx + 5]
    test eax, eax
    jz .Lemit_advance
    lea rdi, [r15 + rax - 1]
    call nc_add_trap
.Lemit_advance:
    mov r15, rsi
    jmp .Lemit_ok

.Lemit_call:
    call nc_fn_emit_call
    jc .Lemit_bad
    jmp .Lemit_ok
.Lemit_function_return:
    mov ecx, ebp
    call nc_fn_emit_return
    jc .Lemit_bad
    jmp .Lemit_ok
.Lemit_local:
    mov rdi, r10
    mov rsi, r11
    mov ecx, ebp
    call nc_local
    jc .Lemit_bad
    lea ebx, [rax * 8 + 8]
    neg ebx
    mov ebp, edx
    mov ecx, 6
    call nc_reserve
    jc .Lemit_bad
    mov eax, 0x858f
    test ebp, ebp
    jz .Lemit_local_instruction
    mov eax, 0xb5ff
.Lemit_local_instruction:
    mov [r15], ax
    mov [r15 + 2], ebx
    add r15, 6
.Lemit_ok:
    clc
    jmp .Lemit_return
.Lemit_bad:
    stc
.Lemit_return:
    pop rbp
    pop rbx
    ret

# Before publication, pending rel32 fields form a chain of private data
# addresses in the generated image. They are patched to the common trap.
nc_add_trap:
    mov eax, [r12 + NC_TRAP]
    mov [rdi], eax
    mov [r12 + NC_TRAP], rdi
    ret

# Append the shared overflow/status trap and fix up its rel32 chain.
nc_finish:
    lea rax, [r15 + 14]
    cmp rax, NC_OUTPUT_END
    ja .Lfinish_bad
    mov rax, r15
    mov rdi, r15
    lea rsi, [rip + nc_status_trap]
    mov ecx, 14
    rep movsb
    mov r15, rdi
    mov rdx, [r12 + NC_TRAP]
.Lfinish_fixup:
    test rdx, rdx
    jz .Lfinish_ok
    mov ecx, [rdx]
    mov r8d, eax
    sub r8d, edx
    sub r8d, 4
    mov [rdx], r8d
    mov edx, ecx
    jmp .Lfinish_fixup
.Lfinish_ok:
    clc
    ret
.Lfinish_bad:
    stc
    ret

# Finalize the optional private stack frame of the current routine.
nc_finish_frame:
    mov rdi, [r12 + NC_PROLOGUE]
    test rdi, rdi
    jz .Lframe_done
    mov eax, [r12 + NC_LOCALS]
    shl eax, 3
    mov [rdi], eax
.Lframe_done:
    ret

# Each row contains a word, typed stack effect and code template. Trap
# offsets are one-based so zero can denote an absent fixup.
.macro nc_opcode word, inputs, result, trap_a, trap_b, bytes:vararg
    .byte .Lnc_name_end\@ - .Lnc_name\@, \inputs, \result
    .byte .Lnc_code_end\@ - .Lnc_name_end\@, \trap_a, \trap_b
.Lnc_name\@:
    .ascii "\word"
.Lnc_name_end\@:
    .ifnb \bytes
    .byte \bytes
    .endif
.Lnc_code_end\@:
.endm

nc_operations:
    nc_opcode add, 2, 1, 8, 0, 0x59,0x58,0x48,0x01,0xc8,0x0f,0x80,0,0,0,0,0x50
    nc_opcode sub, 2, 1, 8, 0, 0x59,0x58,0x48,0x29,0xc8,0x0f,0x80,0,0,0,0,0x50
    nc_opcode mul, 2, 1, 9, 0, 0x59,0x58,0x48,0x0f,0xaf,0xc1,0x0f,0x80,0,0,0,0,0x50
    nc_opcode eq, 2, 2, 0, 0, 0x59,0x58,0x48,0x39,0xc8,0x0f,0x94,0xc0,0x0f,0xb6,0xc0,0x50
    nc_opcode ne, 2, 2, 0, 0, 0x59,0x58,0x48,0x39,0xc8,0x0f,0x95,0xc0,0x0f,0xb6,0xc0,0x50
    nc_opcode lt, 2, 2, 0, 0, 0x59,0x58,0x48,0x39,0xc8,0x0f,0x9c,0xc0,0x0f,0xb6,0xc0,0x50
    nc_opcode le, 2, 2, 0, 0, 0x59,0x58,0x48,0x39,0xc8,0x0f,0x9e,0xc0,0x0f,0xb6,0xc0,0x50
    nc_opcode gt, 2, 2, 0, 0, 0x59,0x58,0x48,0x39,0xc8,0x0f,0x9f,0xc0,0x0f,0xb6,0xc0,0x50
    nc_opcode ge, 2, 2, 0, 0, 0x59,0x58,0x48,0x39,0xc8,0x0f,0x9d,0xc0,0x0f,0xb6,0xc0,0x50
    nc_opcode data_size, 0, 1, 0, 0, 0x48,0xb8,0x00,0x10,0,0,0,0,0,0,0x50
    nc_opcode load8, 1, 1, 10, 0, 0x58,0x48,0x3d,0x00,0x10,0,0,0x0f,0x83,0,0,0,0,0xba,0x00,0x40,0x00,0x40,0x0f,0xb6,0x04,0x02,0x50
    nc_opcode store8, 2, 0, 11, 24, 0x59,0x58,0x48,0x3d,0x00,0x10,0,0,0x0f,0x83,0,0,0,0,0x48,0x81,0xf9,0xff,0,0,0,0x0f,0x87,0,0,0,0,0xba,0x00,0x40,0x00,0x40,0x88,0x0c,0x02
    nc_opcode input_read, 3, 1, 0, 0, 0x41,0x5a,0x5a,0x5e,0x48,0x85,0xf6,0x0f,0x88,0x34,0x00,0x00,0x00,0x48,0x81,0xfa,0x00,0x10,0x00,0x00,0x0f,0x87,0x27,0x00,0x00,0x00,0xb9,0x00,0x10,0x00,0x00,0x48,0x29,0xd1,0x49,0x39,0xca,0x0f,0x87,0x16,0x00,0x00,0x00,0x48,0x81,0xc2,0x00,0x40,0x00,0x40,0x4c,0x89,0xff,0xb8,0x0d,0x00,0x00,0x00,0xcd,0x80,0xe9,0x07,0x00,0x00,0x00,0x48,0xc7,0xc0,0xea,0xff,0xff,0xff,0x50
    nc_opcode output_write, 2, 1, 0, 0, 0x41,0x5a,0x5a,0x48,0x81,0xfa,0x00,0x10,0x00,0x00,0x0f,0x87,0x2d,0x00,0x00,0x00,0xb9,0x00,0x10,0x00,0x00,0x48,0x29,0xd1,0x49,0x39,0xca,0x0f,0x87,0x1c,0x00,0x00,0x00,0x48,0x81,0xc2,0x00,0x40,0x00,0x40,0x48,0x89,0xd6,0x4c,0x89,0xd2,0x4c,0x89,0xf7,0xb8,0x11,0x00,0x00,0x00,0xcd,0x80,0xe9,0x07,0x00,0x00,0x00,0x48,0xc7,0xc0,0xea,0xff,0xff,0xff,0x50
    nc_opcode to_status, 1, 3, 11, 0, 0x48,0x81,0x3c,0x24,0xff,0,0,0,0x0f,0x87,0,0,0,0
    nc_opcode exit, NC_EMIT_EXIT, 0, 0, 0, 0x5f,0xb8,1,0,0,0,0xcd,0x80,0x0f,0x0b
    nc_opcode let, NC_EMIT_LOCAL, 0, 0, 0
    nc_opcode get, NC_EMIT_LOCAL, 0, 0, 0
    nc_opcode var, NC_EMIT_LOCAL, 0, 0, 0
    nc_opcode set, NC_EMIT_LOCAL, 0, 0, 0
    nc_opcode call, NC_EMIT_CALL, 0, 0, 0
    nc_opcode return, NC_EMIT_RETURN, 0, 0, 0
    .byte 0
.purgem nc_opcode

nc_status_trap:
    .byte 0xbf,0xff,0,0,0,0xb8,1,0,0,0,0xcd,0x80,0x0f,0x0b
