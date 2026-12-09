.equ FB_VIRTUAL_ADDRESS, 106024

# Display discovery is optional. Preserve the existing boot path on machines
# without a linear GOP aperture usable by the kernel mapping.
framebuffer_boot_draw:
    push rbx
    mov rdi, [r12 + CTX_FB_BASE]
    mov rsi, [r12 + CTX_FB_SIZE]
    call vm_map_framebuffer
    test rax, rax
    jz .Lframebuffer_boot_done
    mov rbx, rax
    mov rdi, rax
    call framebuffer_draw
    jc .Lframebuffer_boot_done
    mov rdx, [r12 + CTX_WORKSPACE]
    mov [rdx + FB_VIRTUAL_ADDRESS], rbx
    lea rsi, [rip + framebuffer_ready_message]
    call serial_string
.Lframebuffer_boot_done:
    pop rbx
    ret

framebuffer_ready_message: .asciz "INV kernel: GOP framebuffer calibration drawn\r\n"
