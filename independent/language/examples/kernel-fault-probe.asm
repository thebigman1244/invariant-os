.kobject2
.entry entry
.global serial_string
.global serial_hex64
.global print_newline
.global process_fault
.extern cpu_init
.extern frame_init
.extern vm_init
.extern heap_init
.extern heap_selftest
.extern framebuffer_boot_draw
.include "boot/abi.inc"

image_start:
    .long IMAGE_MAGIC, IMAGE_VERSION, 0, 0
entry:
    cli
    cld
    mov r12, rdi
    cmp dword ptr [r12 + CTX_MAGIC], HANDOFF_MAGIC
    jne failed
    call serial_init
    call cpu_init
    mov r13, [r12 + CTX_DESCRIPTOR_SIZE]
    mov r14, [r12 + CTX_MAP_SIZE]
    mov r15, [r12 + CTX_MAP]
    call frame_init
    jc failed
    call vm_init
    jc failed
    call heap_init
    jc failed
    call heap_selftest
    jc failed
    call framebuffer_boot_draw
    lea rsi, [rip + ready]
    call serial_string

    # Exercise the original handler with a read from the unmapped null page.
    xor eax, eax
    mov eax, [rax]
failed:
    lea rsi, [rip + error]
    call serial_string
    cli
    hlt
    jmp failed

# The probe runs at CPL0. An unexpected dispatch to the task handler fails it.
process_fault:
    jmp failed

ready: .asciz "INV CPU probe: original memory and CPU setup passed\r\n"
error: .asciz "INV CPU probe: unexpected fault path\r\n"
newline: .asciz "\r\n"
.include "kernel/print-newline.inc"
.include "boot/serial.inc"
.p2align 4, 0
