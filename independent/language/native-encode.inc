.equ NAS_REGISTER_NAMES, 68
.equ NAS_OPCODE_ESCAPE, 1 << 16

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
    call native_mnemonic_key
    jc .Lencode_bad
    lea rdi, [rip + native_mnemonics]
.Lencode_lookup:
    mov rdx, [rdi]
    test rdx, rdx
    jz .Lencode_bad
    cmp rax, rdx
    je .Lencode_found
    add rdi, 12
    jmp .Lencode_lookup
.Lencode_found:
    movzx ecx, byte ptr [rdi + 8]
    movzx r13d, word ptr [rdi + 9]
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp ecx, 10
    jae .Lencode_raw
.endif
    cmp ecx, 2
    jb .Lencode_fixed
    je .Lencode_stack
    cmp ecx, 3
    je .Lencode_pair
    cmp ecx, 6
    je .Lencode_interrupt
    cmp ecx, 7
    je .Lencode_increment
    ja .Lencode_pair

.ifdef INVARIANT_NATIVE_INCLUDE
    cmp r13b, 0xe8
    jne .Lencode_direct_branch
    mov rdi, r14
    mov rsi, r15
    call native_label
    jc .Lencode_indirect_call
    cmp rax, rsi
    je .Lencode_direct_branch
.Lencode_indirect_call:
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OBJECT_CODE
    je .Lencode_bad
    call native_memory
    jc .Lencode_bad
    cmp ecx, 64
    jne .Lencode_bad
    test eax, NAS_MEM_HAS_INDEX | NAS_MEM_RIP
    jnz .Lencode_bad
    # A near indirect call defaults to 64 bits. Only address extension needs REX.
    mov r12d, 2
    mov r13d, 0xff
    xor ecx, ecx
    jmp .Lencode_memory
.Lencode_direct_branch:
    cmp r13b, 0xe9
    jne .Lencode_direct_call
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
.ifdef INVARIANT_NATIVE_KERNEL
    je .Lencode_jmp_operand
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
.endif
    jne .Lencode_direct_call
.ifdef INVARIANT_NATIVE_KERNEL
.Lencode_jmp_operand:
.endif
    mov rdi, r14
    mov rsi, r15
    call native_register
    jc .Lencode_jmp_label
    cmp eax, 16
    jb .Lencode_bad
    cmp eax, 31
    ja .Lencode_bad
    mov r12d, eax
    mov edi, eax
    and edi, 15
    xor esi, esi
    call native_rex
    and r12d, 7
    or r12d, 0xe0
    mov byte ptr [rbx], 0xff
    mov [rbx + 1], r12b
    add rbx, 2
    jmp .Lencode_done
.Lencode_jmp_label:
    mov ecx, 4
.Lencode_direct_call:
    cmp r13b, 0xe8
    jne .Lencode_branch_opcode
    mov ecx, 4
.Lencode_branch_opcode:
.endif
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
    call native_label
    jc .Lencode_bad
    cmp rax, rsi
    jne .Lencode_bad
.Lencode_rel32:
    xor r12d, r12d
.Lencode_rel32_with_suffix:
    # External records point to the field. Local references account
    # for any trailing immediate when finding the end of the instruction.
    cmp rdi, rsi
    je .Lencode_bad
    xor eax, eax
    test rbp, rbp
    jz .Lencode_rel32_store
    call native_resolve_label
    jc .Lencode_external_rel32
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
    jne .Lencode_rel32_address
    cmp eax, [NAS_METADATA + NAS_RAW_END]
    jae .Lencode_bad
.Lencode_rel32_address:
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lencode_rel32_place
    cmp eax, [NAS_METADATA + NAS_KERNEL_END]
    jb .Lencode_rel32_place
    cmp r13b, 0x8d
    jne .Lencode_bad
.Lencode_rel32_place:
.endif
    lea rdx, [rbx + r12 + 4]
    sub rdx, rsp
    add rdx, rbp
    sub rax, rdx
    jmp .Lencode_rel32_store
.Lencode_external_rel32:
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OBJECT_CODE
    jne .Lencode_bad
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT
    jne .Lencode_find_external
    cmp r13b, 0xe8
    jne .Lencode_bad
.Lencode_find_external:
.endif
    call native_find_declaration
    jc .Lencode_bad
    cmp byte ptr [r10 + NAS_DECL_KIND], NAS_IMPORT
    jne .Lencode_bad
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    je .Lencode_kernel_reloc
.endif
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
.ifdef INVARIANT_NATIVE_INCLUDE
    jmp .Lencode_rel32_store
.Lencode_kernel_reloc:
    xor r8d, r8d
    cmp r13b, 0xe8
    je .Lencode_kernel_reloc_kind
.ifdef INVARIANT_NATIVE_KERNEL
    cmp r13b, 0xe9
    je .Lencode_kernel_jmp
    mov eax, r13d
    and eax, 0xf0ff
    cmp eax, 0x800f
    je .Lencode_kernel_jcc
.endif
    cmp r13b, 0x8d
    jne .Lencode_bad
    lea rax, [rsp + 3]
    cmp rbx, rax
    jne .Lencode_bad
    mov r8d, NAS_KERNEL_RELOC_LEA
.ifdef INVARIANT_NATIVE_KERNEL
    jmp .Lencode_kernel_reloc_kind
.Lencode_kernel_jmp:
    mov r8d, NAS_KERNEL_RELOC_JMP
    jmp .Lencode_kernel_reloc_kind
.Lencode_kernel_jcc:
    mov r8d, NAS_KERNEL_RELOC_JCC
.endif
.Lencode_kernel_reloc_kind:
    movzx r9d, word ptr [r10 + NAS_DECL_INDEX]
    mov eax, ebx
    sub eax, esp
    add eax, ebp
    sub eax, NAS_OBJECT_CODE
    or eax, r8d
    call native_emit_kernel_reloc
    jc .Lencode_bad
.endif
.Lencode_rel32_store:
    mov [rbx], eax
    add rbx, 4
    test r12d, r12d
    jnz .Lencode_store_immediate
    jmp .Lencode_done

.Lencode_fixed:
    cmp r14, r15
    jne .Lencode_bad
    mov [rbx], r13w
    lea rbx, [rbx + rcx + 1]
    jmp .Lencode_done
.ifdef INVARIANT_NATIVE_INCLUDE
.Lencode_raw:
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
    je .Lencode_raw_allowed
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], 0
    jns .Lencode_bad
.Lencode_raw_allowed:
.ifdef INVARIANT_NATIVE_KERNEL
    cmp ecx, 17
    je .Lencode_unary_group
    cmp ecx, 20
    je .Lencode_sfence
    cmp ecx, 21
    je .Lencode_descriptor_table
    cmp ecx, 22
    je .Lencode_task_register
.endif
    cmp ecx, 16
    je .Lencode_setc
    cmp ecx, 11
    jb .Lencode_raw_fixed
    je .Lencode_prefix
    cmp ecx, 14
    je .Lencode_loop
    jmp .Lencode_pair
.ifdef INVARIANT_NATIVE_KERNEL
.Lencode_unary_group:
    mov rdi, r14
    mov rsi, r15
    call native_register
    jc .Lencode_bad
    cmp eax, 31
    ja .Lencode_bad
    mov r12d, eax
    xor r15d, r15d
    jmp .Lencode_register_group
.Lencode_sfence:
    cmp r14, r15
    jne .Lencode_bad
    mov word ptr [rbx], 0xae0f
    mov byte ptr [rbx + 2], 0xf8
    add rbx, 3
    jmp .Lencode_done

.Lencode_descriptor_table:
    mov rdi, r14
    mov rsi, r15
    call native_memory
    jc .Lencode_bad
    test ecx, ecx
    jnz .Lencode_bad
    mov r12d, r13d
    mov r13d, NAS_OPCODE_ESCAPE | 0x01
    jmp .Lencode_memory

.Lencode_task_register:
    mov rdi, r14
    mov rsi, r15
    call native_register
    jc .Lencode_bad
    sub eax, 32
    cmp eax, 15
    ja .Lencode_bad
    test eax, 8
    jz .Lencode_task_opcode
    mov byte ptr [rbx], 0x41
    inc rbx
.Lencode_task_opcode:
    and eax, 7
    or al, 0xd8  # ModRM /3, register operand
    mov word ptr [rbx], 0x000f
    mov [rbx + 2], al
    add rbx, 3
    jmp .Lencode_done
.endif
.Lencode_raw_fixed:
    xor ecx, ecx
    test r13w, 0xff00
    setnz cl
    jmp .Lencode_fixed
.Lencode_setc:
    mov rdi, r14
    mov rsi, r15
    call native_register
.ifdef INVARIANT_NATIVE_KERNEL
    jc .Lencode_setcc_memory
.else
    jc .Lencode_bad
.endif
    mov ecx, eax
    and ecx, 0x30
    cmp ecx, 0x30
    jne .Lencode_bad
    mov r12d, eax
    mov edi, eax
    xor esi, esi
    call native_rex
    jc .Lencode_bad
.ifdef INVARIANT_NATIVE_KERNEL
    mov byte ptr [rbx], 0x0f
    mov [rbx + 1], r13b
.else
    mov word ptr [rbx], 0x920f
.endif
    and r12d, 7
    or r12d, 0xc0
    mov [rbx + 2], r12b
    add rbx, 3
    jmp .Lencode_done
.ifdef INVARIANT_NATIVE_KERNEL
.Lencode_setcc_memory:
    call native_memory
    jc .Lencode_bad
    cmp ecx, 8
    jne .Lencode_bad
    # SETcc has a byte memory operand and a fixed ModRM reg field of zero.
    xor ecx, ecx
    xor r12d, r12d
    or r13d, NAS_OPCODE_ESCAPE
    jmp .Lencode_memory
.endif
.Lencode_prefix:
    mov rdi, r14
    mov rsi, r15
    call native_mnemonic_key
    jc .Lencode_bad
    movabs rcx, 0x71736f7473  # stosq
    cmp rax, rcx
    jne .Lencode_rep_byte
    mov [rbx], r13w
    mov byte ptr [rbx + 2], 0xab
    add rbx, 3
    jmp .Lencode_done
.Lencode_rep_byte:
.ifdef INVARIANT_NATIVE_KERNEL
    movabs rcx, 0x64736f7473  # stosd
    cmp rax, rcx
    jne .Lencode_rep_move
    mov word ptr [rbx], 0xabf3
    add rbx, 2
    jmp .Lencode_done
.Lencode_rep_move:
.endif
    movabs rcx, 0x6273766f6d  # movsb
    cmp rax, rcx
    jne .Lencode_bad
    mov word ptr [rbx], 0xa4f3
    add rbx, 2
    jmp .Lencode_done
.Lencode_loop:
    mov rdi, r14
    mov rsi, r15
    call native_label
    jc .Lencode_bad
    cmp rax, rsi
    jne .Lencode_bad
    xor eax, eax
    test rbp, rbp
    jz .Lencode_loop_emit
    call native_resolve_label
    jc .Lencode_bad
    mov ecx, [NAS_METADATA + NAS_RAW_END]
    cmp ecx, NAS_KERNEL_OBJECT_V2
    cmove ecx, [NAS_METADATA + NAS_KERNEL_END]
    cmp eax, ecx
    jae .Lencode_bad
    sub rax, rbp
    sub rax, 2
    movsx rcx, al
    cmp rax, rcx
    jne .Lencode_bad
.Lencode_loop_emit:
    mov [rbx], r13b
    mov [rbx + 1], al
    add rbx, 2
    jmp .Lencode_done
.endif
.Lencode_interrupt:
    mov rdi, r14
    mov rsi, r15
    call native_encode_value
    jc .Lencode_bad
    test edx, edx
    jnz .Lencode_bad
.ifdef INVARIANT_NATIVE_KERNEL
    cmp rax, 255
    ja .Lencode_bad
    mov byte ptr [rbx], 0xcd
    mov [rbx + 1], al
.else
    cmp rax, 128
    jne .Lencode_bad
    mov word ptr [rbx], 0x80cd
.endif
    add rbx, 2
    jmp .Lencode_done
.Lencode_stack:
    mov rdi, r14
    mov rsi, r15
    call native_register
.ifdef INVARIANT_NATIVE_INCLUDE
    jc .Lencode_stack_immediate
.else
    jc .Lencode_bad
.endif
    mov ecx, eax
    and ecx, 0x30
    cmp ecx, 0x10
    jne .Lencode_bad
    mov r12d, eax
    mov edi, eax
    and edi, 15
    xor esi, esi
    call native_rex
    jc .Lencode_bad
    and r12d, 7
    or r12d, r13d
    mov [rbx], r12b
    inc rbx
    jmp .Lencode_done

.ifdef INVARIANT_NATIVE_INCLUDE
.Lencode_stack_immediate:
    cmp r13b, 0x50
    jne .Lencode_bad
    mov rdi, r14
    mov rsi, r15
    call native_encode_value
    jc .Lencode_bad
    mov ecx, 0x80000000
    cmp rax, rcx
    ja .Lencode_bad
    test edx, edx
    jz .Lencode_stack_signed
    neg rax
.Lencode_stack_signed:
    movsxd rdx, eax
    cmp rax, rdx
    jne .Lencode_bad
    movsx edx, al
    cmp edx, eax
    jne .Lencode_stack_imm32
    mov byte ptr [rbx], 0x6a
    mov [rbx + 1], al
    add rbx, 2
    jmp .Lencode_done
.Lencode_stack_imm32:
    mov byte ptr [rbx], 0x68
    mov [rbx + 1], eax
    add rbx, 5
    jmp .Lencode_done
.endif

.Lencode_increment:
    mov rdi, r14
    mov rsi, r15
    call native_register
    jc .Lencode_increment_memory
    mov r12d, eax
    and eax, 0x30
    cmp eax, 0x30
    jne .Lencode_increment_register
    dec r13b
.Lencode_increment_register:
    xor r15d, r15d
    jmp .Lencode_register_group
.Lencode_increment_memory:
    call native_memory
    jc .Lencode_bad
    xor r15d, r15d
.Lencode_memory_group:
    test ecx, ecx
    jz .Lencode_bad

    # Supply the explicit width and /0 or /1 as the emitter's reg field.
    mov r12d, r13d
    shr r12d, 11
    and r12d, 7
    cmp ecx, 32
    je .Lencode_memory_with_suffix
    cmp ecx, 64
    je .Lencode_increment_qword
    cmp ecx, 16
    je .Lencode_increment_word
    # The group extension is not an actual byte register. Select the
    # opcode here so extension codes 4..7 never force a bare REX.
    dec r13b
    xor ecx, ecx
    jmp .Lencode_memory_with_suffix
.Lencode_increment_qword:
    or r12d, 0x10
    jmp .Lencode_memory_with_suffix
.Lencode_increment_word:
    or r12d, 0x20
    jmp .Lencode_memory_with_suffix

.Lencode_pair:
    mov [rsp + NAS_INSTRUCTION_BYTES + 16], ecx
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
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp ecx, 12
    je .Lencode_imul
.ifdef INVARIANT_NATIVE_KERNEL
    cmp ecx, 18
    je .Lencode_bit_operation
    cmp ecx, 19
    je .Lencode_movabs
    cmp r13b, 0x89
    je .Lencode_control_operands
.Lencode_general_pair:
.endif
    cmp ecx, 13
    je .Lencode_port
    cmp ecx, 15
    je .Lencode_rotate
.endif
    cmp dword ptr [rsp + NAS_INSTRUCTION_BYTES + 16], 8
    je .Lencode_shift
    ja .Lencode_extend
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
    test ecx, 0x30
    jnz .Lencode_bad
    mov ecx, r12d
    and ecx, 0x30
    cmp ecx, 0x30
    jne .Lencode_register_pair
    dec r13b
.Lencode_register_pair:
    mov r14d, eax
    mov edi, r12d
    mov esi, eax
    call native_rex
    jc .Lencode_bad
    mov [rbx], r13b
    and r12d, 7
    and r14d, 7
    lea eax, [r12 + r14 * 8 + 0xc0]
    mov [rbx + 1], al
    add rbx, 2
    jmp .Lencode_done

.ifdef INVARIANT_NATIVE_INCLUDE
.Lencode_imul:
    call native_raw_register_pair
    jc .Lencode_bad
.ifdef INVARIANT_NATIVE_KERNEL
    mov edx, eax
    xor edx, r12d
    test edx, 0x30
    jnz .Lencode_bad
    cmp eax, 31
    ja .Lencode_bad
.else
    cmp r12d, 16
    jb .Lencode_bad
    cmp r12d, 31
    ja .Lencode_bad
    cmp eax, 16
    jb .Lencode_bad
    cmp eax, 31
    ja .Lencode_bad
.endif
    mov r14d, eax
    mov edi, eax
    mov esi, r12d
    call native_rex
    and r14d, 7
    and r12d, 7
    lea eax, [r14 + r12 * 8 + 0xc0]
.ifdef INVARIANT_NATIVE_KERNEL
    mov byte ptr [rbx], 0x0f
    mov [rbx + 1], r13b
.else
    mov word ptr [rbx], 0xaf0f
.endif
    mov [rbx + 2], al
    add rbx, 3
    jmp .Lencode_done
.ifdef INVARIANT_NATIVE_KERNEL
.Lencode_bit_operation:
    call native_register
    jnc .Lencode_bit_immediate
    call native_memory
    jc .Lencode_bad
    cmp ecx, 64
    jne .Lencode_bad
    mov [rsp + NAS_INSTRUCTION_BYTES], eax
    mov [rsp + NAS_INSTRUCTION_BYTES + 4], edx
    mov [rsp + NAS_INSTRUCTION_BYTES + 12], r8d
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jc .Lencode_bad
    cmp eax, 16
    jb .Lencode_bad
    cmp eax, 31
    ja .Lencode_bad
    mov r12d, eax
    mov eax, [rsp + NAS_INSTRUCTION_BYTES]
    mov edx, [rsp + NAS_INSTRUCTION_BYTES + 4]
    mov r8d, [rsp + NAS_INSTRUCTION_BYTES + 12]
    mov ecx, 64
    or r13d, NAS_OPCODE_ESCAPE
    jmp .Lencode_memory
.Lencode_bit_immediate:
    cmp eax, 31
    ja .Lencode_bad
    mov r12d, eax
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jnc .Lencode_bit_register
    call native_encode_value
    jc .Lencode_bad
    test edx, edx
    jnz .Lencode_bad
    cmp rax, 255
    ja .Lencode_bad
    mov r14d, eax
    mov edi, r12d
    xor esi, esi
    call native_rex
    mov word ptr [rbx], 0xba0f
    movzx eax, r13b
    add al, 0x3d
    and r12d, 7
    or eax, r12d
    mov [rbx + 2], al
    mov [rbx + 3], r14b
    add rbx, 4
    jmp .Lencode_done

.Lencode_bit_register:
    cmp eax, 31
    ja .Lencode_bad
    mov edx, eax
    xor edx, r12d
    test edx, 0x10
    jnz .Lencode_bad
    mov r14d, eax
    mov edi, r12d
    mov esi, eax
    call native_rex
    and r12d, 7
    and r14d, 7
    lea eax, [r12 + r14 * 8 + 0xc0]
    mov byte ptr [rbx], 0x0f
    mov [rbx + 1], r13b
    mov [rbx + 2], al
    add rbx, 3
    jmp .Lencode_done

.Lencode_movabs:
    call native_register
    jc .Lencode_bad
    lea edx, [rax - 16]
    cmp edx, 15
    ja .Lencode_bad
    mov r12d, eax
    mov rdi, r14
    mov rsi, r15
    call native_trim
    mov r13b, 0x89
    jmp .Lencode_move_literal

.Lencode_control_operands:
    call native_segment_name
    jnc .Lencode_to_segment
    call native_control_name
    jnc .Lencode_to_control
    push rdi
    push rsi
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_control_name
    pop rsi
    pop rdi
    jc .Lencode_control_fallback
    mov r12d, eax
    mov r13b, 0x20
    jmp .Lencode_control_gpr
.Lencode_to_control:
    mov r12d, eax
    mov r13b, 0x22
    mov rdi, r14
    mov rsi, r15
    call native_trim
.Lencode_control_gpr:
    call native_register
    jc .Lencode_bad
    sub eax, 16
    cmp eax, 15
    ja .Lencode_bad
    test eax, 8
    jz .Lencode_control_opcode
    mov byte ptr [rbx], 0x41
    inc rbx
.Lencode_control_opcode:
    and eax, 7
    lea eax, [rax + r12 * 8 + 0xc0]
    mov byte ptr [rbx], 0x0f
    mov [rbx + 1], r13b
    mov [rbx + 2], al
    add rbx, 3
    jmp .Lencode_done
.Lencode_control_fallback:
    mov ecx, 3
    jmp .Lencode_general_pair

.Lencode_to_segment:
    mov r12d, eax
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jc .Lencode_bad
    sub eax, 32
    cmp eax, 15
    ja .Lencode_bad
    mov byte ptr [rbx], 0x66
    inc rbx
    test eax, 8
    jz .Lencode_segment_opcode
    mov byte ptr [rbx], 0x41
    inc rbx
.Lencode_segment_opcode:
    and eax, 7
    lea eax, [rax + r12 * 8 + 0xc0]
    mov byte ptr [rbx], 0x8e
    mov [rbx + 1], al
    add rbx, 2
    jmp .Lencode_done

# CS is never a destination for MOV. The index is the segment encoding.
native_segment_name:
    lea rax, [rdi + 2]
    cmp rax, rsi
    jne .Lsegment_name_bad
    mov ax, [rdi]
    or ax, 0x2020
    lea r8, [rip + native_segment_names]
    xor ecx, ecx
.Lsegment_name_next:
    cmp ax, [r8 + rcx * 2]
    je .Lsegment_name_ok
    inc ecx
    cmp ecx, 6
    jb .Lsegment_name_next
.Lsegment_name_bad:
    stc
    ret
.Lsegment_name_ok:
    mov eax, ecx
    clc
    ret

native_segment_names:
    .ascii "es\0\0ssdsfsgs"

# RDI..RSI is a trimmed name. This profile admits CR0, CR2, and CR3.
native_control_name:
    lea rax, [rdi + 3]
    cmp rax, rsi
    jne .Lcontrol_name_bad
    mov ax, [rdi]
    or ax, 0x2020
    cmp ax, 0x7263
    jne .Lcontrol_name_bad
    movzx eax, byte ptr [rdi + 2]
    sub eax, '0'
    jz .Lcontrol_name_ok
    sub eax, 2
    cmp eax, 1
    ja .Lcontrol_name_bad
    add eax, 2
.Lcontrol_name_ok:
    clc
    ret
.Lcontrol_name_bad:
    stc
    ret

.endif
.Lencode_port:
.ifdef INVARIANT_NATIVE_KERNEL
    cmp r13b, 0xee
    jne .Lencode_port_register
    call native_register
    jnc .Lencode_port_register
    call native_encode_value
    jc .Lencode_bad
    test edx, edx
    jnz .Lencode_bad
    cmp rax, 255
    ja .Lencode_bad
    mov r12d, eax
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jc .Lencode_bad
    cmp eax, 0x30  # AL
    jne .Lencode_bad
    mov byte ptr [rbx], 0xe6
    mov [rbx + 1], r12b
    add rbx, 2
    jmp .Lencode_done
.Lencode_port_register:
.endif
    call native_raw_register_pair
    jc .Lencode_bad
    cmp r13b, 0xee
    jne .Lencode_port_in
    xchg eax, r12d
.Lencode_port_in:
    cmp r12d, 0x30  # AL
    jne .Lencode_bad
    cmp eax, 0x22  # DX
    jne .Lencode_bad
    mov [rbx], r13b
    inc rbx
    jmp .Lencode_done
.Lencode_rotate:
    call native_register
    jc .Lencode_bad
    jmp .Lencode_shift_register

native_raw_register_pair:
    sub rsp, 8
    call native_register
    jc .Lraw_register_pair_return
    mov r12d, eax
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
.Lraw_register_pair_return:
    lea rsp, [rsp + 8]
    ret
.endif

.Lencode_left_memory:
.ifdef INVARIANT_NATIVE_KERNEL
    cmp r13b, 0x87
    je .Lencode_parse_left_memory
.endif
    cmp r13b, 0x89
    je .Lencode_parse_left_memory
    test r13d, 0xff00
    jz .Lencode_bad
.Lencode_parse_left_memory:
    call native_memory
    jc .Lencode_bad
    # Keep operands beyond the space reserved for the encoded instruction.
    mov [rsp + NAS_INSTRUCTION_BYTES], eax
    mov [rsp + NAS_INSTRUCTION_BYTES + 4], edx
    mov [rsp + NAS_INSTRUCTION_BYTES + 8], ecx
    mov [rsp + NAS_INSTRUCTION_BYTES + 12], r8d
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jc .Lencode_memory_literal
.ifdef INVARIANT_NATIVE_KERNEL
    cmp r13b, 0x87
    je .Lencode_memory_register
.endif
    cmp r13b, 0x89
    je .Lencode_memory_register
    cmp r13b, 0x39
    jne .Lencode_bad
.Lencode_memory_register:
    mov r12d, eax
    mov eax, [rsp + NAS_INSTRUCTION_BYTES]
    mov edx, [rsp + NAS_INSTRUCTION_BYTES + 4]
    mov ecx, [rsp + NAS_INSTRUCTION_BYTES + 8]
    mov r8d, [rsp + NAS_INSTRUCTION_BYTES + 12]
    jmp .Lencode_memory

.Lencode_memory_literal:
.ifdef INVARIANT_NATIVE_KERNEL
    cmp r13b, 0x87
    je .Lencode_bad
.endif
    # An immediate cannot infer the memory width.
    mov ecx, [rsp + NAS_INSTRUCTION_BYTES + 8]
    test ecx, ecx
    jz .Lencode_bad

    # Reuse the memory encoder with the opcode extension as its reg
    # field. Only the width bit can contribute to REX from this field.
    mov r12d, r13d
    shr r12d, 11
    and r12d, 7
    cmp ecx, 64
    jne .Lencode_memory_prepare_literal
    or r12d, 16
.Lencode_memory_prepare_literal:
    call .Lencode_prepare_immediate
    jc .Lencode_bad
    cmp dword ptr [rsp + NAS_INSTRUCTION_BYTES + 8], 16
    jne .Lencode_memory_immediate
    mov byte ptr [rbx], 0x66
    inc rbx
.Lencode_memory_immediate:
    mov eax, [rsp + NAS_INSTRUCTION_BYTES]
    mov edx, [rsp + NAS_INSTRUCTION_BYTES + 4]
    mov r8d, [rsp + NAS_INSTRUCTION_BYTES + 12]
    xor ecx, ecx  # The explicit width already set the prefix and REX.W.
    jmp .Lencode_memory_with_suffix

.Lencode_shift:
    call native_register
    jc .Lencode_shift_memory
.Lencode_shift_register:
    mov r12d, eax
    call .Lencode_shift_count
    jc .Lencode_bad
    mov eax, r12d
    and eax, 0x30
    cmp eax, 0x30
    jne .Lencode_register_group
    dec r13b
    jmp .Lencode_register_group
.Lencode_shift_memory:
    call native_memory
    jc .Lencode_bad
    mov [rsp + NAS_INSTRUCTION_BYTES], eax
    mov [rsp + NAS_INSTRUCTION_BYTES + 4], edx
    mov [rsp + NAS_INSTRUCTION_BYTES + 8], ecx
    mov [rsp + NAS_INSTRUCTION_BYTES + 12], r8d
    call .Lencode_shift_count
    jc .Lencode_bad
    mov eax, [rsp + NAS_INSTRUCTION_BYTES]
    mov edx, [rsp + NAS_INSTRUCTION_BYTES + 4]
    mov ecx, [rsp + NAS_INSTRUCTION_BYTES + 8]
    mov r8d, [rsp + NAS_INSTRUCTION_BYTES + 12]
    jmp .Lencode_memory_group

.Lencode_extend:
    call native_register
    jc .Lencode_bad
    mov r12d, eax
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_register
    jc .Lencode_extend_memory
    mov r14d, eax
    mov ecx, eax
    call native_register_width
    call .Lencode_extend_width
    jc .Lencode_bad
    mov edi, r14d
    mov esi, r12d
    call native_rex_mixed
    jc .Lencode_bad
    and r14d, 7
    and r12d, 7
    lea eax, [r14 + r12 * 8 + 0xc0]
    call native_emit_opcode
    mov [rbx], al
    inc rbx
    jmp .Lencode_done
.Lencode_extend_memory:
    call native_memory
    jc .Lencode_bad
    test ecx, ecx
    jnz .Lencode_extend_memory_width
    cmp r13b, 0x63
    jne .Lencode_bad
    mov ecx, 32  # MOVSXD can infer the dword source.
.Lencode_extend_memory_width:
    call .Lencode_extend_width
    jc .Lencode_bad
    xor ecx, ecx  # Validate the source above, then encode the destination width.
    jmp .Lencode_memory

.Lencode_right_nonregister:
.ifdef INVARIANT_NATIVE_KERNEL
    cmp r13b, 0x87
    je .Lencode_parse_right_memory
    cmp r13b, 0x09
    je .Lencode_extra_memory
    cmp r13b, 0x29
    je .Lencode_extra_memory
    cmp r13b, 0x21
    je .Lencode_extra_memory
    cmp r13b, 0x01
    jne .Lencode_standard_memory
.Lencode_extra_memory:
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    je .Lencode_parse_right_memory
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
    je .Lencode_parse_right_memory
.Lencode_standard_memory:
.endif
    cmp r13b, 0x89
    je .Lencode_parse_right_memory
    cmp r13b, 0x39
    je .Lencode_parse_right_memory
    cmp r13b, 0x8d
    jne .Lencode_alu_literal
.Lencode_parse_right_memory:
    call native_memory
    jc .Lencode_move_literal
    cmp r13b, 0x8d
    jne .Lencode_memory_read
    cmp r12d, 32
    jae .Lencode_bad
    jmp .Lencode_memory
.Lencode_memory_read:
.ifdef INVARIANT_NATIVE_KERNEL
    # XCHG has no separate register-destination opcode.
    cmp r13b, 0x87
    je .Lencode_memory
.endif
    or r13b, 2  # Select the register-destination form.
.Lencode_memory:
    xor r15d, r15d
.Lencode_memory_with_suffix:
    call native_emit_memory
    jc .Lencode_bad
    test edx, edx
    jz .Lencode_memory_tail
    mov r12d, r15d
    jmp .Lencode_rel32_with_suffix
.Lencode_memory_tail:
    test r15d, r15d
    jnz .Lencode_store_immediate
    jmp .Lencode_done

.Lencode_move_literal:
    cmp r13b, 0x89
    jne .Lencode_alu_literal
    cmp r12d, 32
    jae .Lencode_move_narrow_literal
    call native_encode_value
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
    jc .Lencode_bad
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
    jmp .Lencode_done

.Lencode_move_narrow_literal:
    mov ecx, r12d
    call native_register_width
    call .Lencode_prepare_immediate
    jc .Lencode_bad
    mov edi, r12d
    xor esi, esi
    call native_rex
    jc .Lencode_bad
    and r12d, 7
    mov eax, 0xb8
    cmp r15d, 1
    jne .Lencode_move_narrow_opcode
    mov eax, 0xb0
.Lencode_move_narrow_opcode:
    or eax, r12d
    mov [rbx], al
    inc rbx
    jmp .Lencode_store_immediate

.Lencode_alu_literal:
    test r13d, 0xff00
    jz .Lencode_bad
    mov ecx, r12d
    call native_register_width
    call .Lencode_prepare_immediate
    jc .Lencode_bad
.Lencode_register_group:
    mov edi, r12d
    xor esi, esi
    call native_rex
    jc .Lencode_bad
    mov eax, r13d
    shr eax, 8
    and r12d, 7
    or eax, r12d
    mov [rbx], r13b
    mov [rbx + 1], al
    add rbx, 2
    test r15d, r15d
    jz .Lencode_done
.Lencode_store_immediate:
    cmp r15d, 1
    je .Lencode_store_imm8
    cmp r15d, 2
    je .Lencode_store_imm16
    mov [rbx], r14d
    add rbx, 4
    jmp .Lencode_done
.Lencode_store_imm8:
    mov [rbx], r14b
    inc rbx
    jmp .Lencode_done
.Lencode_store_imm16:
    mov [rbx], r14w
    add rbx, 2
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

# Consume a count from the RHS span in R14..R15. Keep the nonbyte
# opcode in R13B; an immediate count other than one sets R15D to one.
.Lencode_shift_count:
    mov rdi, r14
    mov rsi, r15
    call native_trim
    call native_word_key
    jc .Lencode_shift_literal
    cmp eax, 0x6c63  # cl
    jne .Lencode_shift_literal
    mov r13b, 0xd3
    xor r15d, r15d
    ret
.Lencode_shift_literal:
    call native_encode_value
    jc .Lencode_shift_bad
    cmp rax, 255
    ja .Lencode_shift_bad
    test edx, edx
    jz .Lencode_shift_valid
    test eax, eax
    jnz .Lencode_shift_bad
.Lencode_shift_valid:
    cmp eax, 1
    jne .Lencode_shift_imm8
    mov r13b, 0xd1
    xor r15d, r15d
    ret
.Lencode_shift_imm8:
    mov r13b, 0xc1
    mov r14d, eax
    mov r15d, 1
    clc
    ret
.Lencode_shift_bad:
    stc
    ret

# ECX is the source width. Keep the destination register ID in R12D and
# select the byte or word source opcode in R13 for MOVZX/MOVSX.
.Lencode_extend_width:
    cmp r13b, 0x63
    je .Lencode_extend_dword
    cmp r12d, 48
    jae .Lencode_extend_bad
    or r13d, NAS_OPCODE_ESCAPE
    cmp ecx, 8
    je .Lencode_extend_ok
    cmp ecx, 16
    jne .Lencode_extend_bad
    cmp r12d, 32
    jae .Lencode_extend_bad
    inc r13b
    jmp .Lencode_extend_ok
.Lencode_extend_dword:
    cmp ecx, 32
    jne .Lencode_extend_bad
    cmp r12d, 16
    jb .Lencode_extend_bad
    cmp r12d, 32
    jae .Lencode_extend_bad
.Lencode_extend_ok:
    clc
    ret
.Lencode_extend_bad:
    stc
    ret

# Emit the opcode selected in R13, including its optional 0F escape.
native_emit_opcode:
    test r13d, NAS_OPCODE_ESCAPE
    jz .Lnative_opcode_byte
    mov byte ptr [rbx], 0x0f
    inc rbx
.Lnative_opcode_byte:
    mov [rbx], r13b
    inc rbx
    ret

# ECX is the operand width. R13B selects the opcode while the upper
# byte retains its extension. Return the bits in R14D and size in R15D.
.Lencode_prepare_immediate:
    push rcx
    call native_encode_value
    pop rcx
    jc .Lencode_immediate_bad
    mov r9d, ecx
    cmp ecx, 64
    jne .Lencode_immediate_width
    mov ecx, 32
.Lencode_immediate_width:
    mov r8d, 1
    shl r8, cl
    test edx, edx
    jz .Lencode_immediate_positive
    shr r8, 1
    cmp rax, r8
    ja .Lencode_immediate_bad
    neg eax
    jmp .Lencode_immediate_opcode
.Lencode_immediate_positive:
    cmp r9d, 64
    jne .Lencode_immediate_maximum
    shr r8, 1  # Qword forms sign-extend the encoded dword.
.Lencode_immediate_maximum:
    dec r8
    cmp rax, r8
    ja .Lencode_immediate_bad
.Lencode_immediate_opcode:
    mov r14d, eax
    mov r15d, ecx
    shr r15d, 3
    cmp r13b, 0x89
    je .Lencode_immediate_mov
    cmp r13b, 0x85
    je .Lencode_immediate_test
    mov r13b, 0x80
    cmp ecx, 8
    je .Lencode_immediate_ok
    mov r13b, 0x81
    movsx eax, r14b
    cmp ecx, 16
    jne .Lencode_immediate_sign_check
    movsx r14d, r14w
.Lencode_immediate_sign_check:
    cmp eax, r14d
    jne .Lencode_immediate_ok
    mov r13b, 0x83
    mov r15d, 1
    jmp .Lencode_immediate_ok
.Lencode_immediate_mov:
    mov r13b, 0xc7
    jmp .Lencode_immediate_byte_variant
.Lencode_immediate_test:
    mov r13b, 0xf7
.Lencode_immediate_byte_variant:
    cmp ecx, 8
    jne .Lencode_immediate_ok
    dec r13b
.Lencode_immediate_ok:
    clc
    ret
.Lencode_immediate_bad:
    stc
    ret

# EDI and ESI encode the r/m and reg fields. Address-only r/m fields
# have no width bits. The indexed entry also receives REX.X in EDX.
native_rex_mixed:
    xor edx, edx
    mov ecx, esi
    jmp .Lnative_rex_class
native_rex:
    xor edx, edx
native_rex_indexed:
    mov ecx, edi
    or ecx, esi
.Lnative_rex_class:
    and ecx, 0x30
    cmp ecx, 0x20
    jne .Lnative_rex_width
    mov byte ptr [rbx], 0x66
    inc rbx
.Lnative_rex_width:
    xor eax, eax
    cmp ecx, 0x10
    sete al
    shl eax, 3
    mov ecx, edi
    and ecx, 8
    shr ecx, 3
    or eax, ecx
    mov ecx, esi
    and ecx, 8
    shr ecx, 1
    or eax, ecx
    or eax, edx
    jnz .Lnative_rex_required

    # SPL/BPL/SIL/DIL use codes 4 through 7 only in the presence of REX.
    lea ecx, [rdi - 52]
    cmp ecx, 3
    jbe .Lnative_rex_required
    lea ecx, [rsi - 52]
    cmp ecx, 3
    ja .Lnative_rex_done
.Lnative_rex_required:
    or edi, esi
    test edi, 0x80  # AH/CH/DH/BH cannot occur in a REX instruction.
    jnz .Lnative_rex_bad
    or al, 0x40
    mov [rbx], al
    inc rbx
.Lnative_rex_done:
    clc
    ret
.Lnative_rex_bad:
    stc
    ret

# ECX carries a register ID on entry and its width in bits on return.
native_register_width:
    shr ecx, 4
    and ecx, 3
    lea r9, [rip + native_register_widths]
    movzx ecx, byte ptr [r9 + rcx]
    ret

# Return a register with the hardware ID in the low nibble, a width
# class in bits 4..5, and bit 7 marking a high-byte register.
# Keep the input span intact for the literal and memory parsers.
native_register:
    call native_word_key
    jc .Lnative_register_bad
    lea rdx, [rip + native_register_names]
    xor ecx, ecx
.Lnative_register_lookup:
    cmp eax, [rdx + rcx * 4]
    je .Lnative_register_found
    inc ecx
    cmp ecx, NAS_REGISTER_NAMES
    jb .Lnative_register_lookup
.Lnative_register_bad:
    stc
    ret
.Lnative_register_found:
    mov eax, ecx
    cmp eax, 64
    jb .Lnative_register_done
    add eax, 0x74  # The four high-byte entries use hardware IDs 4..7.
.Lnative_register_done:
    clc
    ret

# Pack a bounded ASCII token for the case-insensitive tables.
native_mnemonic_key:
    mov edx, 5
    jmp .Lnative_key_size
native_word_key:
    mov edx, 3
.Lnative_key_size:
    mov r8, rsi
    sub r8, rdi
    dec r8
    cmp r8, rdx
    ja .Lnative_key_bad
    mov edx, r8d
    xor r8d, r8d
.Lnative_key_byte:
    shl r8, 8
    movzx eax, byte ptr [rdi + rdx]
    cmp al, 'A'
    jb .Lnative_key_pack
    cmp al, 'Z'
    ja .Lnative_key_pack
    or al, 32
.Lnative_key_pack:
    or r8, rax
    dec edx
    jns .Lnative_key_byte
    mov rax, r8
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
.ifdef INVARIANT_NATIVE_INCLUDE
    mov r10d, [NAS_METADATA + NAS_CONST_BASE]
.else
    mov r10d, NAS_METADATA + NAS_CONSTANTS
.endif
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

# Raw operands may use expressions. Keep their evaluator separate from
# the primitive used to parse each expression atom.
native_encode_value:
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
    je .Lencode_expression_value
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], 0
    jns native_operand_value
.Lencode_expression_value:
    sub rsp, 8
.ifdef INVARIANT_NATIVE_KERNEL
    lea rax, [rdi + 7]
    cmp rax, rsi
    jae .Lencode_value_eval
    mov edx, [rdi]
    or edx, 0x20202020
    cmp edx, 0x7366666f  # offs
    jne .Lencode_value_eval
    mov dx, [rdi + 4]
    or dx, 0x2020
    cmp dx, 0x7465  # et
    jne .Lencode_value_eval
    mov dl, [rdi + 6]
    cmp dl, ' '
    je .Lencode_value_qualified
    cmp dl, 9
    jne .Lencode_value_eval
.Lencode_value_qualified:
    mov rdi, rax
.Lencode_value_eval:
.endif
    call native_eval_constant
    lea rsp, [rsp + 8]
    jc .Loperand_value_return
    jmp .Loperand_value_signed
.endif

# Keep the immediate encoder's original sign-and-magnitude interface.
native_operand_value:
.ifdef INVARIANT_NATIVE_INCLUDE
    sub rsp, 8
.endif
    call native_find_constant
.ifdef INVARIANT_NATIVE_INCLUDE
    lea rsp, [rsp + 8]
.endif
    jc native_immediate
.Loperand_value_signed:
    xor edx, edx
    test rax, rax
    jns .Loperand_value_done
    neg rax
    mov edx, 1
.Loperand_value_done:
    clc
.Loperand_value_return:
    ret

# Evaluate RDI..RSI using a shared cursor. Recursion is bounded by eight
# groups and increasing precedence. Equal precedence stays in the same
# frame, so long left-associative chains use constant stack.
.ifdef INVARIANT_NATIVE_INCLUDE
native_eval_extended_constant:
    push r15
    mov r15d, 1
    jmp .Lequ_enter
native_eval_constant:
    push r15
    xor r15d, r15d
.Lequ_enter:
.else
native_eval_constant:
.endif
    push r12
    push r13
    push r14
.ifdef INVARIANT_NATIVE_INCLUDE
    sub rsp, 8
.endif
    mov r12, rdi
    mov r13, rsi
    xor r14d, r14d
    mov ecx, 1
    mov edx, 1
    call native_equ_expression
    jc .Lequ_done
    cmp r12, r13
    je .Lequ_done
    stc
.Lequ_done:
.ifdef INVARIANT_NATIVE_INCLUDE
    lea rsp, [rsp + 8]
.endif
    pop r14
    pop r13
    pop r12
.ifdef INVARIANT_NATIVE_INCLUDE
    pop r15
.endif
    ret

# ECX is the minimum operator precedence. EDX allows an attached literal
# sign on the first operand. Stop before any lower precedence operator.
native_equ_expression:
    push rbx
    push rbp
.ifdef INVARIANT_NATIVE_INCLUDE
    sub rsp, 8
    mov byte ptr [rsp + 4], 0
.endif
    mov ebp, ecx
    call native_equ_primary
    jc .Lequ_expression_done
    mov rbx, rax
.Lequ_operator:
    call native_equ_operator
    cmp eax, ebp
    jb .Lequ_expression_ok
    add r12, rcx
.ifdef INVARIANT_NATIVE_INCLUDE
    mov [rsp], edx
    cmp eax, 3
    ja .Lequ_rhs_arithmetic
    jb .Lequ_rhs_logical
    cmp byte ptr [rsp + 4], 0
    jne .Lequ_expression_bad
    mov byte ptr [rsp + 4], 1
    jmp .Lequ_rhs_signed
.Lequ_rhs_logical:
    mov byte ptr [rsp + 4], 0
.Lequ_rhs_signed:
    mov edx, 1
    jmp .Lequ_rhs_call
.Lequ_rhs_arithmetic:
    xor edx, edx
.Lequ_rhs_call:
    lea ecx, [rax + 1]
    call native_equ_expression
    mov edx, [rsp]
    jc .Lequ_expression_done
    test dh, dh
    jnz .Lequ_extended_operator
.else
    push rdx
    lea ecx, [rax + 1]
    xor edx, edx
    call native_equ_expression
    pop rdx
    jc .Lequ_expression_done
.endif
    cmp dl, '*'
    je .Lequ_multiply
    cmp dl, '/'
    je .Lequ_divide
    cmp dl, '+'
    je .Lequ_add
    cmp dl, '-'
    je .Lequ_subtract
    cmp dl, '&'
    je .Lequ_and
    cmp dl, '|'
    je .Lequ_or
    cmp rax, 63
    ja .Lequ_expression_bad
    mov ecx, eax
    cmp dl, '>'
    je .Lequ_shift_right
    mov rdx, rbx
    shl rbx, cl
    mov rax, rbx
    sar rax, cl
    cmp rax, rdx
    jne .Lequ_expression_bad
    jmp .Lequ_operator
.Lequ_shift_right:
    sar rbx, cl
    jmp .Lequ_operator
.Lequ_multiply:
    imul rbx, rax
    jo .Lequ_expression_bad
    jmp .Lequ_operator
.Lequ_divide:
    test rax, rax
    jz .Lequ_expression_bad
    cmp rax, -1
    jne .Lequ_divide_do
    movabs rdx, 0x8000000000000000
    cmp rbx, rdx
    je .Lequ_expression_bad
.Lequ_divide_do:
    mov rcx, rax
    mov rax, rbx
    cqo
    idiv rcx
    mov rbx, rax
    jmp .Lequ_operator
.Lequ_add:
    add rbx, rax
    jo .Lequ_expression_bad
    jmp .Lequ_operator
.Lequ_subtract:
    sub rbx, rax
    jo .Lequ_expression_bad
    jmp .Lequ_operator
.Lequ_and:
    and rbx, rax
    jmp .Lequ_operator
.Lequ_or:
    or rbx, rax
    jmp .Lequ_operator
.ifdef INVARIANT_NATIVE_INCLUDE
.Lequ_extended_operator:
    cmp dl, '|'
    je .Lequ_boolean_or
    cmp dl, '&'
    je .Lequ_boolean_and
    cmp rbx, rax
    setg cl
    setl ch
    sete al
    cmp dl, '='
    je .Lequ_comparison_result
    cmp dl, '!'
    jne .Lequ_ordered_comparison
    xor al, 1
    jmp .Lequ_comparison_result
.Lequ_ordered_comparison:
    cmp dl, '<'
    jne .Lequ_order_result
    mov cl, ch
.Lequ_order_result:
    cmp dh, '='
    jne .Lequ_order_strict
    or cl, al
.Lequ_order_strict:
    mov al, cl
.Lequ_comparison_result:
    movzx ebx, al
    neg rbx
    jmp .Lequ_operator
.Lequ_boolean_or:
    test rbx, rbx
    setne bl
    test rax, rax
    setne al
    or bl, al
    jmp .Lequ_boolean_result
.Lequ_boolean_and:
    test rbx, rbx
    setne bl
    test rax, rax
    setne al
    and bl, al
.Lequ_boolean_result:
    movzx ebx, bl
    jmp .Lequ_operator
.endif
.Lequ_expression_ok:
    mov rax, rbx
    clc
    jmp .Lequ_expression_done
.Lequ_expression_bad:
    stc
.Lequ_expression_done:
.ifdef INVARIANT_NATIVE_INCLUDE
    lea rsp, [rsp + 8]
.endif
    pop rbp
    pop rbx
    ret

# Consume one literal, constant name, or grouped expression.
native_equ_primary:
.ifdef INVARIANT_NATIVE_INCLUDE
    sub rsp, 8
    mov dword ptr [rsp], 0
.Lequ_unary_next:
.endif
    call native_equ_space
    cmp r12, r13
    jae .Lequ_primary_bad
    mov rdi, r12
    mov al, [r12]
.ifdef INVARIANT_NATIVE_INCLUDE
    test r15d, r15d
    jz .Lequ_primary_token
    cmp al, '!'
    jne .Lequ_primary_token
    cmp dword ptr [rsp], 8
    jae .Lequ_primary_bad
    inc r12
    inc dword ptr [rsp]
    jmp .Lequ_unary_next
.Lequ_primary_token:
    cmp al, 39  # apostrophe
    jne .Lequ_primary_other
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
    je .Lequ_character
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], 0
    jns .Lequ_primary_bad
.Lequ_character:
    lea rdx, [r12 + 3]
    cmp rdx, r13
    ja .Lequ_primary_bad
    cmp byte ptr [r12 + 2], 39
    jne .Lequ_primary_bad
    movzx eax, byte ptr [r12 + 1]
    lea ecx, [rax - 0x20]
    cmp ecx, 0x5e
    ja .Lequ_primary_bad
    mov r12, rdx
    jmp .Lequ_primary_result
.Lequ_primary_other:
.endif
    cmp al, '('
    je .Lequ_group
    cmp al, '+'
    je .Lequ_literal_sign
    cmp al, '-'
    jne .Lequ_scan_term
.Lequ_literal_sign:
    test edx, edx
    jz .Lequ_primary_bad
    inc r12
.Lequ_scan_term:
    cmp r12, r13
    jae .Lequ_read_term
    mov al, [r12]
    cmp al, ' '
    je .Lequ_read_term
    cmp al, 9
    je .Lequ_read_term
    cmp al, '('
    je .Lequ_read_term
    cmp al, ')'
    je .Lequ_read_term
    cmp al, '*'
    je .Lequ_read_term
    cmp al, '/'
    je .Lequ_read_term
    cmp al, '+'
    je .Lequ_read_term
    cmp al, '-'
    je .Lequ_read_term
    cmp al, '<'
    je .Lequ_read_term
    cmp al, '>'
    je .Lequ_read_term
    cmp al, '&'
    je .Lequ_read_term
    cmp al, '|'
    je .Lequ_read_term
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp al, '='
    je .Lequ_read_term
    cmp al, '!'
    je .Lequ_read_term
.endif
    inc r12
    jmp .Lequ_scan_term
.Lequ_read_term:
    mov rsi, r12
.ifdef INVARIANT_NATIVE_INCLUDE
    call native_equ_term
    jc .Lequ_primary_return
    jmp .Lequ_primary_result
.else
    jmp native_equ_term
.endif
.Lequ_group:
    cmp r14d, 8
    je .Lequ_primary_bad
    inc r12
    inc r14d
    mov ecx, 1
    mov edx, 1
    call native_equ_expression
    dec r14d
    jc .Lequ_primary_bad
    cmp r12, r13
    jae .Lequ_primary_bad
    cmp byte ptr [r12], ')'
    jne .Lequ_primary_bad
    inc r12
.ifdef INVARIANT_NATIVE_INCLUDE
.Lequ_primary_result:
    cmp dword ptr [rsp], 0
    je .Lequ_primary_ok
    test rax, rax
    setz al
    movzx eax, al
    test byte ptr [rsp], 1
    jnz .Lequ_primary_ok
    xor eax, 1
.Lequ_primary_ok:
    clc
    jmp .Lequ_primary_return
.Lequ_primary_bad:
    stc
.Lequ_primary_return:
    lea rsp, [rsp + 8]
    ret
.else
    clc
    ret
.Lequ_primary_bad:
    stc
    ret
.endif

# Peek an operator after horizontal whitespace. Return precedence in
# EAX, byte count in ECX, and the operator in EDX. The opt-in parser
# tags comparisons and two-character logical operators in DH.
native_equ_operator:
.ifdef INVARIANT_NATIVE_INCLUDE
    sub rsp, 8
.endif
    call native_equ_space
.ifdef INVARIANT_NATIVE_INCLUDE
    lea rsp, [rsp + 8]
.endif
    xor eax, eax
    cmp r12, r13
    jae .Lequ_operator_done
    movzx edx, byte ptr [r12]
    mov ecx, 1
    cmp dl, '|'
    je .Lequ_precedence_or
    cmp dl, '&'
    je .Lequ_precedence_and
    cmp dl, '<'
    je .Lequ_precedence_shift
    cmp dl, '>'
    je .Lequ_precedence_shift
    cmp dl, '+'
    je .Lequ_precedence_add
    cmp dl, '-'
    je .Lequ_precedence_add
    cmp dl, '*'
    je .Lequ_precedence_multiply
    cmp dl, '/'
    je .Lequ_precedence_multiply
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dl, '='
    je .Lequ_precedence_equality
    cmp dl, '!'
    je .Lequ_precedence_equality
.endif
    ret
.Lequ_precedence_or:
.ifdef INVARIANT_NATIVE_INCLUDE
    test r15d, r15d
    jz .Lequ_bitwise_or
    lea r8, [r12 + 1]
    cmp r8, r13
    jae .Lequ_bitwise_or
    cmp byte ptr [r8], '|'
    jne .Lequ_bitwise_or
    mov dh, '|'
    mov ecx, 2
    mov eax, 1
    ret
.Lequ_bitwise_or:
    mov eax, 4
.else
    mov eax, 1
.endif
    ret
.Lequ_precedence_and:
.ifdef INVARIANT_NATIVE_INCLUDE
    test r15d, r15d
    jz .Lequ_bitwise_and
    lea r8, [r12 + 1]
    cmp r8, r13
    jae .Lequ_bitwise_and
    cmp byte ptr [r8], '&'
    jne .Lequ_bitwise_and
    mov dh, '&'
    mov ecx, 2
    mov eax, 2
    ret
.Lequ_bitwise_and:
    mov eax, 5
.else
    mov eax, 2
.endif
    ret
.Lequ_precedence_shift:
    lea r8, [r12 + 1]
    cmp r8, r13
.ifdef INVARIANT_NATIVE_INCLUDE
    jae .Lequ_precedence_order
    cmp dl, [r8]
    jne .Lequ_precedence_order
    mov ecx, 2
    mov eax, 6
    ret
.Lequ_precedence_order:
    test r15d, r15d
    jz .Lequ_operator_done
    mov eax, 3
    mov dh, 1
    cmp r8, r13
    jae .Lequ_operator_done
    cmp byte ptr [r8], '='
    jne .Lequ_operator_done
    jmp .Lequ_comparison_pair
.Lequ_precedence_equality:
    test r15d, r15d
    jz .Lequ_operator_done
    lea r8, [r12 + 1]
    cmp r8, r13
    jae .Lequ_operator_done
    cmp byte ptr [r8], '='
    jne .Lequ_operator_done
.Lequ_comparison_pair:
    mov dh, '='
    mov ecx, 2
    mov eax, 3
    ret
.else
    jae .Lequ_operator_done
    cmp dl, [r8]
    jne .Lequ_operator_done
    mov ecx, 2
    mov eax, 3
    ret
.endif
.Lequ_precedence_add:
.ifdef INVARIANT_NATIVE_INCLUDE
    mov eax, 7
.else
    mov eax, 4
.endif
    ret
.Lequ_precedence_multiply:
.ifdef INVARIANT_NATIVE_INCLUDE
    mov eax, 8
.else
    mov eax, 5
.endif
.Lequ_operator_done:
    ret

native_equ_space:
    cmp r12, r13
    jae .Lequ_space_done
    cmp byte ptr [r12], ' '
    je .Lequ_space_next
    cmp byte ptr [r12], 9
    jne .Lequ_space_done
.Lequ_space_next:
    inc r12
    jmp native_equ_space
.Lequ_space_done:
    ret

native_equ_term:
.ifdef INVARIANT_NATIVE_INCLUDE
    # Bare hex in raw output and kernel-profile V2 can spell any 64-bit bit pattern.
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
.ifdef INVARIANT_NATIVE_KERNEL
    je .Lequ_wide_literal
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
.endif
    jne .Lequ_checked_term
.ifdef INVARIANT_NATIVE_KERNEL
.Lequ_wide_literal:
.endif
    lea rax, [rdi + 2]
    cmp rax, rsi
    jae .Lequ_checked_term
    mov ax, [rdi]
    or ah, 32
    cmp ax, 0x7830
    je native_immediate
.Lequ_checked_term:
.ifdef INVARIANT_NATIVE_KERNEL
    cmp dword ptr [NAS_METADATA + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lequ_unsigned_name
    cmp rdi, rsi
    jae .Lequ_unsigned_name
    movzx eax, byte ptr [rdi]
    cmp al, '-'
    je .Lequ_lookup_signed_name
    cmp al, '+'
    jne .Lequ_unsigned_name
.Lequ_lookup_signed_name:
    push rax
    inc rdi
    call native_find_constant
    lea rdi, [rdi - 1]
    pop rdx
    jc .Lequ_unsigned_name
    cmp dl, '-'
    jne .Lequ_term_ok
    neg rax
    jo .Lequ_term_bad
    jmp .Lequ_term_ok
.Lequ_unsigned_name:
.endif
    sub rsp, 8
.endif
    call native_operand_value
.ifdef INVARIANT_NATIVE_INCLUDE
    lea rsp, [rsp + 8]
.endif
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

# Eight-byte mnemonic key, encoding form, and up to two opcode bytes.
# ALU pairs and INC/DEC use the second byte for the group ModRM base.
.macro native_mnemonic word, form, first, second=0
.Lnative_mnemonic_name\@:
    .ascii "\word"
    .if (. - .Lnative_mnemonic_name\@) > 6
        .error "native mnemonic table name exceeds six bytes"
    .endif
    .zero 8 - (. - .Lnative_mnemonic_name\@)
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
    native_mnemonic add, 3, 0x01, 0xc0
    native_mnemonic or, 3, 0x09, 0xc8
    native_mnemonic and, 3, 0x21, 0xe0
    native_mnemonic sub, 3, 0x29, 0xe8
    native_mnemonic xor, 3, 0x31, 0xf0
    native_mnemonic cmp, 3, 0x39, 0xf8
    native_mnemonic test, 3, 0x85, 0xc0
    native_mnemonic inc, 7, 0xff, 0xc0
    native_mnemonic dec, 7, 0xff, 0xc8
    native_mnemonic shl, 8, 0, 0xe0
    native_mnemonic sal, 8, 0, 0xe0
    native_mnemonic shr, 8, 0, 0xe8
    native_mnemonic sar, 8, 0, 0xf8
    native_mnemonic movzx, 9, 0xb6
    native_mnemonic movsx, 9, 0xbe
    native_mnemonic movsxd, 9, 0x63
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
    native_mnemonic js, 5, 0x0f, 0x88
    native_mnemonic jns, 5, 0x0f, 0x89
    native_mnemonic jp, 5, 0x0f, 0x8a
    native_mnemonic jnp, 5, 0x0f, 0x8b
    native_mnemonic jpe, 5, 0x0f, 0x8a
    native_mnemonic jpo, 5, 0x0f, 0x8b
    native_mnemonic jl, 5, 0x0f, 0x8c
    native_mnemonic jge, 5, 0x0f, 0x8d
    native_mnemonic jle, 5, 0x0f, 0x8e
    native_mnemonic jg, 5, 0x0f, 0x8f
    native_mnemonic int, 6, 0xcd
.ifdef INVARIANT_NATIVE_INCLUDE
    native_mnemonic clc, 10, 0xf8
    native_mnemonic stc, 10, 0xf9
.ifdef INVARIANT_NATIVE_KERNEL
    native_mnemonic setc, 16, 0x92
.else
    native_mnemonic setc, 16, 0
.endif
    native_mnemonic cld, 10, 0xfc
    native_mnemonic cli, 10, 0xfa
    native_mnemonic hlt, 10, 0xf4
    native_mnemonic lodsb, 10, 0xac
    native_mnemonic pause, 10, 0xf3, 0x90
    native_mnemonic rdtsc, 10, 0x0f, 0x31
    native_mnemonic rep, 11, 0xf3, 0x48
    native_mnemonic imul, 12, 0xaf, 0x0f
.ifdef INVARIANT_NATIVE_KERNEL
    native_mnemonic cmova, 12, 0x47, 0x0f
    native_mnemonic cmovb, 12, 0x42, 0x0f
    native_mnemonic bsf, 12, 0xbc, 0x0f
    native_mnemonic div, 17, 0xf7, 0xf0
    native_mnemonic not, 17, 0xf7, 0xd0
    native_mnemonic bt, 18, 0xa3, 0x0f
    native_mnemonic bts, 18, 0xab, 0x0f
    native_mnemonic btr, 18, 0xb3, 0x0f
    native_mnemonic cmovnz, 12, 0x45, 0x0f
    native_mnemonic cmove, 12, 0x44, 0x0f
    native_mnemonic cpuid, 10, 0x0f, 0xa2
    native_mnemonic rdmsr, 10, 0x0f, 0x32
    native_mnemonic wrmsr, 10, 0x0f, 0x30
    native_mnemonic stosq, 10, 0x48, 0xab
    native_mnemonic neg, 17, 0xf7, 0xd8
    native_mnemonic movabs, 19, 0x89
    native_mnemonic adc, 3, 0x11, 0xd0
    native_mnemonic xchg, 3, 0x87
    native_mnemonic sfence, 20, 0xae, 0x0f
    native_mnemonic lgdt, 21, 2
    native_mnemonic lidt, 21, 3
    native_mnemonic ltr, 22, 0
    native_mnemonic retfq, 10, 0x48, 0xcb
    native_mnemonic iretq, 10, 0x48, 0xcf
    native_mnemonic int3, 10, 0xcc
    native_mnemonic sete, 16, 0x94
    native_mnemonic std, 10, 0xfd
    native_mnemonic sti, 10, 0xfb
.endif
    native_mnemonic in, 13, 0xec
    native_mnemonic out, 13, 0xee
    native_mnemonic loop, 14, 0xe2
    native_mnemonic rol, 15, 0, 0xc0
.endif
    .quad 0
.purgem native_mnemonic

native_register_names:
    .ascii "eax\0ecx\0edx\0ebx\0esp\0ebp\0esi\0edi\0"
    .ascii "r8d\0r9d\0r10dr11dr12dr13dr14dr15d"
    .ascii "rax\0rcx\0rdx\0rbx\0rsp\0rbp\0rsi\0rdi\0"
    .ascii "r8\0\0r9\0\0r10\0r11\0r12\0r13\0r14\0r15\0"

    .ascii "ax\0\0cx\0\0dx\0\0bx\0\0sp\0\0bp\0\0si\0\0di\0\0"
    .ascii "r8w\0r9w\0r10wr11wr12wr13wr14wr15w"
    .ascii "al\0\0cl\0\0dl\0\0bl\0\0spl\0bpl\0sil\0dil\0"
    .ascii "r8b\0r9b\0r10br11br12br13br14br15b"
    .ascii "ah\0\0ch\0\0dh\0\0bh\0\0"
.if (. - native_register_names) != NAS_REGISTER_NAMES * 4
    .error "native register table has an incorrect size"
.endif
native_register_widths:
    .byte 32, 64, 16, 8
