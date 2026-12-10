.ivx2 2
.entry start

.equ PAGE_BYTES, 1 << 12
.equ SOURCE_PAGE, 0x40004000
.equ TARGET_PAGE, SOURCE_PAGE + PAGE_BYTES
.equ READ_SOURCE, 13
.equ REPLACE_TARGET, 17
.equ EXIT_TASK, 1
.equ SYSCALL_VECTOR, 0x80
.equ COPY_STRIDE, 8

start:
    mov r12, rdi
    mov r15, rsi
    mov r13, SOURCE_PAGE
    mov r14, TARGET_PAGE
    mov rdx, r13
    xor esi, esi
    mov r10d, PAGE_BYTES
    mov eax, READ_SOURCE
    int SYSCALL_VECTOR
    cmp rax, r10
    ja failure
    mov rbp, rax
    jne copy

    # Check EOF before replacing the destination with a full page.
    mov rdi, r12
    mov rdx, r14
    mov esi, PAGE_BYTES
    mov r10d, 1
    mov eax, READ_SOURCE
    int SYSCALL_VECTOR
    test rax, rax
    jne failure

copy:
    xor ecx, ecx
    mov r8, r13
    mov r9, r14
    mov edi, COPY_STRIDE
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
    mov eax, REPLACE_TARGET
    int SYSCALL_VECTOR
    cmp rax, rbp
    jne failure
    xor edi, edi
    jmp done
failure:
    mov edi, 1
done:
    mov eax, EXIT_TASK
    int SYSCALL_VECTOR
    ud2
