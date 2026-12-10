.intel_syntax noprefix
.text

.equ NL_OUTPUT, 0x40002000
.equ NL_OUTPUT_LIMIT, 0x40002800
.equ NL_PRIMARY_DATA, 0x40004000
.equ NL_SECONDARY_DATA, 0x40004800
.equ NL_OBJECT_LIMIT, 2048
.equ NL_OBJECT_HEADER, 28
.equ NL_IMAGE_HEADER, 16
.equ NL_NO_ENTRY, 0xffffffff
.equ NL_REGISTER_COUNT, 68

# Both bitmaps cover every possible byte offset in one bounded module.
.equ NL_METADATA, NL_OUTPUT_LIMIT
.equ NL_OBJECT, 0
.equ NL_SIZE, 8
.equ NL_CODE_OUT, 16
.equ NL_EXPORTS, 24
.equ NL_IMPORTS, 32
.equ NL_RELOCS, 40
.equ NL_BIASES, 48
.equ NL_PRIMARY, NL_METADATA
.equ NL_SECONDARY, NL_METADATA + 64
.equ NL_ENTRY, NL_METADATA + 128
.equ NL_OUT_END, NL_METADATA + 136
.equ NL_OUTPUT_HANDLE, NL_METADATA + 144
.equ NL_SECOND_HANDLE, NL_METADATA + 152
.equ NL_STARTS, NL_METADATA + 256
.equ NL_REL32_FIELDS, NL_STARTS + 256
# Each offset uses two bits, encoding an immediate suffix of 0, 1, 2 or 4 bytes.
.equ NL_BIAS_BYTES, NL_OBJECT_LIMIT / 4
.equ NL_PRIMARY_BIASES, NL_REL32_FIELDS + 256
.equ NL_SECONDARY_BIASES, NL_PRIMARY_BIASES + NL_BIAS_BYTES

nl_image:
    .long 0x31585649, 1, nl_image_end - nl_image
    .long nl_main - nl_image

nl_main:
    cld
    test rdi, rdi
    jz .Lnl_io
    test rsi, rsi
    jz .Lnl_io
    test rdx, rdx
    jz .Lnl_io
    mov [NL_OUTPUT_HANDLE], rsi
    mov [NL_SECOND_HANDLE], rdx
    mov qword ptr [NL_ENTRY], 0
    mov qword ptr [NL_OUT_END], NL_OUTPUT + NL_IMAGE_HEADER

    mov r8d, NL_PRIMARY_DATA
    call nl_read
    jc .Lnl_bad
    test rax, rax
    js .Lnl_io
    mov qword ptr [NL_PRIMARY + NL_OBJECT], NL_PRIMARY_DATA
    mov [NL_PRIMARY + NL_SIZE], rax
    mov qword ptr [NL_PRIMARY + NL_BIASES], NL_PRIMARY_BIASES
    mov rdi, [NL_SECOND_HANDLE]
    mov r8d, NL_SECONDARY_DATA
    call nl_read
    jc .Lnl_bad
    test rax, rax
    js .Lnl_io
    mov qword ptr [NL_SECONDARY + NL_OBJECT], NL_SECONDARY_DATA
    mov [NL_SECONDARY + NL_SIZE], rax
    mov qword ptr [NL_SECONDARY + NL_BIASES], NL_SECONDARY_BIASES

    mov r12d, NL_PRIMARY
    call nl_validate
    jc .Lnl_bad
    mov r12d, NL_SECONDARY
    call nl_validate
    jc .Lnl_bad
    cmp qword ptr [NL_ENTRY], 0
    je .Lnl_bad

    # Resolve names and apply fixups using the peer module's exports.
    mov r13d, NL_PRIMARY
    call nl_link
    jc .Lnl_bad
    xchg r12, r13
    call nl_link
    jc .Lnl_bad

    mov esi, NL_OUTPUT
    mov r12, [NL_OUT_END]
    sub r12d, esi
    mov ecx, [NL_ENTRY]
    sub ecx, esi
    mov dword ptr [rsi], 0x31585649
    mov dword ptr [rsi + 4], 1
    mov [rsi + 8], r12d
    mov [rsi + 12], ecx
    mov rdi, [NL_OUTPUT_HANDLE]
    mov edx, r12d
    mov eax, 17
    int 0x80
    cmp rax, r12
    jne .Lnl_io
    xor edi, edi
    jmp .Lnl_exit
.Lnl_bad:
    mov edi, 1
    jmp .Lnl_exit
