.intel_syntax noprefix
.text

.equ COPY_PAGE, 4096
.equ COPY_LIMIT, 65536
.equ COPY_BUFFER, 0x40004000
.equ COPY_COMMIT_LIMIT, 512
.equ SYS_EXIT, 1
.equ SYS_READ, 13
.equ SYS_STREAM_BEGIN, 45
.equ SYS_STREAM_APPEND, 46
.equ SYS_STREAM_COMMIT, 47
.equ SYS_STREAM_ABORT, 48

image:
    .long 0x32585649, 2, image_end - image, entry - image, 1

entry:
    mov r12, rdi
    mov r13, rsi
    xor r15d, r15d
    test r12, r12
    jz .Lio
    test r13, r13
    jz .Lio

    # Measure the scoped input using one page. Begin binds both existing
    # handles and the mounted generation before any replacement writes.
    xor r14d, r14d
.Lmeasure:
    mov esi, r14d
    mov r10d, COPY_PAGE
    call read_page
    test rax, rax
    js .Lio
    cmp rax, COPY_PAGE
    ja .Linvalid
    add r14d, eax
    cmp r14d, COPY_LIMIT
    ja .Linvalid
    cmp eax, COPY_PAGE
    je .Lmeasure

    mov rdi, r13
    mov esi, r14d
    mov rdx, r12
    mov eax, SYS_STREAM_BEGIN
    int 0x80
    test rax, rax
    jle .Lio
    mov r15, rax
    xor ebp, ebp
.Lappend:
    cmp ebp, r14d
    je .Lstart_commit
    mov ebx, r14d
    sub ebx, ebp
    mov eax, COPY_PAGE
    cmp ebx, eax
    cmova ebx, eax
    mov esi, ebp
    mov r10d, ebx
    call read_page
    test rax, rax
    js .Lio
    cmp rax, rbx
    jne .Linvalid
    mov rdi, r15
    mov esi, COPY_BUFFER
    mov edx, ebx
    mov r10d, ebp
    mov eax, SYS_STREAM_APPEND
    int 0x80
    cmp rax, rbx
    jne .Lio
    add ebp, ebx
    jmp .Lappend

.Lstart_commit:
    mov ebx, COPY_COMMIT_LIMIT
.Lcommit:
    mov rdi, r15
    mov eax, SYS_STREAM_COMMIT
    int 0x80
    test rax, rax
    jz .Lsuccess
    cmp rax, 1
    jne .Lio
    dec ebx
    jnz .Lcommit
    jmp .Lio

read_page:
    mov rdi, r12
    mov edx, COPY_BUFFER
    mov eax, SYS_READ
    int 0x80
    ret

.Linvalid:
    mov ebx, 1
    jmp .Labort
.Lio:
    mov ebx, 2
.Labort:
    test r15, r15
    jz .Lexit
    mov rdi, r15
    mov eax, SYS_STREAM_ABORT
    int 0x80
    jmp .Lexit
.Lsuccess:
    xor ebx, ebx
.Lexit:
    mov edi, ebx
    mov eax, SYS_EXIT
    int 0x80
    ud2
image_end:
