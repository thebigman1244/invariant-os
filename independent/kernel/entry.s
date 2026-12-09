.intel_syntax noprefix
.text
.include "boot/abi.inc"

image_start:
    .long IMAGE_MAGIC, IMAGE_VERSION
    .long image_end - image_start
    .long kernel_entry - image_start

kernel_entry:
    cli
    cld
    mov r12, rdi
    call serial_init

    cmp dword ptr [r12 + CTX_MAGIC], HANDOFF_MAGIC
    jne invalid_context
    mov r13, [r12 + CTX_DESCRIPTOR_SIZE]
    cmp r13, 40
    jb invalid_context
    mov r14, [r12 + CTX_MAP_SIZE]
    test r14, r14
    jz invalid_context
    cmp r14, MAP_CAPACITY
    ja invalid_context
    cmp dword ptr [r12 + CTX_DESCRIPTOR_VERSION], 1
    jne invalid_context
    lea r15, [r12 + PAGE_SIZE]
    cmp r15, [r12 + CTX_MAP]
    jne invalid_context
    mov rax, r14
    xor edx, edx
    div r13
    test rdx, rdx
    jnz invalid_context

    lea rsi, [rip + boot_message]
    call serial_string
    lea rsi, [rip + firmware_message]
    call serial_string
    mov eax, [r12 + CTX_FIRMWARE_REV]
    call serial_hex64
    call print_newline

    lea rsi, [rip + cpu_message]
    call serial_string
    xor eax, eax
    cpuid
    sub rsp, 16
    mov [rsp], ebx
    mov [rsp + 4], edx
    mov [rsp + 8], ecx
    mov byte ptr [rsp + 12], 0
    mov rsi, rsp
    call serial_string
    add rsp, 16
    call print_newline

    xor ebx, ebx
    xor ebp, ebp
count_pages:
    cmp dword ptr [r15], 7  # EfiConventionalMemory
    jne next_descriptor
    add rbp, [r15 + 24]
    jc invalid_context
next_descriptor:
    inc rbx
    add r15, r13
    sub r14, r13
    jnz count_pages

    lea rsi, [rip + map_message]
    call serial_string
    mov rax, rbx
    call serial_hex64
    call print_newline
    lea rsi, [rip + pages_message]
    call serial_string
    mov rax, rbp
    call serial_hex64
    call print_newline
    lea rsi, [rip + idle_message]
    call serial_string

idle:
    cli
    hlt
    jmp idle
invalid_context:
    lea rsi, [rip + handoff_error]
    call serial_string
    jmp idle
print_newline:
    lea rsi, [rip + newline]
    jmp serial_string

.include "boot/serial.inc"

boot_message:     .asciz "Invariant OS 0.1.0 bootstrap | original kernel | boot services exited\r\n"
firmware_message: .asciz "INV kernel: firmware revision 0x"
cpu_message:      .asciz "INV kernel: CPU vendor "
map_message:      .asciz "INV kernel: memory descriptors 0x"
pages_message:    .asciz "INV kernel: conventional 4 KiB pages 0x"
idle_message:     .asciz "INV kernel: idle (CLI/HLT)\r\n"
handoff_error:    .asciz "INV kernel error: invalid handoff\r\n"
newline:          .asciz "\r\n"
image_end:
