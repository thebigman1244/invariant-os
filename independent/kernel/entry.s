.intel_syntax noprefix
.text
.include "boot/abi.inc"
# Kernel-owned executable IDs are stable across build profiles.
.equ IMAGE_VOLUME_IVX, 0
.equ IMAGE_PROCESS_PROBE, 1
.equ IMAGE_NATIVE_BAD_ENTRY, 2
.equ IMAGE_NATIVE_STATUS, 3
.equ IMAGE_NATIVE_OVERFLOW, 4
.equ IMAGE_SCHEDULE_INIT, 5
.equ IMAGE_RECEIVER, 6
.equ IMAGE_SENDER, 7
.equ IMAGE_FAULT_SERVICE, 8
.equ IMAGE_CONSOLE, 9
.equ IMAGE_EDITOR, 10
.equ IMAGE_SURFACE_INIT, 11
.equ IMAGE_SURFACE_PEER, 12
.equ IMAGE_SURFACE_INPUT_INIT, 13
.equ IMAGE_SURFACE_INPUT_PEER, 14
.equ IMAGE_NET_INIT, 15
.equ IMAGE_NET_PEER, 16
.equ IMAGE_DESKTOP, 17

.equ TASK_ROLE_NONE, 0
.equ TASK_ROLE_INIT, 1
.equ TASK_ROLE_RECEIVER, 2
.equ TASK_ROLE_SENDER, 3
.equ LAUNCH_MALFORMED, -8
.equ LAUNCH_DENIED, -13
.equ CONSOLE_ACTIVE, 106016
.if INVARIANT_DESKTOP && (INVARIANT_TEST || INVARIANT_CONSOLE)
.error "the desktop is a separate boot mode"
.endif
.if (INVARIANT_TEST == 25 || INVARIANT_TEST == 31) && INVARIANT_CONSOLE
.error "the surface scene and the native console are separate boot profiles"
.endif
.equ INVARIANT_SURFACE_INPUT, INVARIANT_DESKTOP || INVARIANT_TEST == 31
.equ INVARIANT_SURFACES, INVARIANT_SURFACE_INPUT || INVARIANT_TEST == 25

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
    call cpu_init
    lea rsi, [rip + cpu_tables_message]
    call serial_string

.if INVARIANT_TEST == 1
    ud2
.endif
.if INVARIANT_TEST == 5
    xor esp, esp
    ud2
.endif
.if INVARIANT_TEST == 7
    call synthetic_frames_test
    jc init_failure
    lea rsi, [rip + synthetic_frames_message]
    call serial_string
.endif
    # The descriptor-report loop exhausted r14 and advanced r15.
    mov r14, [r12 + CTX_MAP_SIZE]
    mov r15, [r12 + CTX_MAP]
    call frame_init
    jc init_failure
    lea rsi, [rip + frames_message]
    mov rbx, rax
    call serial_string
    mov rax, rbx
    call serial_hex64
    call print_newline
    call frame_self_test
    jc init_failure

    call vm_init
    jc init_failure
    call framebuffer_boot_draw
    lea rsi, [rip + vm_message]
    call serial_string

.if INVARIANT_TEST == 2
    xor eax, eax
    mov rax, [rax]
.endif
.if INVARIANT_TEST == 3
    mov rax, [r12 + CTX_KERNEL]
    mov byte ptr [rax], 0
.endif

    call heap_init
    jc init_failure
    call heap_selftest
    jc init_failure
    lea rsi, [rip + heap_message]
    call serial_string
    call frame_owned
    mov r15, rax
    call scheduler_run
    jc init_failure
    call ipc_self_test
    jc init_failure
    call process_smoke
    jc init_failure
    lea rsi, [rip + process_message]
    call serial_string
    lea rsi, [rip + ipc_message]
    call serial_string
    call root_prepare
    call keyboard_init
.if INVARIANT_TEST == 24
    jc init_failure
    call mouse_init
    jc init_failure
.endif
    call task_validation_run
    jc init_failure
    call native_self_test
    jc init_failure
.if INVARIANT_TEST == 32
    call launch_catalog_test
    jc init_failure
.elseif INVARIANT_TEST == 33
    call user_data_test
    jc init_failure
.endif
    lea rsi, [rip + native_message]
    call serial_string
.if INVARIANT_TEST == 10
    call virtio_block_self_test
    jc init_failure
    lea rsi, [rip + virtio_test_message]
    call serial_string
.endif
.if INVARIANT_TEST == 11
    call virtio_block_init
    jnc init_failure
    lea rsi, [rip + virtio_absent_message]
    call serial_string
.endif
.if INVARIANT_TEST >= 12 && INVARIANT_TEST <= 14
    call volume_validation
    jc init_failure
.endif
.if INVARIANT_TEST == 16
    call generation_commit_test
    jc init_failure
.endif
.if INVARIANT_TEST == 25
    call surface_fixture_run
    jc init_failure
.elseif INVARIANT_TEST == 31
    call surface_input_fixture_run
    jc init_failure
.elseif INVARIANT_TEST == 26
    call virtio_net_exchange
    jc init_failure
    lea rsi, [rip + virtio_net_test_message]
    call serial_string
.elseif INVARIANT_TEST == 27
    call ipv4_echo_test
    jc init_failure
    lea rsi, [rip + ipv4_echo_test_message]
    call serial_string
.elseif INVARIANT_TEST == 28
    call arp_echo_test
    jc init_failure
    lea rsi, [rip + arp_echo_test_message]
    call serial_string
.elseif INVARIANT_TEST == 29
    call udp_test
    jc init_failure
    lea rsi, [rip + udp_test_message]
    call serial_string
.elseif INVARIANT_TEST == 30
    call net_task_fixture_run
    jc init_failure
.endif
.if INVARIANT_CONSOLE
    call console_boot
    jc init_failure
.elseif INVARIANT_DESKTOP
    call desktop_boot
    jc init_failure
.endif
.if !INVARIANT_INSTALLED_DISK
    call root_finish
.endif
    call frame_owned
    cmp r15, rax
    jne init_failure
    mov rbx, rax
    lea rsi, [rip + owned_message]
    call serial_string
    mov rax, rbx
    call serial_hex64
    call print_newline
    lea rsi, [rip + idle_message]
    call serial_string
.if INVARIANT_CONSOLE || INVARIANT_DESKTOP
    # The optional QEMU export device observes this only after clean shutdown.
    mov dx, 0xf4
    mov eax, 0x10
    out dx, eax
.endif

idle:
    cli
    hlt
    jmp idle
init_failure:
    lea rsi, [rip + init_error]
    call serial_string
    jmp idle
invalid_context:
    lea rsi, [rip + handoff_error]
    call serial_string
    jmp idle
print_newline:
    lea rsi, [rip + newline]
    jmp serial_string

.include "boot/serial.inc"
.include "kernel/cpu.inc"
.include "kernel/frames.inc"
.if INVARIANT_TEST == 7
.include "tests/frames.inc"
.endif
.include "kernel/paging.inc"
.include "kernel/mmio.inc"
.include "kernel/framebuffer.inc"
.include "kernel/framebuffer_boot.inc"
.include "kernel/heap.inc"
.include "kernel/scheduler.inc"
.include "kernel/process.inc"
.include "kernel/ipc.inc"
.include "kernel/native.inc"
.include "kernel/launch.inc"
.include "kernel/launch-checks.inc"
.if INVARIANT_TEST == 32
.include "tests/launch.inc"
.endif
.include "kernel/tasks.inc"
.if INVARIANT_TEST == 33
.include "tests/user_data.inc"
.endif
.if INVARIANT_SURFACES
.include "kernel/surface.inc"
.endif
.include "kernel/virtio_blk.inc"
.if INVARIANT_TEST >= 26 && INVARIANT_TEST <= 30
.include "kernel/virtio_net.inc"
.endif
.if INVARIANT_TEST >= 27 && INVARIANT_TEST <= 30
.include "kernel/ipv4.inc"
.endif
.if INVARIANT_TEST == 27 || INVARIANT_TEST == 28
.include "kernel/ipv4_echo.inc"
.endif
.if INVARIANT_TEST >= 28 && INVARIANT_TEST <= 30
.include "kernel/arp.inc"
.endif
.if INVARIANT_TEST == 29 || INVARIANT_TEST == 30
.include "kernel/udp.inc"
.endif
.if INVARIANT_TEST == 30
.include "kernel/net_task.inc"
.endif
.include "fs/volume.inc"
.include "fs/commit.inc"
.if INVARIANT_TEST == 16
.include "tests/commit.inc"
.endif
.if INVARIANT_TEST >= 12 && INVARIANT_TEST <= 14
.include "tests/volume.inc"
.endif
.include "kernel/services.inc"
.include "kernel/keyboard.inc"
.if INVARIANT_TEST == 24 || INVARIANT_SURFACE_INPUT || INVARIANT_CONSOLE
.include "kernel/mouse.inc"
.endif
.if INVARIANT_SURFACE_INPUT
.include "kernel/console_pointer.inc"
.include "kernel/surface_input.inc"
.endif
.include "kernel/input.inc"
.if INVARIANT_CONSOLE
.include "kernel/console.inc"
.include "kernel/text_screen.inc"
.include "kernel/console_pointer.inc"
.include "userland/console.inc"
.include "userland/editor.inc"
.elseif INVARIANT_DESKTOP
.include "kernel/desktop.inc"
.include "userland/desktop.inc"
.endif
.include "fs/root.inc"
.include "fs/handles.inc"
.if !INVARIANT_INSTALLED_DISK
.if V6_NEXT_ID + 4 > VFS_NEXT_HANDLE
    .error "V6 metadata overlaps handle state"
.endif
.endif
.include "fs/write.inc"
.if !INVARIANT_INSTALLED_DISK
.include "fs/v6_write.inc"
.endif
.include "kernel/usercopy.inc"
.include "userland/init.inc"
.include "tests/schedule.inc"
.if INVARIANT_TEST == 30
.include "tests/net_task.inc"
.endif
.if INVARIANT_TEST == 25
.include "tests/surface.inc"
.elseif INVARIANT_TEST == 31
.include "tests/surface_input.inc"
.endif

boot_message:     .asciz "Invariant OS 0.2.0 development | original kernel | boot services exited\r\n"
firmware_message: .asciz "INV kernel: firmware revision 0x"
cpu_message:      .asciz "INV kernel: CPU vendor "
map_message:      .asciz "INV kernel: memory descriptors 0x"
pages_message:    .asciz "INV kernel: conventional 4 KiB pages 0x"
cpu_tables_message: .asciz "INV kernel: GDT/TSS/IDT ready\r\n"
frames_message:     .asciz "INV kernel: allocatable frames 0x"
vm_message:         .asciz "INV kernel: owned paging (NX, WP, guards)\r\n"
heap_message:       .asciz "INV kernel: heap allocation checked\r\n"
process_message:    .asciz "INV kernel: two CPL3 images used private pages and syscalls\r\n"
ipc_message:        .asciz "INV kernel: CPL3 capability FIFO transfer and denials checked\r\n"
native_message:     .asciz "INV kernel: compiled IVX1 tasks returned 42 and overflow status 255\r\n"
virtio_test_message:   .asciz "INV kernel: virtio block I/O and flush checked\r\n"
virtio_absent_message: .asciz "INV kernel: absent virtio block device handled\r\n"
owned_message:      .asciz "INV kernel: allocator frames in use 0x"
init_error:         .asciz "INV kernel error: initialization failed\r\n"
idle_message:     .asciz "INV kernel: idle (CLI/HLT)\r\n"
handoff_error:    .asciz "INV kernel error: invalid handoff\r\n"
newline:          .asciz "\r\n"
image_end:
