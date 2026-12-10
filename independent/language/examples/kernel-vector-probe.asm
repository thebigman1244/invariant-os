.kobject2
.entry entry
.global cpu_unhandled_vector
.extern cpu_init
.extern serial_init
.extern serial_string
.include "boot/abi.inc"
.include "kernel/cpu-layout.inc"

image_start:
    .long IMAGE_MAGIC, IMAGE_VERSION, 0, 0
entry:
    cli
    cld
    mov r12, rdi
    call serial_init
    call cpu_init

    mov r11, rsp
    mov rdi, 3
    xor esi, esi
    lea r8, [rip + after_breakpoint]
    mov r9, r8
    movabs rax, 0x1234567887654321
    mov r10, rax
    int3
after_breakpoint:
    cmp rsp, r11
    jne failed

    mov rdi, 32
    lea r8, [rip + after_base_irq]
    mov r9, r8
    int 0x20
after_base_irq:
    cmp rsp, r11
    jne failed

    mov rdi, 128
    lea r8, [rip + after_high_irq]
    mov r9, r8
    int 0x80
after_high_irq:
    cmp rsp, r11
    jne failed

    mov rdi, 255
    lea r8, [rip + after_last_irq]
    mov r9, r8
    int 0xff
after_last_irq:
    cmp rsp, r11
    jne failed

    mov rdi, 13
    mov esi, 0x38
    lea r8, [rip + general_protection]
    lea r9, [rip + after_general_protection]
    mov eax, 0x38
    mov r10, rax
general_protection:
    mov ds, ax
    jmp failed
after_general_protection:
    cmp rsp, r11
    jne failed

    lea rsi, [rip + success]
    call print
    mov al, 0x10
    jmp finish
failed:
    lea rsi, [rip + failure]
    call print
    mov al, 0x11
finish:
    mov dx, 0xf4
    out dx, al
    hlt

print:
    call serial_string
    ret

# The test handler consumes R12 like the production entry. Compare the
# CPU-generated normalized frame before resuming a controlled instruction.
cpu_unhandled_vector:
    cli
    cld
    mov r12, rsp
    cmp [r12], rdi
    jne failed
    cmp [r12 + 8], rsi
    jne failed
    cmp [r12 + 16], r8
    jne failed
    cmp qword ptr [r12 + 24], CPU_CODE_SELECTOR
    jne failed
    cmp [r12 + 40], r11
    jne failed
    cmp rax, r10
    jne failed
    mov [r12 + 16], r9
    add rsp, 16
    iretq

success:
    .asciz "INV CPU vectors: normalized frames for 3, 32, 128, 255 and GP passed\r\n"
failure:
    .asciz "INV CPU vectors: interrupt frame check failed\r\n"

.p2align 4, 0
