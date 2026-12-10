.ivx2 1
.entry start

start:
    mov r12, rdi
    mov r15, rsi
    mov r13, 0x40004000
    mov rdx, r13
    xor esi, esi
    mov r10d, 4096
    mov eax, 13
    int 128
    cmp rax, r10
    ja failure
    mov rbp, rax
    jne sum

    # An exact page must end at EOF. A successful extra byte rejects input.
    mov rdi, r12
    mov rdx, r13
    mov esi, 4096
    mov r10d, 1
    mov eax, 13
    int 128
    test rax, rax
    jne failure

sum:
    lea r9, [r13 + rbp]
    xor ecx, ecx
    xor ebx, ebx
    mov edi, 1
sum_next:
    lea r8, [r13 + rcx * 4]
    cmp r8, r9
    je publish
    lea r8, [r13 + rcx * 4 + 4]
    cmp r8, r9
    ja failure
    mov edx, dword ptr [r13 + rcx * 4]
    add rbx, rdx
    add ecx, edi
    jmp sum_next

publish:
    mov [r13], rbx
    mov rdi, r15
    mov rsi, r13
    mov edx, 8
    mov eax, 17
    int 128
    cmp rax, rdx
    jne failure
    xor edi, edi
    jmp done
failure:
    mov edi, 1
done:
    mov eax, 1
    int 128
    ud2
