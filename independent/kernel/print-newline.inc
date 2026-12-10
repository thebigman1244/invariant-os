print_newline:
    lea rsi, [rip + newline]
    jmp serial_string
