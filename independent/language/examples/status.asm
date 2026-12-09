# The entry point skips this failure path.
.entry start
failure:
    mov edi, 1
    jmp finish

start:
    mov r8, 70
    mov r9, 3
    call combine
    mov rcx, 73
    cmp r8, rcx
    jne failure
    mov edi, r8d

finish:
    mov eax, 1
    int 0x80
    ud2

combine:
    push r9
    add r8, r9
    pop r9
    ret
