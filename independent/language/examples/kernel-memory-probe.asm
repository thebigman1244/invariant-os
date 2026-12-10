.kobject2
.entry kernel_entry
.global image_start
.extern serial_init
.extern serial_string
.extern frame_init
.extern frame_owned
.extern frame_self_test
.extern vm_init
.extern heap_init
.extern heap_selftest
.extern heap_alloc
.extern framebuffer_boot_draw
.extern vm_zero_frame
.extern vm_create_user
.extern vm_destroy_user
.extern frame_free
.include "boot/abi.inc"
.include "kernel/vm-constants.inc"
.include "kernel/framebuffer-layout.inc"

image_start:
    .long IMAGE_MAGIC, IMAGE_VERSION, 0, 0
kernel_entry:
    cli
    cld
    mov r12, rdi
    call serial_init

    cmp dword ptr [r12 + CTX_MAGIC], HANDOFF_MAGIC
    jne failed
    cmp dword ptr [r12 + CTX_DESCRIPTOR_VERSION], 1
    jne failed
    mov r13, [r12 + CTX_DESCRIPTOR_SIZE]
    mov r14, [r12 + CTX_MAP_SIZE]
    mov r15, [r12 + CTX_MAP]
    lea rax, [r12 + PAGE_SIZE]
    cmp r15, rax
    jne failed
    call frame_init
    jc failed
    test rax, rax
    jz failed
    call frame_self_test
    jc failed
    call frame_owned
    test rax, rax
    jnz failed
    lea rsi, [rip + allocator_ok]
    call serial_string

    call vm_init
    jc failed
    mov rbx, [r12 + CTX_WORKSPACE]
    mov rax, cr3
    cmp rax, [rbx + VM_ROOT]
    jne failed
    mov rax, cr0
    test eax, 0x10000
    jz failed
    mov ecx, 0xc0000080
    rdmsr
    test eax, 0x800
    jz failed

    mov rdx, [rbx + VM_PD]
    mov rdx, [rdx]
    and rdx, -PAGE_SIZE
    cmp qword ptr [rdx], 0
    jne failed
    lea rax, [r12 + STACK_GUARD_OFFSET]
    call identity_leaf
    test rdx, rdx
    jnz failed
    mov rax, [r12 + CTX_KERNEL]
    call identity_leaf
    test rdx, rdx
    js failed
    and edx, 7
    cmp edx, 1
    jne failed
    lea rsi, [rip + paging_ok]
    call serial_string

    # Build a disposable private root with one code, stack, and data page.
    call frame_owned
    mov r15, rax
    call vm_zero_frame
    jc failed
    mov r13, rax
    call vm_zero_frame
    jc failed
    mov r14, rax
    sub rsp, 80
    mov rdi, rsp
    mov ecx, 10
    xor eax, eax
    rep stosq
    call vm_zero_frame
    jc failed
    mov [rsp], rax
    mov rdi, r13
    mov rsi, r14
    mov rdx, rsp
    call vm_create_user
    test rax, rax
    jz failed
    mov rbp, rax

    mov rcx, [rbp]
    and rcx, 0 - PAGE_SIZE
    mov rax, [rcx]
    test al, 4
    jnz failed
    mov rdx, [rcx + 8]
    and rdx, 0 - PAGE_SIZE
    mov rdx, [rdx]
    and rdx, 0 - PAGE_SIZE
    mov rax, r13
    or rax, 5
    cmp [rdx], rax
    jne failed
    cmp qword ptr [rdx + 8], 0
    jne failed
    movabs r8, 0x8000000000000007
    mov rax, r14
    or rax, r8
    cmp [rdx + 16], rax
    jne failed
    cmp qword ptr [rdx + 24], 0
    jne failed
    mov rax, [rsp]
    or rax, r8
    cmp [rdx + 32], rax
    jne failed

    mov rdi, rbp
    call vm_destroy_user
    jc failed
    mov rdi, [rsp]
    call frame_free
    jc failed
    mov rdi, r14
    call frame_free
    jc failed
    mov rdi, r13
    call frame_free
    jc failed
    call frame_owned
    cmp rax, r15
    jne failed
    add rsp, 80
    lea rsi, [rip + user_maps_ok]
    call serial_string

    call heap_init
    jc failed
    call heap_selftest
    jc failed
    mov rdi, -1
    call heap_alloc
    test rax, rax
    jnz failed
    lea rsi, [rip + heap_ok]
    call serial_string

    call framebuffer_boot_draw
    mov rdx, [r12 + CTX_WORKSPACE]
    mov rdx, [rdx + FB_VIRTUAL_ADDRESS]
    mov rax, [r12 + CTX_FB_BASE]
    test rax, rax
    jz no_gop
    and rax, 0x1fffff
    movabs rcx, 0xffff800000000000
    add rax, rcx
    cmp rdx, rax
    jne failed
    lea rsi, [rip + gop_ok]
    jmp pass
no_gop:
    test rdx, rdx
    jnz failed
    lea rsi, [rip + no_gop_ok]
pass:
    call serial_string
    lea rsi, [rip + idle_message]
    call serial_string
halt:
    cli
    hlt
    jmp halt
failed:
    lea rsi, [rip + fail_message]
    call serial_string
    jmp halt

identity_leaf:
    mov rdx, [rbx + VM_PD]
    mov rcx, rax
    shr rcx, 21
    mov rdx, [rdx + rcx * 8]
    test dl, 0x80
    jnz failed
    and rdx, -PAGE_SIZE
    shr rax, 12
    and eax, 511
    mov rdx, [rdx + rax * 8]
    ret

allocator_ok: .asciz "INV memory IVKO: original frame allocator passed\r\n"
paging_ok: .asciz "INV memory IVKO: original paging installed RX, NX, WP and guards\r\n"
heap_ok: .asciz "INV memory IVKO: original heap passed\r\n"
gop_ok: .asciz "INV memory IVKO: original GOP mapping and rendering passed\r\n"
no_gop_ok: .asciz "INV memory IVKO: clean no-GOP fallback passed\r\n"
idle_message: .asciz "INV kernel: idle (CLI/HLT)\r\n"
fail_message: .asciz "INV memory IVKO: bootstrap check failed\r\n"
user_maps_ok: .asciz "INV memory IVKO: private RX/RW/NX user pages and rollback passed\r\n"
