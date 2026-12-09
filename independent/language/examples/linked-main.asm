.entry start
.extern add_values

start:
    mov esi, 70
    mov edx, 3
    call add_values
    mov edi, eax
    mov eax, 1
    int 0x80
    ud2