.Lnl_io:
    mov edi, 2
.Lnl_exit:
    mov eax, 1
    int 0x80
    ud2

# RDI read handle, R8 private destination. RAX is size or a negative I/O
# result; carry reports a payload beyond the native object size limit.
nl_read:
    xor esi, esi
    mov rdx, r8
    mov r10d, NL_OBJECT_LIMIT
    mov eax, 13
    int 0x80
    cmp rax, NL_OBJECT_LIMIT
    jne .Lread_done
    mov esi, NL_OBJECT_LIMIT
    mov edx, NL_OUTPUT
    mov r10d, 1
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lread_done
    jnz .Lread_overflow
    mov eax, NL_OBJECT_LIMIT
.Lread_done:
    clc
    ret
.Lread_overflow:
    stc
    ret

# R12 selects the module. Validate its header, code and record layout before
# other passes can use pointers. The two bitmaps are reused for each module.
nl_validate:
    push rbx
    push rbp
    push r13
    push r14
    push r15
    mov rbx, [r12 + NL_OBJECT]
    mov rax, [r12 + NL_SIZE]
    cmp rax, NL_OBJECT_HEADER + 1
    jb .Lvalidate_bad
    cmp rax, NL_OBJECT_LIMIT
    ja .Lvalidate_bad
    cmp dword ptr [rbx], 0x4f585649  # IVXO
    jne .Lvalidate_bad
    cmp dword ptr [rbx + 4], 1
    jne .Lvalidate_bad
    mov ecx, [rbx + 8]
    test ecx, ecx
    jz .Lvalidate_bad
    sub eax, NL_OBJECT_HEADER
    cmp ecx, eax
    ja .Lvalidate_bad
    cmp dword ptr [rbx + 16], 256
    ja .Lvalidate_bad
    cmp dword ptr [rbx + 20], 256
    ja .Lvalidate_bad
    cmp dword ptr [rbx + 24], 816
    ja .Lvalidate_bad

    mov rax, [NL_OUT_END]
    lea rdx, [rax + rcx]
    cmp rdx, NL_OUTPUT_LIMIT
    ja .Lvalidate_bad
    mov [r12 + NL_CODE_OUT], rax
    mov [NL_OUT_END], rdx
    lea r13, [rbx + NL_OBJECT_HEADER]
    lea r14, [r13 + rcx]
    mov [r12 + NL_EXPORTS], r14

    mov edi, NL_STARTS
    mov ecx, 512 / 8
    xor eax, eax
    rep stosq
    mov rdi, [r12 + NL_BIASES]
    mov ecx, NL_BIAS_BYTES / 8
    rep stosq
    mov rdi, r13
    mov rdx, r14
    call nl_decode
    jc .Lvalidate_bad

    mov eax, [rbx + 12]
    cmp eax, NL_NO_ENTRY
    je .Lrecords
    cmp eax, [rbx + 8]
    jae .Lvalidate_bad
    bt dword ptr [NL_STARTS], eax
    jnc .Lvalidate_bad
    cmp qword ptr [NL_ENTRY], 0
    jne .Lvalidate_bad
    add rax, [r12 + NL_CODE_OUT]
    mov [NL_ENTRY], rax

.Lrecords:
    mov r15, r14
    mov r14, [r12 + NL_SIZE]
    add r14, rbx
    mov ebp, [rbx + 16]
.Lvalidate_exports:
    test ebp, ebp
    jz .Lvalidate_import_start
    lea rdi, [r15 + 5]
    cmp rdi, r14
    ja .Lvalidate_bad
    mov eax, [r15]
    cmp eax, [rbx + 8]
    jae .Lvalidate_bad
    bt dword ptr [NL_STARTS], eax
    jnc .Lvalidate_bad
    movzx ecx, byte ptr [r15 + 4]
    call nl_symbol
    jc .Lvalidate_bad
    mov r15, rax
    dec ebp
    jmp .Lvalidate_exports
.Lvalidate_import_start:
    mov [r12 + NL_IMPORTS], r15
    mov ebp, [rbx + 20]
.Lvalidate_imports:
    test ebp, ebp
    jz .Lvalidate_reloc_start
    cmp r15, r14
    jae .Lvalidate_bad
    lea rdi, [r15 + 1]
    movzx ecx, byte ptr [r15]
    call nl_symbol
    jc .Lvalidate_bad
    mov r15, rax
    dec ebp
    jmp .Lvalidate_imports
.Lvalidate_reloc_start:
    mov [r12 + NL_RELOCS], r15
    mov eax, [rbx + 24]
    lea rax, [r15 + rax * 8]
    cmp rax, r14
    jne .Lvalidate_bad

.Lvalidate_relocs:
    cmp r15, r14
    je .Lvalidate_locals
    mov eax, [r15]
    cmp eax, [rbx + 8]
    jae .Lvalidate_bad
    mov ecx, [r15 + 4]
    cmp ecx, [rbx + 20]
    jae .Lvalidate_bad
    # Clearing the bit rejects duplicate relocations and leaves local
    # rel32 references behind for their separate target check.
    btr dword ptr [NL_REL32_FIELDS], eax
    jnc .Lvalidate_bad
    cmp dword ptr [r13 + rax], 0
    jne .Lvalidate_bad
    add r15, 8
    jmp .Lvalidate_relocs

.Lvalidate_locals:
    xor edx, edx
    mov r15d, [rbx + 8]
.Lvalidate_local:
    bt dword ptr [NL_REL32_FIELDS], edx
    jnc .Lvalidate_next_local
    movsxd rax, dword ptr [r13 + rdx]
    call nl_rel32_bias
    lea rax, [rax + rdx + 4]
    add rax, rsi
    cmp rax, r15
    jae .Lvalidate_bad
    bt dword ptr [NL_STARTS], eax
    jnc .Lvalidate_bad
.Lvalidate_next_local:
    inc edx
    cmp edx, r15d
    jb .Lvalidate_local
    mov ecx, r15d
    mov rdi, [r12 + NL_CODE_OUT]
    mov rsi, r13
    rep movsb
    clc
    jmp .Lvalidate_done
.Lvalidate_bad:
    stc
.Lvalidate_done:
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# Validate a counted ASCII symbol and return the next record address.
# RDI symbol, ECX length, R14 checked end of the object.
nl_symbol:
    lea rax, [rcx - 1]
    cmp rax, 62
    ja .Lsymbol_bad
    lea r11, [rdi + rcx]
    cmp r11, r14
    ja .Lsymbol_bad

    mov rsi, rdi
    mov al, [rsi]
    cmp al, '_'
    je .Lsymbol_advance
    or al, 32
    sub al, 'a'
    cmp al, 25
    ja .Lsymbol_bad
.Lsymbol_advance:
    inc rsi
    cmp rsi, r11
    je .Lsymbol_reserved
    mov al, [rsi]
    cmp al, '_'
    je .Lsymbol_advance
    sub al, '0'
    cmp al, 9
    jbe .Lsymbol_advance
    add al, '0'
    or al, 32
    sub al, 'a'
    cmp al, 25
    jbe .Lsymbol_advance
    jmp .Lsymbol_bad

.Lsymbol_reserved:
    cmp ecx, 4
    ja .Lsymbol_ok
    xor eax, eax
.Lsymbol_key:
    shl eax, 8
    mov al, [rdi + rcx - 1]
    or al, 32
    dec ecx
    jnz .Lsymbol_key
    lea rdi, [rip + nl_registers]
    mov ecx, NL_REGISTER_COUNT
    repne scasd
    je .Lsymbol_bad
.Lsymbol_ok:
    mov rax, r11
    clc
    ret
.Lsymbol_bad:
    stc
    ret

# Match the host assembler's instruction_layout encodings. RDI..RDX is a
# code span; mark instruction and rel32 operand starts in separate bitmaps.
.equ NL_WORD_PREFIX, 0x100
.equ NL_BYTE_FORM, 0x200
.equ NL_NARROW_FORM, NL_WORD_PREFIX | NL_BYTE_FORM
nl_decode:
    mov r8, rdi
    mov r9, rdx
    mov r10, rdi
.Ldecode_next:
    mov rax, r10
    sub rax, r8
    bts dword ptr [NL_STARTS], eax
    mov rdi, r10
    xor r10d, r10d  # Immediate suffix size for this instruction.
    movzx edx, byte ptr [rdi]
    xor esi, esi
    cmp dl, 0x66
    jne .Ldecode_rex
    mov esi, NL_WORD_PREFIX
    inc rdi
    cmp rdi, r9
    jae .Ldecode_invalid
    movzx edx, byte ptr [rdi]
.Ldecode_rex:
    lea eax, [rdx - 0x40]
    cmp eax, 15
    ja .Ldecode_opcode
    or esi, edx
    inc rdi
    cmp rdi, r9
    jae .Ldecode_invalid
    movzx edx, byte ptr [rdi]

.Ldecode_opcode:
    lea rcx, [rdi + 1]
    cmp dl, 0x0f
    je .Ldecode_escape
    test esi, NL_WORD_PREFIX
    jnz .Ldecode_word_opcode
    lea eax, [rdx - 0xb0]
    cmp eax, 7
    jbe .Ldecode_byte_immediate
    cmp dl, 0x88
    je .Ldecode_byte_memory_or_registers
    cmp dl, 0x38
    je .Ldecode_byte_memory_or_registers
    cmp dl, 0x8a
    je .Ldecode_byte_memory_only
    cmp dl, 0x3a
    je .Ldecode_byte_memory_only
    cmp dl, 0x00
    je .Ldecode_byte_registers
    cmp dl, 0x08
    je .Ldecode_byte_registers
    cmp dl, 0x20
    je .Ldecode_byte_registers
    cmp dl, 0x28
    je .Ldecode_byte_registers
    cmp dl, 0x30
    je .Ldecode_byte_registers
    cmp dl, 0x84
    je .Ldecode_byte_registers
    cmp dl, 0x80
    je .Ldecode_byte_group
    cmp dl, 0xc6
    je .Ldecode_byte_group
    cmp dl, 0xf6
    je .Ldecode_byte_group
    cmp dl, 0xfe
    je .Ldecode_byte_unary
    cmp dl, 0xc0
    je .Ldecode_byte_shift
    cmp dl, 0xd0
    je .Ldecode_byte_shift
    cmp dl, 0xd2
    je .Ldecode_byte_shift
    cmp esi, 0x40
    je .Ldecode_invalid
    lea eax, [rdx - 0xb8]
    cmp eax, 7
    jbe .Ldecode_immediate
    lea eax, [rdx - 0x50]
    cmp eax, 15
    jbe .Ldecode_stack
.Ldecode_data_opcode:
    cmp dl, 0x63
    je .Ldecode_movsxd
    cmp dl, 0x89
    je .Ldecode_memory_or_registers
    cmp dl, 0x39
    je .Ldecode_memory_or_registers
    cmp dl, 0x8b
    je .Ldecode_memory_only
    cmp dl, 0x3b
    je .Ldecode_memory_only
    cmp dl, 0x8d
    je .Ldecode_lea
    cmp dl, 0x01
    je .Ldecode_registers
    cmp dl, 0x09
    je .Ldecode_registers
    cmp dl, 0x21
    je .Ldecode_registers
    cmp dl, 0x29
    je .Ldecode_registers
    cmp dl, 0x31
    je .Ldecode_registers
    cmp dl, 0x85
    je .Ldecode_registers
    cmp dl, 0x81
    je .Ldecode_alu_immediate
    cmp dl, 0x83
    je .Ldecode_alu_immediate
    cmp dl, 0xc7
    je .Ldecode_alu_immediate
    cmp dl, 0xf7
    je .Ldecode_alu_immediate
    cmp dl, 0xff
    je .Ldecode_unary
    cmp dl, 0xc1
    je .Ldecode_shift
    cmp dl, 0xd1
    je .Ldecode_shift
    cmp dl, 0xd3
    je .Ldecode_shift
    test esi, esi
    jnz .Ldecode_invalid
    cmp dl, 0x90
    je .Ldecode_end
    cmp dl, 0xc3
    je .Ldecode_end
    mov al, dl
    and al, 0xfe
    cmp al, 0xe8
    je .Ldecode_rel32
    cmp dl, 0xcd
    jne .Ldecode_invalid
    cmp rcx, r9
    jae .Ldecode_invalid
    mov al, [rcx]
    inc rcx
    jmp .Ldecode_interrupt
.Ldecode_escape:
    cmp rcx, r9
    jae .Ldecode_invalid
    movzx edx, byte ptr [rcx]
    inc rcx
    cmp dl, 0xb6
    je .Ldecode_extend_byte
    cmp dl, 0xbe
    je .Ldecode_extend_byte
    cmp dl, 0xb7
    je .Ldecode_extend_word
    cmp dl, 0xbf
    je .Ldecode_extend_word
    test esi, esi
    jnz .Ldecode_invalid
    cmp dl, 0x0b
    je .Ldecode_end
    sub dl, 0x80
    cmp dl, 15
    jbe .Ldecode_rel32
    jmp .Ldecode_invalid
