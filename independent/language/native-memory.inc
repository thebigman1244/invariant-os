.equ NAS_MEM_INDEX_SHIFT, 4
.equ NAS_MEM_SCALE_SHIFT, 8
.equ NAS_MEM_ADDRESS32, 1 << 12
.equ NAS_MEM_NO_BASE, 1 << 13

# Parse one complete memory operand. RDI/RSI stay intact. EAX holds the
# packed address and ECX the qualifier width (zero when omitted). EDX is
# the signed displacement or, for RIP-relative operands, the symbol start
# address with its exclusive end in R8D.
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

    lea rax, [rdi + 4]
    cmp rax, rsi
    jae .Lmemory_bad
    mov eax, [rdi]
    or eax, 0x20202020
    cmp eax, 0x65747962  # byte
    je .Lmemory_byte
    cmp eax, 0x64726f77  # word
    je .Lmemory_word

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
    add rdi, 5
    jmp .Lmemory_ptr_space
.Lmemory_byte:
    mov ebp, 8
    jmp .Lmemory_short_qualifier
.Lmemory_word:
    mov ebp, 16
.Lmemory_short_qualifier:
    add rdi, 4
.Lmemory_ptr_space:
    cmp byte ptr [rdi], ' '
    je .Lmemory_trim_ptr
    cmp byte ptr [rdi], 9
    jne .Lmemory_bad
.Lmemory_trim_ptr:
    inc rdi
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
    lea rax, [rdi + 3]
    cmp rax, rsi
    jae .Lmemory_register
    mov ax, [rdi]
    or ax, 0x2020
    cmp ax, 0x6972  # ri
    jne .Lmemory_register
    mov al, [rdi + 2]
    or al, 0x20
    cmp al, 'p'
    je .Lmemory_rip
.Lmemory_register:
    call native_address_register
    jc .Lmemory_bad
    mov r12d, eax
    xor edx, edx
    cmp rdi, rsi
    je .Lmemory_ok
.ifdef INVARIANT_NATIVE_KERNEL
    cmp byte ptr [rdi], '*'
    jne .Lmemory_base_present
    and r12d, NAS_MEM_ADDRESS32
    or r12d, NAS_MEM_NO_BASE
    jmp .Lmemory_index_register
.Lmemory_base_present:
.endif
    cmp byte ptr [rdi], '+'
    jne .Lmemory_displacement_sign
    inc rdi
    call native_trim
    cmp rdi, rsi
    jae .Lmemory_bad
.ifdef INVARIANT_NATIVE_KERNEL
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lmemory_plain_plus
    call native_displacement_expression
    jnc .Lmemory_named_plus
.Lmemory_plain_plus:
.endif
    mov al, [rdi]
    sub al, '0'
    cmp al, 9
    ja .Lmemory_plus_name
    mov r13d, '+'
    jmp .Lmemory_numeric

.Lmemory_plus_name:
    call native_find_constant
    jnc .Lmemory_named_plus
.Lmemory_index:
    call native_address_register
    jc .Lmemory_bad
.ifdef INVARIANT_NATIVE_KERNEL
.Lmemory_index_register:
    mov ecx, eax
    xor ecx, r12d
    test ecx, NAS_MEM_ADDRESS32
    jnz .Lmemory_bad
    and eax, 15
.else
.ifdef INVARIANT_NATIVE_INCLUDE
    mov ecx, eax
    or ecx, r12d
    test ecx, NAS_MEM_ADDRESS32
    jnz .Lmemory_bad
.endif
.endif
    cmp eax, 4  # RSP cannot serve as an index. R12 uses REX.X.
    je .Lmemory_bad
    shl eax, NAS_MEM_INDEX_SHIFT
    or r12d, eax
    or r12d, NAS_MEM_HAS_INDEX
    xor edx, edx
    cmp rdi, rsi
    je .Lmemory_ok
    cmp byte ptr [rdi], '*'
    jne .Lmemory_displacement_sign
    inc rdi
    call native_trim
    cmp rdi, rsi
    jae .Lmemory_bad
    movzx eax, byte ptr [rdi]
    sub eax, '0'
    cmp eax, 8
    ja .Lmemory_bad
    test eax, eax
    jz .Lmemory_bad
    lea edx, [rax - 1]
    test eax, edx
    jne .Lmemory_bad
    bsf eax, eax
    shl eax, NAS_MEM_SCALE_SHIFT
    or r12d, eax
    inc rdi
    call native_trim
    xor edx, edx
    cmp rdi, rsi
    je .Lmemory_ok

.Lmemory_displacement_sign:
    movzx r13d, byte ptr [rdi]
    cmp r13b, '+'
    je .Lmemory_skip_sign
    cmp r13b, '-'
    jne .Lmemory_bad
.Lmemory_skip_sign:
    inc rdi
    call native_trim
.Lmemory_magnitude:
    cmp rdi, rsi
    jae .Lmemory_bad
.ifdef INVARIANT_NATIVE_KERNEL
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lmemory_plain_magnitude
    call native_displacement_expression
    jnc .Lmemory_named_disp
.Lmemory_plain_magnitude:
.endif
    call native_find_constant
    jnc .Lmemory_named_disp
    mov al, [rdi]
    sub al, '0'
    cmp al, 9
    ja .Lmemory_bad
.Lmemory_numeric:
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
    jmp .Lmemory_ok

.Lmemory_named_disp:
    cmp r13b, '-'
    jne .Lmemory_named_plus
    neg rax
    jo .Lmemory_bad
.Lmemory_named_plus:
    movsxd rdx, eax
    cmp rax, rdx
    jne .Lmemory_bad
    jmp .Lmemory_ok

.Lmemory_rip:
    add rdi, 3
    call native_trim
    cmp rdi, rsi
    jae .Lmemory_bad
    cmp byte ptr [rdi], '+'
    jne .Lmemory_bad
    inc rdi
    call native_trim
    call native_label
    jc .Lmemory_bad
    cmp rax, rsi
    jne .Lmemory_bad
    mov r12d, NAS_MEM_RIP
    mov edx, edi
    mov r8d, esi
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

.ifdef INVARIANT_NATIVE_KERNEL
# A constant displacement expression may contain arithmetic.
native_displacement_expression:
    push rdi
    push rsi
    sub rsp, 8
    call native_eval_constant
    lea rsp, [rsp + 8]
    pop rsi
    pop rdi
    ret

.endif
# Read one address register, leaving the remaining operand span.
native_address_register:
    mov r11, rsi
    mov rsi, rdi
.Laddress_register_scan:
    cmp rsi, r11
    jae .Laddress_register_read
    mov al, [rsi]
    cmp al, ' '
    je .Laddress_register_read
    cmp al, 9
    je .Laddress_register_read
    cmp al, '+'
    je .Laddress_register_read
    cmp al, '-'
    je .Laddress_register_read
    cmp al, '*'
    je .Laddress_register_read
    inc rsi
    jmp .Laddress_register_scan
.Laddress_register_read:
    call native_register
    jc .Laddress_register_bad
    mov ecx, eax
    and ecx, 0x30
    cmp ecx, 0x10
.ifdef INVARIANT_NATIVE_INCLUDE
    je .Laddress_register_64
    test ecx, ecx
    jnz .Laddress_register_bad
.ifdef INVARIANT_NATIVE_KERNEL
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], 0
    jns .Laddress_register_bad
.else
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT
    jne .Laddress_register_bad
.endif
    and eax, 15
    or eax, NAS_MEM_ADDRESS32
    jmp .Laddress_register_ready
.Laddress_register_64:
.else
    jne .Laddress_register_bad
.endif
    and eax, 15
.Laddress_register_ready:
    mov edx, eax
    mov rdi, rsi
    mov rsi, r11
    call native_trim
    mov eax, edx
    clc
    ret
.Laddress_register_bad:
    stc
    ret

# EAX packed address, EDX displacement or symbol start, ECX qualifier,
# R8D symbol end for RIP-relative addressing, R12D register, R13B opcode.
# Advance RBX past the memory encoding. For RIP-relative fields, return
# EDX=1 with RDI..RSI naming the symbol and RBX pointing at its rel32 field.
native_emit_memory:
    test ecx, ecx
    jz .Lmemory_width_ok
    push rcx
    mov ecx, r12d
    call native_register_width
    pop r9
    cmp ecx, r9d
    jne .Lmemory_emit_bad
.Lmemory_width_ok:
    mov ecx, r12d
    and ecx, 0x30
    cmp ecx, 0x30
    jne .Lmemory_emit_address
    dec r13b
.Lmemory_emit_address:
    test eax, NAS_MEM_RIP
    jnz .Lmemory_emit_rip
.ifdef INVARIANT_NATIVE_INCLUDE
    test eax, NAS_MEM_ADDRESS32
    jz .Lmemory_emit_default_address
    mov byte ptr [rbx], 0x67
    inc rbx
.Lmemory_emit_default_address:
.endif
    mov r10d, eax
    mov r11d, edx
    mov edi, eax
    and edi, 15
    mov esi, r12d
    mov edx, r10d
    shr edx, NAS_MEM_INDEX_SHIFT + 2
    and edx, 2  # High index bit becomes REX.X.
    call native_rex_indexed
    jc .Lmemory_emit_bad

    mov r8d, r10d
.ifdef INVARIANT_NATIVE_KERNEL
    and r10d, 7 | NAS_MEM_NO_BASE
.else
    and r10d, 7
.endif
    mov ecx, r10d
    test r8d, NAS_MEM_HAS_INDEX
    jnz .Lmemory_sib_indexed
    mov r8d, 0x24  # Stack base with no index.
    jmp .Lmemory_mode
.Lmemory_sib_indexed:
    mov ecx, 4
    mov eax, r8d
    shr eax, NAS_MEM_INDEX_SHIFT - 3
    and eax, 0x38
    shr r8d, NAS_MEM_SCALE_SHIFT - 6
    and r8d, 0xc0
    or r8d, eax
.ifdef INVARIANT_NATIVE_KERNEL
    test r10d, NAS_MEM_NO_BASE
    jz .Lmemory_sib_base
    # Mod 00 with SIB base 5 requires a disp32 and has no base register.
    or r10d, 5
.Lmemory_sib_base:
.endif
    or r8d, r10d
.Lmemory_mode:
    xor r9d, r9d
.ifdef INVARIANT_NATIVE_KERNEL
    test r10d, NAS_MEM_NO_BASE
    jnz .Lmemory_modrm
.endif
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
    lea eax, [rcx + rax * 8]
    or eax, r9d
    call native_emit_opcode
    mov [rbx], al
    inc rbx
    cmp ecx, 4
    jne .Lmemory_emit_disp
    mov [rbx], r8b
    inc rbx
.Lmemory_emit_disp:
.ifdef INVARIANT_NATIVE_KERNEL
    test r10d, NAS_MEM_NO_BASE
    jnz .Lmemory_emit_disp32
.endif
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
    xor edx, edx
    ret
.Lmemory_emit_rip:
    mov r10d, edx
    xor edi, edi  # The reg field supplies the width. B and X stay clear.
    mov esi, r12d
    call native_rex
    jc .Lmemory_emit_bad
    mov eax, r12d
    and eax, 7
    lea eax, [rax * 8 + 5]
    call native_emit_opcode
    mov [rbx], al
    inc rbx
    mov edi, r10d
    mov esi, r8d
    mov edx, 1
    clc
    ret
.Lmemory_emit_bad:
    stc
    ret
