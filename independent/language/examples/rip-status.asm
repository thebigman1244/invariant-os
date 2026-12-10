.global status_address

status_address:
    lea rax, [rip + status_address]
    mov edi, 73
    ret