.Ldecode_extend_byte:
    test esi, NL_WORD_PREFIX
    jz .Ldecode_extend_byte_rex
    test esi, 8
    jnz .Ldecode_invalid
.Ldecode_extend_byte_rex:
    cmp sil, 0x40
    jne .Ldecode_memory_or_registers
    cmp rcx, r9
    jae .Ldecode_invalid
    mov al, [rcx]
    cmp al, 0xc0
    jb .Ldecode_invalid
    test al, 4  # Only the byte source can need a bare REX.
    jnz .Ldecode_consume_byte
    jmp .Ldecode_invalid
.Ldecode_extend_word:
    test esi, NL_WORD_PREFIX
    jnz .Ldecode_invalid
    cmp esi, 0x40
    je .Ldecode_invalid
    jmp .Ldecode_memory_or_registers
.Ldecode_movsxd:
    mov eax, esi
    and eax, NL_WORD_PREFIX | 8
    cmp eax, 8
    jne .Ldecode_invalid
    jmp .Ldecode_memory_or_registers
.Ldecode_word_opcode:
    test esi, 8
    jnz .Ldecode_invalid
    cmp esi, NL_WORD_PREFIX | 0x40
    je .Ldecode_invalid
    lea eax, [rdx - 0xb8]
    cmp eax, 7
    ja .Ldecode_data_opcode
    test esi, 6
    jnz .Ldecode_invalid
    add rcx, 2
    jmp .Ldecode_end
.Ldecode_byte_immediate:
    test esi, 14  # Only REX.B can extend the register in the opcode.
    jnz .Ldecode_invalid
    cmp esi, 0x40
    jne .Ldecode_consume_byte
    test dl, 4
    jnz .Ldecode_consume_byte
    jmp .Ldecode_invalid
.Ldecode_byte_memory_or_registers:
    test esi, 8
    jnz .Ldecode_invalid
    or esi, NL_BYTE_FORM
    jmp .Ldecode_memory_or_registers
.Ldecode_byte_memory_only:
    test esi, 8
    jnz .Ldecode_invalid
    or esi, NL_BYTE_FORM
    jmp .Ldecode_memory_only
.Ldecode_byte_registers:
    test esi, 8
    jnz .Ldecode_invalid
    or esi, NL_BYTE_FORM
    jmp .Ldecode_registers

.Ldecode_interrupt:
    cmp al, 0x80
    jne .Ldecode_invalid
    jmp .Ldecode_end
.Ldecode_rel32:
    lea rdi, [rcx + 4]
    lea r11, [rdi + r10]
    cmp r11, r9
    ja .Ldecode_invalid
    mov rax, rcx
    sub rax, r8
    bts dword ptr [NL_REL32_FIELDS], eax
    mov rcx, rdi
    test r10d, r10d
    jz .Ldecode_end
    add eax, eax
    mov r11, [r12 + NL_BIASES]
    test r10b, 5  # Low bit for suffix 1 or 4.
    jz .Ldecode_rel32_bias_high
    bts dword ptr [r11], eax
.Ldecode_rel32_bias_high:
    test r10b, 6  # High bit for suffix 2 or 4.
    jz .Ldecode_group_payload
    inc eax
    bts dword ptr [r11], eax
    jmp .Ldecode_group_payload
.Ldecode_immediate:
    test esi, 6  # Neither REX.R nor REX.X has a role in mov reg, immediate.
    jnz .Ldecode_invalid
    add rcx, 4
    test esi, 8
    jz .Ldecode_end
    add rcx, 4
    jmp .Ldecode_end
.Ldecode_byte_unary:
    test esi, 8
    jnz .Ldecode_invalid
    or esi, NL_BYTE_FORM
.Ldecode_unary:
    test esi, 4
    jnz .Ldecode_invalid
    cmp rcx, r9
    jae .Ldecode_invalid
    movzx eax, byte ptr [rcx]
    test al, 0x30  # INC and DEC are the only supported FE/FF extensions.
    jnz .Ldecode_invalid
    jmp .Ldecode_group_destination
.Ldecode_byte_group:
    or esi, NL_BYTE_FORM
.Ldecode_alu_immediate:
    test esi, 4  # The ModRM extension is an opcode field, never a register.
    jnz .Ldecode_invalid
    test esi, NL_NARROW_FORM
    jz .Ldecode_group_modrm
    test esi, 8  # REX.W is invalid on byte/word forms.
    jnz .Ldecode_invalid
.Ldecode_group_modrm:
    cmp rcx, r9
    jae .Ldecode_invalid
    movzx eax, byte ptr [rcx]
    mov edi, eax
    and edi, 0x38
    cmp dl, 0xf6
    je .Ldecode_group_zero
    cmp dl, 0xf7
    je .Ldecode_group_zero
    cmp dl, 0xc6
    je .Ldecode_group_zero
    cmp dl, 0xc7
    je .Ldecode_group_zero
    cmp edi, 0x10  # Exclude ADC and SBB from the supported Group 1 forms.
    je .Ldecode_invalid
    cmp edi, 0x18
    je .Ldecode_invalid
    jmp .Ldecode_group_layout
.Ldecode_group_zero:
    test edi, edi  # TEST and MOV require the /0 extension.
    jnz .Ldecode_invalid
.Ldecode_group_layout:
    mov r10d, 4
    test esi, NL_WORD_PREFIX
    jz .Ldecode_group_short
    mov r10d, 2
.Ldecode_group_short:
    test esi, NL_BYTE_FORM
    jnz .Ldecode_group_imm8
    cmp dl, 0x83
    jne .Ldecode_group_destination
.Ldecode_group_imm8:
    mov r10d, 1
.Ldecode_group_destination:
    cmp al, 0xc0
    jae .Ldecode_group_reg_prefix
    cmp esi, NL_BYTE_FORM | 0x40
    je .Ldecode_invalid
    jmp .Ldecode_memory
.Ldecode_group_reg_prefix:
    cmp dl, 0xc6
    je .Ldecode_invalid
    cmp dl, 0xc7  # Register-immediate MOV has its own opcode.
    je .Ldecode_invalid
    test esi, 2
    jnz .Ldecode_invalid
    cmp esi, NL_BYTE_FORM | 0x40
    jne .Ldecode_group_register
    test al, 4  # A bare REX must select SPL, BPL, SIL, or DIL.
    jz .Ldecode_invalid
.Ldecode_group_register:
    inc rcx
    jmp .Ldecode_group_payload
.Ldecode_group_payload:
    lea rdi, [rcx + r10]
    cmp rdi, r9
    ja .Ldecode_invalid
    lea eax, [rdx - 0xc0]
    cmp eax, 1
    ja .Ldecode_group_alu_payload
    cmp byte ptr [rcx], 1  # Count one uses the opcode with an implicit count.
    je .Ldecode_invalid
    jmp .Ldecode_group_end
.Ldecode_group_alu_payload:
    cmp dl, 0x81
    jne .Ldecode_group_end
    cmp r10d, 2
    je .Ldecode_group_word_payload
    mov eax, [rcx]
    jmp .Ldecode_group_shortest
.Ldecode_group_word_payload:
    movsx eax, word ptr [rcx]
.Ldecode_group_shortest:
    add eax, 128
    cmp eax, 255
    jbe .Ldecode_invalid  # Use 83 when the signed immediate fits one byte.
.Ldecode_group_end:
    mov rcx, rdi
    jmp .Ldecode_end
.Ldecode_byte_shift:
    test esi, 8
    jnz .Ldecode_invalid
    or esi, NL_BYTE_FORM
.Ldecode_shift:
    test esi, 4
    jnz .Ldecode_invalid
    cmp rcx, r9
    jae .Ldecode_invalid
    movzx eax, byte ptr [rcx]
    mov edi, eax
    and edi, 0x38
    cmp edi, 0x20  # SHL, SHR and SAR use /4, /5 and /7.
    jb .Ldecode_invalid
    cmp edi, 0x30
    je .Ldecode_invalid
    cmp dl, 0xc1
    setbe r10b
    jmp .Ldecode_group_destination
.Ldecode_stack:
    test esi, esi
    jz .Ldecode_end
    cmp esi, 0x41
    je .Ldecode_end
    jmp .Ldecode_invalid
.Ldecode_registers:
    cmp rcx, r9
    jae .Ldecode_invalid
    cmp byte ptr [rcx], 0xc0
    jb .Ldecode_invalid
.Ldecode_register_prefix:
    test esi, 2
    jnz .Ldecode_invalid
    cmp esi, NL_BYTE_FORM | 0x40
    jne .Ldecode_consume_byte
    test byte ptr [rcx], 0x24  # Check both ModRM register fields.
    jz .Ldecode_invalid
.Ldecode_consume_byte:
    inc rcx
    jmp .Ldecode_end

.Ldecode_memory_or_registers:
    cmp rcx, r9
    jae .Ldecode_invalid
    movzx eax, byte ptr [rcx]
    cmp al, 0xc0
    jae .Ldecode_register_prefix
    jmp .Ldecode_memory
.Ldecode_lea:
    test esi, NL_WORD_PREFIX
    jnz .Ldecode_invalid
.Ldecode_memory_only:
    cmp rcx, r9
    jae .Ldecode_invalid
    movzx eax, byte ptr [rcx]
    cmp al, 0xc0
    jae .Ldecode_invalid
.Ldecode_memory:
    cmp esi, NL_BYTE_FORM | 0x40
    jne .Ldecode_memory_base
    test al, 0x20
    jz .Ldecode_invalid
.Ldecode_memory_base:
    mov r11d, eax
    shr r11d, 6  # ModRM mode
    and eax, 7   # ModRM base, with REX.B already admitted separately
    inc rcx
    cmp eax, 4
    jne .Ldecode_no_sib
    cmp rcx, r9
    jae .Ldecode_invalid
    movzx edi, byte ptr [rcx]
    inc rcx
    mov eax, edi
    and eax, 7   # Displacement rules apply to the SIB base instead.
    test esi, 2
    jnz .Ldecode_displacement  # REX.X makes even index field 4 an actual R12.
    mov esi, edi
    and esi, 0x38
    cmp esi, 0x20
    jne .Ldecode_displacement
    # No index means scale 1 and a base of RSP/R12, which requires a SIB.
    cmp edi, 0x24
    jne .Ldecode_invalid
    jmp .Ldecode_displacement
.Ldecode_no_sib:
    test esi, 2
    jnz .Ldecode_invalid
    test r11d, r11d
    jnz .Ldecode_displacement
    cmp eax, 5
    jne .Ldecode_memory_end
    # Direct mode 00, r/m 5 is RIP relative. There is no base to extend.
    test esi, 1
    jnz .Ldecode_invalid
    jmp .Ldecode_rel32
.Ldecode_displacement:
    test r11d, r11d
    jz .Ldecode_no_displacement
    cmp r11d, 1
    je .Ldecode_disp8
    lea rdi, [rcx + 4]
    lea rsi, [rdi + r10]
    cmp rsi, r9
    ja .Ldecode_invalid
    mov esi, [rcx]
    add esi, 128
    cmp esi, 255
    jbe .Ldecode_invalid  # Must use disp8 for -128 through 127.
    mov rcx, rdi
    jmp .Ldecode_memory_end
.Ldecode_disp8:
    lea rdi, [rcx + r10 + 1]
    cmp rdi, r9
    ja .Ldecode_invalid
    cmp byte ptr [rcx], 0
    jne .Ldecode_memory_byte
    cmp eax, 5
    jne .Ldecode_invalid  # RBP/R13 require a displacement byte.
.Ldecode_memory_byte:
    inc rcx
    jmp .Ldecode_memory_end
.Ldecode_no_displacement:
    cmp eax, 5
    je .Ldecode_invalid  # SIB mode 00, base 5 denotes a missing base.
.Ldecode_memory_end:
    test r10d, r10d
    jnz .Ldecode_group_payload
.Ldecode_end:
    cmp rcx, r9
    mov r10, rcx
    jb .Ldecode_next
    ja .Ldecode_invalid
    clc
    ret
.Ldecode_invalid:
    stc
    ret

# Read the validated trailing immediate size for module R12 and offset EDX.
# Return ESI; preserve the target in RAX and the offset in EDX.
nl_rel32_bias:
    mov rdi, [r12 + NL_BIASES]
    lea ecx, [rdx * 2 + 1]
    xor esi, esi
    bt dword ptr [rdi], ecx
    adc esi, esi
    dec ecx
    bt dword ptr [rdi], ecx
    adc esi, esi
    cmp esi, 3
    jne .Lbias_done
    inc esi
.Lbias_done:
    ret

# Validate module-local uniqueness, reject peer export conflicts, resolve
# all imports, and apply relocations to the private output. R12 is the
# module being linked and R13 its peer.
nl_link:
    push rbx
    push r15
    sub rsp, 8
    mov rbx, [r12 + NL_EXPORTS]
.Llink_exports:
    cmp rbx, [r12 + NL_IMPORTS]
    jae .Llink_imports
    lea rsi, [rbx + 5]
    movzx edx, byte ptr [rbx + 4]
    call nl_find_own_export
    cmp rax, rbx
    jne .Llink_bad
    call nl_find_peer_export
    test rax, rax
    jnz .Llink_bad
    lea rbx, [rsi + rdx]
    jmp .Llink_exports
.Llink_imports:
    cmp rbx, [r12 + NL_RELOCS]
    jae .Llink_reloc_start
    lea rsi, [rbx + 1]
    movzx edx, byte ptr [rbx]
    mov rdi, [r12 + NL_IMPORTS]
    mov rcx, [r12 + NL_RELOCS]
    xor r8d, r8d
    call nl_find
    cmp rax, rbx
    jne .Llink_bad
    call nl_find_own_export
    test rax, rax
    jnz .Llink_bad
    call nl_find_peer_export
    test rax, rax
    jz .Llink_bad
    lea rbx, [rsi + rdx]
    jmp .Llink_imports

.Llink_reloc_start:
    mov r15, [r12 + NL_OBJECT]
    add r15, [r12 + NL_SIZE]
.Llink_reloc:
    cmp rbx, r15
    jae .Llink_ok
    mov ecx, [rbx + 4]
    mov rdi, [r12 + NL_IMPORTS]
.Llink_import_index:
    movzx edx, byte ptr [rdi]
    inc rdi
    test ecx, ecx
    jz .Llink_target
    add rdi, rdx
    dec ecx
    jmp .Llink_import_index
.Llink_target:
    mov rsi, rdi
    call nl_find_peer_export
    test rax, rax
    jz .Llink_bad
    mov eax, [rax]
    add rax, [r13 + NL_CODE_OUT]
    mov edx, [rbx]
    call nl_rel32_bias
    add rdx, [r12 + NL_CODE_OUT]
    sub rax, rdx
    sub eax, 4
    sub eax, esi
    mov [rdx], eax
    add rbx, 8
    jmp .Llink_reloc

.Llink_ok:
    clc
    jmp .Llink_done
.Llink_bad:
    stc
.Llink_done:
    lea rsp, [rsp + 8]
    pop r15
    pop rbx
    ret

nl_find_own_export:
    mov rdi, [r12 + NL_EXPORTS]
    mov rcx, [r12 + NL_IMPORTS]
    mov r8d, 4
    jmp nl_find
nl_find_peer_export:
    mov rdi, [r13 + NL_EXPORTS]
    mov rcx, [r13 + NL_IMPORTS]
    mov r8d, 4

# Search the checked record span RDI..RCX for the name RSI/EDX. R8 is the
# offset to the record's length byte. Return the first record or zero;
# preserve the name arguments for the next lookup.
nl_find:
    push rsi
    mov r9, rcx
    mov r10, rsi
.Lfind_next:
    cmp rdi, r9
    jae .Lfind_missing
    movzx eax, byte ptr [rdi + r8]
    lea r11, [rdi + r8 + 1]
    cmp eax, edx
    jne .Lfind_advance
    push rdi
    mov rdi, r11
    mov rsi, r10
    mov ecx, edx
    repe cmpsb
    pop rdi
    je .Lfind_hit
.Lfind_advance:
    lea rdi, [r11 + rax]
    jmp .Lfind_next
.Lfind_hit:
    mov rax, rdi
    jmp .Lfind_done
.Lfind_missing:
    xor eax, eax
.Lfind_done:
    pop rsi
    ret

nl_registers:
    .ascii "eax\0ecx\0edx\0ebx\0esp\0ebp\0esi\0edi\0"
    .ascii "r8d\0r9d\0r10dr11dr12dr13dr14dr15d"
    .ascii "rax\0rcx\0rdx\0rbx\0rsp\0rbp\0rsi\0rdi\0"
    .ascii "r8\0\0r9\0\0r10\0r11\0r12\0r13\0r14\0r15\0"
    .ascii "ax\0\0cx\0\0dx\0\0bx\0\0sp\0\0bp\0\0si\0\0di\0\0"
    .ascii "r8w\0r9w\0r10wr11wr12wr13wr14wr15w"
    .ascii "al\0\0cl\0\0dl\0\0bl\0\0spl\0bpl\0sil\0dil\0"
    .ascii "r8b\0r9b\0r10br11br12br13br14br15b"
    .ascii "ah\0\0ch\0\0dh\0\0bh\0\0"
nl_registers_end:
.if (nl_registers_end - nl_registers) != NL_REGISTER_COUNT * 4
    .error "native linker register table size mismatch"
.endif

nl_image_end:
