.kobject
.entry probe_entry
.global launch_admit
.global vm_zero_frame
.global process_exec
.global frame_free
.extern native_validate
.include "boot/abi.inc"

    .long IMAGE_MAGIC, IMAGE_VERSION, 0, 0
probe_entry:
    cli
    cld
    mov r12, rdi
    call serial_init
    cmp dword ptr [r12 + CTX_MAGIC], HANDOFF_MAGIC
    jne failed
    cmp qword ptr [r12 + CTX_DESCRIPTOR_SIZE], 40
    jb failed
    cmp dword ptr [r12 + CTX_DESCRIPTOR_VERSION], 1
    jne failed
    lea rax, [r12 + PAGE_SIZE]
    cmp rax, [r12 + CTX_MAP]
    jne failed

    lea rsi, [rip + valid_image]
    mov ecx, 17
    xor r8d, r8d
    call native_validate
    jc failed
    cmp edx, 16
    jne failed
    cmp r10d, 1
    jne failed
    lea rsi, [rip + invalid_image]
    mov ecx, 17
    xor r8d, r8d
    call native_validate
    jnc failed
    lea rsi, [rip + passing]
    call serial_string
    mov al, 0x10
    jmp stop
failed:
    lea rsi, [rip + failing]
    call serial_string
    mov al, 0x11
stop:
    mov dx, 0xf4
    out dx, al
    hlt

# The probe calls only the production leaf validator. Supply fail-closed
# definitions for the remaining external references in the kernel unit.
launch_admit:
    mov rax, -38
    ret
vm_zero_frame:
    stc
    ret
process_exec:
    stc
    ret
frame_free:
    stc
    ret

valid_image:
    .long 0x31585649, 1, 17, 16
    .byte 0xc3
invalid_image:
    .long 0x31585649, 1, 17, 17
    .byte 0xc3

.include "boot/serial-prefix.inc"
passing: .incbin "messages/passing.bin"
failing: .incbin "messages/failing.bin"
