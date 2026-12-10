.ivx2 1
.entry start

.equ PAGE_BYTES, 4096
.equ DATA_PAGE, 0x40004000
.equ RECORD_BYTES, 4
.equ RESULT_BYTES, RECORD_BYTES + RECORD_BYTES
.equ READ_SOURCE, 13
.equ REPLACE_TARGET, 17
.equ EXIT_TASK, 1
.equ SYSCALL_VECTOR, 0x80

start:
    mov r12, rdi
    mov r15, rsi
    mov r13, DATA_PAGE
    mov rdx, r13
    xor esi, esi
    mov r10d, PAGE_BYTES
    mov eax, READ_SOURCE
    int SYSCALL_VECTOR
    cmp rax, r10
    ja failure
    mov rbp, rax
    jne sum

    # An exact page must end at EOF. A successful extra byte rejects input.
    mov rdi, r12
    mov rdx, r13
    mov esi, PAGE_BYTES
    mov r10d, 1
    mov eax, READ_SOURCE
    int SYSCALL_VECTOR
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
    lea r8, [r13 + rcx * 4 + RECORD_BYTES]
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
    mov edx, RESULT_BYTES
    mov eax, REPLACE_TARGET
    int SYSCALL_VECTOR
    cmp rax, rdx
    jne failure
    xor edi, edi
    jmp done
failure:
    mov edi, 1
done:
    mov eax, EXIT_TASK
    int SYSCALL_VECTOR
    ud2
