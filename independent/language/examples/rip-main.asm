.entry start
.extern status_address

start:
    lea r13, [rip + status_address]
    call status_address
    cmp rax, r13
    je done
    mov edi, 1
done:
    mov eax, 1
    int 128
    ud2
