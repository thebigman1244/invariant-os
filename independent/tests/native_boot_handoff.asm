.raw
.entry uefi_entry
.include "boot/abi.inc"

# The raw assembler currently requires this marker at byte zero.
uefi_entry:
    .long IMAGE_MAGIC, IMAGE_VERSION
    .long image_end - uefi_entry
    .long kernel_entry - uefi_entry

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
    lea rsi, [rip + boot_message]
    call serial_string
    mov al, 0x10
    jmp stop

invalid_context:
    lea rsi, [rip + error_message]
    call serial_string
    mov al, 0x11

stop:
    mov dx, 0xf4
    out dx, al
    hlt

.include "boot/serial.inc"

boot_message: .asciz "INV guest-built kernel probe: handoff validated\r\n"
error_message: .asciz "INV guest-built kernel probe: invalid handoff\r\n"
image_end:
