# Display discovery is optional. Preserve the existing boot path on machines
# without a linear GOP aperture usable by the kernel mapping.
framebuffer_boot_draw:
    sub rsp, 8
    mov rdi, [r12 + CTX_FB_BASE]
    mov rsi, [r12 + CTX_FB_SIZE]
    call vm_map_framebuffer
    test rax, rax
    jz .Lframebuffer_boot_done
    mov rdi, rax
    call framebuffer_draw
    jc .Lframebuffer_boot_done
    lea rsi, [rip + framebuffer_ready_message]
    call serial_string
.Lframebuffer_boot_done:
    add rsp, 8
    ret

framebuffer_ready_message: .asciz "INV kernel: GOP framebuffer calibration drawn\r\n"
