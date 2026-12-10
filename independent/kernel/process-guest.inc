# Identical instructions are copied to each private code frame. The identity
# word and the stack cookie are patched separately for each address space.
process_guest_start:
    mov r8d, [rip + process_guest_id]
    mov r9d, [rsp - 4]
    cmp r9d, r8d
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_IDENTITY
    int PROCESS_GATE
    cmp rax, r8
    jne .Lprocess_guest_failed
    mov rax, 0x100000000
    int PROCESS_GATE
    cmp rax, PROCESS_BAD_CALL
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_EXIT
    mov edi, 256
    int PROCESS_GATE
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lprocess_guest_failed
    cmp r8d, 1
    jne .Lprocess_guest_receive
    mov eax, PROCESS_CALL_RECEIVE
    mov edi, 1
    int PROCESS_GATE
    cmp rax, -13
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_SEND
    mov esi, 42
    int PROCESS_GATE
    test rax, rax
    jnz .Lprocess_guest_failed
.if INVARIANT_TEST == 4
    xor eax, eax
    mov eax, [rax + 0x100000]
.endif
.if INVARIANT_TEST == 23
    movabs rax, 0xffff800000000000
    mov eax, [rax]
.endif
.if INVARIANT_TEST == 6
    lea rax, [rsp - 8]
    jmp rax
.endif
.if INVARIANT_TEST == 8
    std  # Interrupted user flags must not affect kernel diagnostics.
.Lprocess_guest_spin:
    jmp .Lprocess_guest_spin
.endif
    jmp .Lprocess_guest_ok
.Lprocess_guest_receive:
    mov eax, PROCESS_CALL_SEND
    mov edi, 1
    mov esi, 99
    int PROCESS_GATE
    cmp rax, -13
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_RECEIVE
    int PROCESS_GATE
    cmp rax, 42
    jne .Lprocess_guest_failed
    mov eax, PROCESS_CALL_RECEIVE
    int PROCESS_GATE
    cmp rax, -11
    jne .Lprocess_guest_failed
.Lprocess_guest_ok:
    xor edi, edi
    jmp .Lprocess_guest_exit
.Lprocess_guest_failed:
    mov edi, 1
.Lprocess_guest_exit:
    mov eax, PROCESS_CALL_EXIT
    int PROCESS_GATE
    ud2
process_guest_id:
    .long 0
process_guest_end:
