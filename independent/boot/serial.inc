# Fixed-port 16550-compatible COM1. Bound the transmit wait even without a UART.
serial_init:
    mov dx, 0x3fb
    mov al, 0x80
    out dx, al
    mov dx, 0x3f8
    mov al, 1
    out dx, al
    inc dx
    xor al, al
    out dx, al
    mov dx, 0x3fb
    mov al, 3
    out dx, al
    mov dx, 0x3f9
    xor al, al
    out dx, al
    mov dx, 0x3fa
    mov al, 0xc7
    out dx, al
    mov dx, 0x3fc
    mov al, 0x03
    out dx, al
    ret

# AL is the byte to send. Preserves RCX and RDX for simple print loops.
serial_byte:
    push rcx
    push rdx
    mov ah, al
    mov ecx, 65536
    mov dx, 0x3fd
.Lserial_wait:
    in al, dx
    test al, 0x20
    jnz .Lserial_send
    pause
    loop .Lserial_wait
    jmp .Lserial_done
.Lserial_send:
    mov dx, 0x3f8
    mov al, ah
    out dx, al
.Lserial_done:
    pop rdx
    pop rcx
    ret

serial_string:
    lodsb
    test al, al
    jz .Lstring_done
    call serial_byte
    jmp serial_string
.Lstring_done:
    ret

serial_hex64:
    mov rdx, rax
    mov ecx, 16
.Lhex_digit:
    rol rdx, 4
    mov al, dl
    and al, 0x0f
    add al, '0'
    cmp al, '9'
    jbe .Lhex_write
    add al, 'a' - '9' - 1
.Lhex_write:
    call serial_byte
    loop .Lhex_digit
    ret
