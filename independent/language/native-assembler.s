.intel_syntax noprefix
.text

.equ NAS_SOURCE, 0x40004000
.equ NAS_SOURCE_BYTES, 2048
.equ NAS_OUTPUT, NAS_SOURCE + NAS_SOURCE_BYTES
.equ NAS_END, 0x40005000
.equ NAS_HEADER_BYTES, 16
.equ NAS_LABEL_LIMIT, 64
.equ NAS_LABEL_STRIDE, 16

# The scheduled IVX1 ABI enters with a private stack at 0x40003000.
.equ NAS_INPUT_HANDLE, 0
.equ NAS_OUTPUT_HANDLE, 8
.equ NAS_SOURCE_END, 16
.equ NAS_ENTRY_START, 24
.equ NAS_ENTRY_END, 32
.equ NAS_LABEL_END, 40
.equ NAS_PASS, 48
.equ NAS_LABELS, 64
.equ NAS_METADATA_BYTES, NAS_LABELS + NAS_LABEL_LIMIT * NAS_LABEL_STRIDE
.equ NAS_METADATA, 0x40003000 - NAS_METADATA_BYTES

native_image:
    .long 0x31585649, 1, native_image_end - native_image
    .long native_main - native_image

native_main:
    cld
    sub rsp, NAS_METADATA_BYTES
    mov r12, rsp
    test rdi, rdi
    jz .Lio_error
    test rsi, rsi
    jz .Lio_error
    mov [r12 + NAS_INPUT_HANDLE], rdi
    mov [r12 + NAS_OUTPUT_HANDLE], rsi
    xor esi, esi
    mov edx, NAS_SOURCE
    mov r10d, NAS_SOURCE_BYTES
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lio_error
    cmp rax, NAS_SOURCE_BYTES
    ja .Lio_error
    lea rax, [rax + NAS_SOURCE]
    mov [r12 + NAS_SOURCE_END], rax
    jne .Lfirst_pass

    # Check EOF without overwriting any source bytes.
    mov rdi, [r12 + NAS_INPUT_HANDLE]
    mov esi, NAS_SOURCE_BYTES
    mov edx, NAS_OUTPUT
    mov r10d, 1
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lio_error
    jnz .Lassembly_error

.Lfirst_pass:
    mov qword ptr [r12 + NAS_ENTRY_START], 0
    mov dword ptr [r12 + NAS_PASS], 1
    lea rax, [r12 + NAS_LABELS]
    mov [r12 + NAS_LABEL_END], rax
    call native_pass
    jc .Lassembly_error
    mov r13, rax
    mov rdi, [r12 + NAS_ENTRY_START]
    test rdi, rdi
    jz .Lassembly_error
    mov rsi, [r12 + NAS_ENTRY_END]
    call native_resolve_label
    jc .Lassembly_error
    mov r14, rax

    # Label addresses are monotonic. A trailing label cannot name an
    # instruction, so checking the final table entry covers them all.
    mov rdx, [r12 + NAS_LABEL_END]
    cmp [rdx - NAS_LABEL_STRIDE + 12], r13d
    jae .Lassembly_error

    mov dword ptr [r12 + NAS_PASS], 2
    call native_pass
    jc .Lassembly_error
    cmp rax, r13
    jne .Lassembly_error
    sub r13d, NAS_OUTPUT
    sub r14d, NAS_OUTPUT

    mov esi, NAS_OUTPUT
    mov dword ptr [rsi], 0x31585649
    mov dword ptr [rsi + 4], 1
    mov [rsi + 8], r13d
    mov [rsi + 12], r14d
    mov rdi, [r12 + NAS_OUTPUT_HANDLE]
    mov edx, r13d
    mov eax, 17
    int 0x80
    cmp rax, r13
    jne .Lio_error
    xor edi, edi
    jmp .Lexit
.Lassembly_error:
    mov edi, 1
    jmp .Lexit
.Lio_error:
    mov edi, 2
.Lexit:
    mov eax, 1
    int 0x80
    ud2

# Use R13 for the source cursor, R14 for its end, and R15 for the output
# cursor. The first pass records labels and sizes. Only the second emits.
native_pass:
    push rbx
    push r13
    push r14
    push r15
    sub rsp, 8
    mov r13d, NAS_SOURCE
    mov r14, [r12 + NAS_SOURCE_END]
    mov r15d, NAS_OUTPUT + NAS_HEADER_BYTES
.Lnext_line:
    cmp r13, r14
    jae .Lpass_success
    mov rdi, r13
    mov rsi, r13
    xor ebx, ebx
.Lscan_line:
    cmp rsi, r14
    jae .Lline_scanned
    mov al, [rsi]
    cmp al, 10
    je .Lline_scanned
    cmp al, 13
    je .Lline_scanned
    test rbx, rbx
    jnz .Lscan_next
    cmp al, '#'
    je .Lcomment
    cmp al, ';'
    jne .Lscan_next
.Lcomment:
    mov rbx, rsi
.Lscan_next:
    inc rsi
    jmp .Lscan_line
.Lline_scanned:
    lea r13, [rsi + 1]
    test rbx, rbx
    cmovnz rsi, rbx
    call native_trim
    cmp rdi, rsi
    je .Lnext_line

    # A label may be followed by horizontal whitespace before its colon.
    call native_identifier
    jc .Lparse_instruction
    mov rdx, rax
.Llabel_space:
    cmp rax, rsi
    jae .Lparse_instruction
    mov cl, [rax]
    cmp cl, ' '
    je .Llabel_space_next
    cmp cl, 9
    jne .Lcheck_colon
.Llabel_space_next:
    inc rax
    jmp .Llabel_space
.Lcheck_colon:
    cmp cl, ':'
    jne .Lparse_instruction
    inc rax
    mov [rsp], rax
    mov rbx, rsi
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Llabel_recorded

    mov rsi, rdx
    call native_register
    jnc .Lpass_error
    call native_resolve_label
    jnc .Lpass_error
    mov r10, [r12 + NAS_LABEL_END]
    cmp r10, NAS_METADATA + NAS_METADATA_BYTES
    jae .Lpass_error
    mov [r10], rdi
    sub rsi, rdi
    mov [r10 + 8], esi
    mov [r10 + 12], r15d
    add r10, NAS_LABEL_STRIDE
    mov [r12 + NAS_LABEL_END], r10
.Llabel_recorded:
    mov rdi, [rsp]
    mov rsi, rbx
    call native_trim
    cmp rdi, rsi
    je .Lnext_line

.Lparse_instruction:
    mov rcx, rsi
    mov rdx, rdi
.Lscan_mnemonic:
    cmp rdx, rcx
    jae .Lmnemonic_end
    mov al, [rdx]
    cmp al, ' '
    je .Lmnemonic_end
    cmp al, 9
    je .Lmnemonic_end
    inc rdx
    jmp .Lscan_mnemonic
.Lmnemonic_end:
    mov rsi, rdx
.Lskip_operand_space:
    cmp rdx, rcx
    jae .Lmnemonic_ready
    mov al, [rdx]
    cmp al, ' '
    je .Loperand_space_next
    cmp al, 9
    jne .Lmnemonic_ready
.Loperand_space_next:
    inc rdx
    jmp .Lskip_operand_space
.Lmnemonic_ready:
    cmp byte ptr [rdi], '.'
    je .Lentry_directive
    xor r8d, r8d
    cmp dword ptr [r12 + NAS_PASS], 1
    cmovne r8, r15
    call native_encode
    jc .Lpass_error
    dec rax
    cmp rax, 9
    ja .Lpass_error
    lea r15, [r15 + rax + 1]
    cmp r15, NAS_END
    ja .Lpass_error
    jmp .Lnext_line

.Lentry_directive:
    mov rax, rsi
    sub rax, rdi
    cmp rax, 6
    jne .Lpass_error
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x72746e65  # entr
    jne .Lpass_error
    mov al, [rdi + 5]
    or al, 0x20
    cmp al, 'y'
    jne .Lpass_error
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Lnext_line
    cmp qword ptr [r12 + NAS_ENTRY_START], 0
    jne .Lpass_error
    mov rdi, rdx
    mov rsi, rcx
    call native_identifier
    jc .Lpass_error
    cmp rax, rsi
    jne .Lpass_error
    mov [r12 + NAS_ENTRY_START], rdi
    mov [r12 + NAS_ENTRY_END], rsi
    jmp .Lnext_line

.Lpass_success:
    mov rax, r15
    clc
    jmp .Lpass_leave
.Lpass_error:
    stc
.Lpass_leave:
    lea rsp, [rsp + 8]
    pop r15
    pop r14
    pop r13
    pop rbx
    ret

# Strip ASCII spaces and tabs from the two ends of RDI..RSI.
native_trim:
.Ltrim_first:
    cmp rdi, rsi
    jae .Ltrim_done
    mov al, [rdi]
    cmp al, ' '
    je .Ltrim_first_next
    cmp al, 9
    jne .Ltrim_last
.Ltrim_first_next:
    inc rdi
    jmp .Ltrim_first
.Ltrim_last:
    cmp rsi, rdi
    jbe .Ltrim_done
    mov al, [rsi - 1]
    cmp al, ' '
    je .Ltrim_last_next
    cmp al, 9
    jne .Ltrim_done
.Ltrim_last_next:
    dec rsi
    jmp .Ltrim_last
.Ltrim_done:
    ret

# RDI..RSI is a counted ASCII span. Return the end of its identifier
# prefix in RAX, or carry when the first byte is invalid or absent.
native_identifier:
    mov rax, rdi
    cmp rax, rsi
    jae .Lidentifier_fail
    mov cl, [rax]
    cmp cl, '_'
    je .Lidentifier_next
    or cl, 0x20
    sub cl, 'a'
    cmp cl, 25
    ja .Lidentifier_fail
.Lidentifier_next:
    inc rax
    cmp rax, rsi
    jae .Lidentifier_done
    mov cl, [rax]
    cmp cl, '_'
    je .Lidentifier_next
    sub cl, '0'
    cmp cl, 9
    jbe .Lidentifier_next
    add cl, '0'
    or cl, 0x20
    sub cl, 'a'
    cmp cl, 25
    jbe .Lidentifier_next
.Lidentifier_done:
    clc
    ret
.Lidentifier_fail:
    stc
    ret

# RDI..RSI is a counted label. Return its absolute target in the output
# buffer or set carry. Preserve RDI, RSI, R8, R9 and callee-saved registers.
native_resolve_label:
    push rdi
    push rsi
    mov rdx, rsi
    sub rdx, rdi
    jz .Lresolve_missing
    mov r10d, NAS_METADATA + NAS_LABELS
    mov r11, [NAS_METADATA + NAS_LABEL_END]
.Lresolve_next:
    cmp r10, r11
    jae .Lresolve_missing
    cmp edx, [r10 + 8]
    jne .Lresolve_advance
    mov rdi, [rsp + 8]
    mov rsi, [r10]
    mov ecx, edx
    repe cmpsb
    jne .Lresolve_advance
    mov eax, [r10 + 12]
    clc
    jmp .Lresolve_done
.Lresolve_advance:
    add r10, NAS_LABEL_STRIDE
    jmp .Lresolve_next
.Lresolve_missing:
    stc
.Lresolve_done:
    pop rsi
    pop rdi
    ret

.include "language/native-encode.inc"
native_image_end:
