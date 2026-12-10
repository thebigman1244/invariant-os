.ivx2 2
.entry start

start:
    mov r12, rdi
    mov r15, rsi
    mov r13, 0x40004000
    mov r14, 0x40005000
    mov rdx, r13
    xor esi, esi
    mov r10d, 4096
    mov eax, 13
    int 128
    cmp rax, r10
    ja failure
    mov rbp, rax
    jne copy

    # Check EOF before replacing the destination with a full page.
    mov rdi, r12
    mov rdx, r14
    mov esi, 4096
    mov r10d, 1
    mov eax, 13
    int 128
    test rax, rax
    jne failure

copy:
    xor ecx, ecx
    mov r8, r13
    mov r9, r14
    mov edi, 8
copy_next:
    cmp rcx, rbp
    jae publish
    mov rax, qword ptr [r8]
    mov qword ptr [r9], rax
    add r8, rdi
    add r9, rdi
    add rcx, rdi
    jmp copy_next

publish:
    mov rdi, r15
    mov rsi, r14
    mov rdx, rbp
    mov eax, 17
    int 128
    cmp rax, rbp
    jne failure
    xor edi, edi
    jmp done
failure:
    mov edi, 1
done:
    mov eax, 1
    int 128
    ud2
