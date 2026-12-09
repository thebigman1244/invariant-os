.intel_syntax noprefix
.text
.include "boot/abi.inc"

.equ ST_FIRMWARE_REV, 32
.equ ST_BOOT_SERVICES, 96
.equ BS_ALLOCATE_PAGES, 40
.equ BS_FREE_PAGES, 48
.equ BS_GET_MEMORY_MAP, 56
.equ BS_HANDLE_PROTOCOL, 152
.equ BS_EXIT_BOOT_SERVICES, 232
.equ BS_LOCATE_PROTOCOL, 320
.equ GOP_MODE, 24
.equ GOP_CURRENT_MODE, 4
.equ GOP_INFO, 8
.equ GOP_INFO_SIZE, 16
.equ GOP_FB_BASE, 24
.equ GOP_FB_SIZE, 32
.equ GOP_HORIZONTAL, 4
.equ GOP_VERTICAL, 8
.equ GOP_PIXEL_FORMAT, 12
.equ GOP_SCAN_LINE, 32
.equ GOP_MIN_INFO_SIZE, 36
.equ LI_DEVICE_HANDLE, 24
.equ FS_OPEN_VOLUME, 8
.equ FILE_OPEN, 8
.equ FILE_CLOSE, 16
.equ FILE_READ, 32

.equ LOADER_CODE, 1
.equ LOADER_DATA, 2
.equ EFI_INVALID_PARAMETER, 0x8000000000000002
.equ EFI_LOAD_ERROR, 0x8000000000000001

.macro checked_call object, method, message
    lea rbx, [rip + \message]
    call qword ptr [\object + \method]
    test rax, rax
    jnz fail_before_exit
.endm

# First byte in .text is the Microsoft x64 UEFI entry.
uefi_entry:
    push rbx
    push rsi
    push rdi
    push r12
    push r13
    push r14
    push r15
    sub rsp, 48  # 32-byte shadow space, fifth argument and local page pointer
    cld
    mov r15, rcx
    mov r12, [rdx + ST_BOOT_SERVICES]
    mov r14d, [rdx + ST_FIRMWARE_REV]
    xor r13d, r13d
    call serial_init
    lea rsi, [rip + loader_message]
    call serial_string

    xor ecx, ecx
    mov edx, LOADER_DATA
    mov r8d, CONTEXT_PAGES
    lea r9, [rsp + 40]
    checked_call r12, BS_ALLOCATE_PAGES, context_error
    mov r13, [rsp + 40]
    mov rdi, r13
    xor eax, eax
    mov ecx, PAGE_SIZE / 8
    rep stosq
    lea rdi, [r13 + STACK_TOP_OFFSET]
    mov [r13 + CTX_WORKSPACE], rdi
    mov ecx, WORKSPACE_BYTES / 8
    rep stosq
    mov dword ptr [r13 + CTX_MAGIC], HANDOFF_MAGIC
    mov dword ptr [r13 + CTX_FIRMWARE_REV], r14d
    lea rax, [r13 + PAGE_SIZE]
    mov [r13 + CTX_MAP], rax

    mov rcx, r15
    lea rdx, [rip + loaded_image_guid]
    lea r8, [r13 + CTX_LOADED_IMAGE]
    checked_call r12, BS_HANDLE_PROTOCOL, loaded_image_error
    mov rax, [r13 + CTX_LOADED_IMAGE]
    mov rcx, [rax + LI_DEVICE_HANDLE]
    lea rdx, [rip + filesystem_guid]
    lea r8, [r13 + CTX_FILESYSTEM]
    checked_call r12, BS_HANDLE_PROTOCOL, filesystem_error
    mov rcx, [r13 + CTX_FILESYSTEM]
    lea rdx, [r13 + CTX_ROOT]
    checked_call rcx, FS_OPEN_VOLUME, volume_error
    mov rcx, [r13 + CTX_ROOT]
    lea rdx, [r13 + CTX_FILE]
    lea r8, [rip + kernel_path]
    mov r9d, 1  # EFI_FILE_MODE_READ
    mov qword ptr [rsp + 32], 0
    checked_call rcx, FILE_OPEN, open_error

    xor ecx, ecx
    mov edx, LOADER_CODE
    mov r8d, KERNEL_PAGES
    lea r9, [r13 + CTX_KERNEL]
    checked_call r12, BS_ALLOCATE_PAGES, kernel_pages_error
    mov qword ptr [r13 + CTX_READ_SIZE], KERNEL_MAX + 1
    mov rcx, [r13 + CTX_FILE]
    lea rdx, [r13 + CTX_READ_SIZE]
    mov r8, [r13 + CTX_KERNEL]
    checked_call rcx, FILE_READ, read_error
    call close_files

    mov r14, [r13 + CTX_KERNEL]
    mov rax, [r13 + CTX_READ_SIZE]
    cmp rax, IMAGE_HEADER
    jbe bad_kernel
    cmp rax, KERNEL_MAX
    ja bad_kernel
    cmp dword ptr [r14], IMAGE_MAGIC
    jne bad_kernel
    cmp dword ptr [r14 + 4], IMAGE_VERSION
    jne bad_kernel
    cmp dword ptr [r14 + 8], eax
    jne bad_kernel
    mov edx, [r14 + 12]
    cmp edx, IMAGE_HEADER
    jb bad_kernel
    cmp rdx, rax
    jae bad_kernel
    add r14, rdx

    lea rsi, [rip + kernel_message]
    call serial_string
    call discover_framebuffer
    call read_memory_map
    lea rbx, [rip + map_error]
    test rax, rax
    jnz fail_before_exit
    mov ebx, 3

