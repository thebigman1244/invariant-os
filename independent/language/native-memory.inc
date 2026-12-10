# Parse one complete [base +/- displacement] span with an optional size
# qualifier. RDI/RSI stay intact. Return the base in EAX, the signed
# displacement in EDX and qualifier bits in ECX (zero when omitted).
native_memory:
    push rdi
    push rsi
    push rbp
    push r12
    push r13
    xor ebp, ebp
    cmp rdi, rsi
    jae .Lmemory_bad
    cmp byte ptr [rdi], '['
    je .Lmemory_brackets

    lea rax, [rdi + 5]
    cmp rax, rsi
    jae .Lmemory_bad
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x64726f77  # word
    jne .Lmemory_bad
    mov al, [rdi]
    or al, 0x20
    cmp al, 'd'
    je .Lmemory_dword
    cmp al, 'q'
    jne .Lmemory_bad
    mov ebp, 64
    jmp .Lmemory_ptr
.Lmemory_dword:
    mov ebp, 32
.Lmemory_ptr:
    cmp byte ptr [rdi + 5], ' '
    je .Lmemory_trim_ptr
    cmp byte ptr [rdi + 5], 9
    jne .Lmemory_bad
.Lmemory_trim_ptr:
    add rdi, 6
    call native_trim
    lea rax, [rdi + 3]
    cmp rax, rsi
    jae .Lmemory_bad
    mov eax, [rdi]
    and eax, 0xffffff
    or eax, 0x202020
    cmp eax, 0x727470  # ptr
    jne .Lmemory_bad
    add rdi, 3
    call native_trim

.Lmemory_brackets:
    lea rax, [rdi + 2]
    cmp rax, rsi
    jae .Lmemory_bad
    cmp byte ptr [rdi], '['
    jne .Lmemory_bad
    cmp byte ptr [rsi - 1], ']'
    jne .Lmemory_bad
    inc rdi
    dec rsi
    call native_trim
    mov r11, rsi
    mov rsi, rdi
.Lmemory_base:
    cmp rsi, r11
    jae .Lmemory_base_end
    mov al, [rsi]
    cmp al, ' '
    je .Lmemory_base_end
    cmp al, 9
    je .Lmemory_base_end
    cmp al, '+'
    je .Lmemory_base_end
    cmp al, '-'
    je .Lmemory_base_end
    inc rsi
    jmp .Lmemory_base
.Lmemory_base_end:
    call native_register
    jc .Lmemory_bad
    test al, 16
    jz .Lmemory_bad
    and eax, 15
    mov r12d, eax

    mov rdi, rsi
    mov rsi, r11
    call native_trim
    xor edx, edx
    cmp rdi, rsi
    je .Lmemory_ok
    movzx r13d, byte ptr [rdi]
    cmp r13b, '+'
    je .Lmemory_sign
    cmp r13b, '-'
    jne .Lmemory_bad
.Lmemory_sign:
    inc rdi
    call native_trim
    cmp rdi, rsi
    jae .Lmemory_bad
    mov al, [rdi]
    sub al, '0'
    cmp al, 9
    ja .Lmemory_bad
    call native_immediate
    jc .Lmemory_bad
    mov ecx, 0x7fffffff
    cmp r13b, '-'
    jne .Lmemory_limit
    inc ecx
.Lmemory_limit:
    cmp rax, rcx
    ja .Lmemory_bad
    cmp r13b, '+'
    je .Lmemory_displacement
    neg eax
.Lmemory_displacement:
    mov edx, eax
.Lmemory_ok:
    mov eax, r12d
    mov ecx, ebp
    clc
    jmp .Lmemory_return
.Lmemory_bad:
    stc
.Lmemory_return:
    pop r13
    pop r12
    pop rbp
    pop rsi
    pop rdi
    ret

# EAX base, EDX displacement, ECX qualifier, R12D encoded register, R13B
# opcode. Advance RBX past the shortest canonical memory encoding.
native_emit_memory:
    test ecx, ecx
    jz .Lmemory_width_ok
    mov r8d, r12d
    shr r8d, 4
    inc r8d
    shl r8d, 5
    cmp ecx, r8d
    jne .Lmemory_emit_bad
.Lmemory_width_ok:
    mov r10d, eax
    mov r11d, edx
    mov edi, r12d
    and edi, 16
    or edi, eax
    mov esi, r12d
    call native_rex

    and r10d, 7
    xor r9d, r9d
    test r11d, r11d
    jnz .Lmemory_disp
    cmp r10d, 5
    jne .Lmemory_modrm
.Lmemory_disp:
    mov r9d, 0x40
    movsx eax, r11b
    cmp eax, r11d
    je .Lmemory_modrm
    mov r9d, 0x80
.Lmemory_modrm:
    mov eax, r12d
    and eax, 7
    lea eax, [r10 + rax * 8]
    or eax, r9d
    mov [rbx], r13b
    mov [rbx + 1], al
    add rbx, 2
    cmp r10d, 4
    jne .Lmemory_emit_disp
    mov byte ptr [rbx], 0x24
    inc rbx
.Lmemory_emit_disp:
    test r9d, r9d
    jz .Lmemory_emit_ok
    cmp r9d, 0x40
    jne .Lmemory_emit_disp32
    mov [rbx], r11b
    inc rbx
    jmp .Lmemory_emit_ok
.Lmemory_emit_disp32:
    mov [rbx], r11d
    add rbx, 4
.Lmemory_emit_ok:
    clc
    ret
.Lmemory_emit_bad:
    stc
    ret