exit_services:
    mov rcx, r15
    mov rdx, [r13 + CTX_MAP_KEY]
    call qword ptr [r12 + BS_EXIT_BOOT_SERVICES]
    test rax, rax
    jz enter_kernel
    mov rdx, EFI_INVALID_PARAMETER
    cmp rax, rdx
    jne exit_failed
    dec ebx
    jz exit_failed
    call read_memory_map
    test rax, rax
    jnz exit_failed
    jmp exit_services

enter_kernel:
    cli
    cld
    lea rsp, [r13 + STACK_TOP_OFFSET]
    xor ebp, ebp
    mov rdi, r13
    jmp r14

# Keep drawing optional. The loader transfers a scalar description, never
# a pointer to firmware-owned GOP structures.
discover_framebuffer:
    sub rsp, 40
    mov qword ptr [rsp + 32], 0
    lea rcx, [rip + graphics_output_guid]
    xor edx, edx
    lea r8, [rsp + 32]
    call qword ptr [r12 + BS_LOCATE_PROTOCOL]
    test rax, rax
    jnz .Lframebuffer_discovered
    mov r10, [rsp + 32]
    test r10, r10
    jz .Lframebuffer_discovered
    mov r10, [r10 + GOP_MODE]
    test r10, r10
    jz .Lframebuffer_discovered
    mov eax, [r10 + GOP_CURRENT_MODE]
    cmp eax, [r10]  # MaxMode
    jae .Lframebuffer_discovered
    cmp qword ptr [r10 + GOP_INFO_SIZE], GOP_MIN_INFO_SIZE
    jb .Lframebuffer_discovered
    mov r11, [r10 + GOP_INFO]
    test r11, r11
    jz .Lframebuffer_discovered

    mov ecx, [r11 + GOP_HORIZONTAL]
    cmp ecx, 3
    jb .Lframebuffer_discovered
    cmp ecx, FB_MAX_WIDTH
    ja .Lframebuffer_discovered
    mov edx, [r11 + GOP_VERTICAL]
    cmp edx, 4
    jb .Lframebuffer_discovered
    cmp edx, FB_MAX_HEIGHT
    ja .Lframebuffer_discovered
    mov r8d, [r11 + GOP_SCAN_LINE]
    cmp r8d, ecx
    jb .Lframebuffer_discovered
    cmp r8d, FB_MAX_STRIDE
    ja .Lframebuffer_discovered
    mov r9d, [r11 + GOP_PIXEL_FORMAT]
    cmp r9d, 1  # Reject bit masks and BLT-only modes.
    ja .Lframebuffer_discovered

    mov eax, r8d
    imul rax, rdx
    shl rax, 2
    cmp rax, FB_MAX_BYTES
    ja .Lframebuffer_discovered
    cmp rax, [r10 + GOP_FB_SIZE]
    ja .Lframebuffer_discovered
    mov r11, [r10 + GOP_FB_BASE]
    test r11, r11
    jz .Lframebuffer_discovered
    test r11b, 3
    jnz .Lframebuffer_discovered
    mov r10, r11
    add r10, rax
    jc .Lframebuffer_discovered

    mov [r13 + CTX_FB_SIZE], rax
    mov [r13 + CTX_FB_WIDTH], ecx
    mov [r13 + CTX_FB_HEIGHT], edx
    mov [r13 + CTX_FB_STRIDE], r8d
    mov [r13 + CTX_FB_FORMAT], r9d
    mov [r13 + CTX_FB_BASE], r11
.Lframebuffer_discovered:
    add rsp, 40
    ret

read_memory_map:
    sub rsp, 40
    mov qword ptr [r13 + CTX_MAP_SIZE], MAP_CAPACITY
    lea rcx, [r13 + CTX_MAP_SIZE]
    mov rdx, [r13 + CTX_MAP]
    lea r8, [r13 + CTX_MAP_KEY]
    lea r9, [r13 + CTX_DESCRIPTOR_SIZE]
    lea rax, [r13 + CTX_DESCRIPTOR_VERSION]
    mov [rsp + 32], rax
    call qword ptr [r12 + BS_GET_MEMORY_MAP]
    add rsp, 40
    ret

bad_kernel:
    lea rbx, [rip + format_error]
    mov rax, EFI_LOAD_ERROR
fail_before_exit:
    mov r14, rax
    call print_failure
    test r13, r13
    jz return_to_firmware
    call close_files
    mov rcx, [r13 + CTX_KERNEL]
    test rcx, rcx
    jz free_context
    mov edx, KERNEL_PAGES
    call qword ptr [r12 + BS_FREE_PAGES]
free_context:
    mov rcx, r13
    mov edx, CONTEXT_PAGES
    call qword ptr [r12 + BS_FREE_PAGES]
return_to_firmware:
    mov rax, r14
    add rsp, 48
    pop r15
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbx
    ret

exit_failed:
    mov r14, rax
    lea rbx, [rip + exit_error]
    call print_failure
    cli
.Lhalt:
    hlt
    jmp .Lhalt

close_files:
    sub rsp, 40
    mov rcx, [r13 + CTX_FILE]
    test rcx, rcx
    jz close_root
    mov qword ptr [r13 + CTX_FILE], 0
    call qword ptr [rcx + FILE_CLOSE]
close_root:
    mov rcx, [r13 + CTX_ROOT]
    test rcx, rcx
    jz files_closed
    mov qword ptr [r13 + CTX_ROOT], 0
    call qword ptr [rcx + FILE_CLOSE]
files_closed:
    add rsp, 40
    ret

print_failure:
    mov rsi, rbx
    call serial_string
    mov rax, r14
    call serial_hex64
    lea rsi, [rip + newline]
    call serial_string
    ret

.include "boot/serial.inc"

.p2align 2
loaded_image_guid:
    .long 0x5b1b31a1
    .short 0x9562, 0x11d2
    .byte 0x8e, 0x3f, 0x00, 0xa0, 0xc9, 0x69, 0x72, 0x3b
filesystem_guid:
    .long 0x964e5b22
    .short 0x6459, 0x11d2
    .byte 0x8e, 0x39, 0x00, 0xa0, 0xc9, 0x69, 0x72, 0x3b
graphics_output_guid:
    .long 0x9042a9de
    .short 0x23dc, 0x4a38
    .byte 0x96, 0xfb, 0x7a, 0xde, 0xd0, 0x80, 0x51, 0x6a
kernel_path:
    .short 92, 'K', 'E', 'R', 'N', 'E', 'L', '.', 'B', 'I', 'N', 0

loader_message:       .asciz "INV loader: UEFI x86-64 entry\r\n"
kernel_message:       .asciz "INV loader: KERNEL.BIN validated\r\n"
context_error:        .asciz "INV loader error: allocate boot context 0x"
loaded_image_error:   .asciz "INV loader error: loaded-image protocol 0x"
filesystem_error:     .asciz "INV loader error: boot-volume filesystem protocol 0x"
volume_error:         .asciz "INV loader error: open boot volume 0x"
open_error:           .asciz "INV loader error: open KERNEL.BIN 0x"
kernel_pages_error:   .asciz "INV loader error: allocate kernel pages 0x"
read_error:           .asciz "INV loader error: read KERNEL.BIN 0x"
format_error:         .asciz "INV loader error: invalid KERNEL.BIN header or bounds 0x"
map_error:            .asciz "INV loader error: get memory map 0x"
exit_error:           .asciz "INV loader error: exit boot services 0x"
newline:              .asciz "\r\n"
