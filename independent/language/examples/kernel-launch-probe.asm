.kobject2
.entry probe_entry
.global image_start
.extern serial_init
.extern serial_string
.extern launch_admit
.extern init_start
.extern init_end
.extern native_status
.extern native_status_end
.extern native_bad_entry
.extern native_bad_entry_end
.extern process_guest_start
.extern process_guest_end
.extern receiver_start
.extern receiver_end
.extern sender_start
.extern sender_end
.extern fault_service_start
.extern fault_service_end
.include "kernel/launch-probe-profile.inc"

image_start:
    .long IMAGE_MAGIC, IMAGE_VERSION, 0, 0
probe_entry:
    cli
    cld
    call serial_init

    lea rdi, [rip + process_guest_start]
    lea rsi, [rip + process_guest_end]
    sub rsi, rdi
    mov r8d, IMAGE_PROCESS_PROBE
    call launch_admit
    test rax, rax
    jne failed
    cmp r9d, TASK_ROLE_NONE
    jne failed

    lea rdi, [rip + receiver_start]
    lea rsi, [rip + receiver_end]
    sub rsi, rdi
    mov r8d, IMAGE_RECEIVER
    call launch_admit
    test rax, rax
    jne failed
    cmp r9d, TASK_ROLE_RECEIVER
    jne failed

    lea rdi, [rip + sender_start]
    lea rsi, [rip + sender_end]
    sub rsi, rdi
    mov r8d, IMAGE_SENDER
    call launch_admit
    test rax, rax
    jne failed
    cmp r9d, TASK_ROLE_SENDER
    jne failed

    lea rdi, [rip + fault_service_start]
    lea rsi, [rip + fault_service_end]
    sub rsi, rdi
    mov r8d, IMAGE_FAULT_SERVICE
    call launch_admit
    test rax, rax
    jne failed
    cmp r9d, TASK_ROLE_NONE
    jne failed

    lea rdi, [rip + init_start]
    lea rsi, [rip + init_end]
    sub rsi, rdi
    mov r8d, IMAGE_SCHEDULE_INIT
    call launch_admit
    test rax, rax
    jne failed
    cmp r9d, TASK_ROLE_INIT
    jne failed

    dec rsi
    call launch_admit
    cmp rax, PROCESS_BAD_ARGUMENT
    jne failed
    test r9d, r9d
    jne failed
    inc rsi
    inc rdi
    call launch_admit
    cmp rax, PROCESS_BAD_ARGUMENT
    jne failed
    test r9d, r9d
    jne failed
    dec rdi
    mov r8d, IMAGE_SENDER
    call launch_admit
    cmp rax, PROCESS_BAD_ARGUMENT
    jne failed

    mov r8d, IMAGE_DESKTOP
    call launch_admit
    cmp rax, LAUNCH_DENIED
    jne failed
    mov r8d, -1
    call launch_admit
    cmp rax, LAUNCH_DENIED
    jne failed

    lea rdi, [rip + native_status]
    lea rsi, [rip + native_status_end]
    sub rsi, rdi
    mov r8d, IMAGE_NATIVE_STATUS
    call launch_admit
    cmp rax, NATIVE_HEADER
    jne failed
    test r9d, r9d
    jne failed
    cmp r10d, 1
    jne failed

    mov r8d, IMAGE_VOLUME_IVX
    call launch_admit
.if INVARIANT_DENY_VOLUME_EXEC
    cmp rax, LAUNCH_DENIED
.else
    cmp rax, NATIVE_HEADER
.endif
    jne failed

    lea rdi, [rip + native_bad_entry]
    lea rsi, [rip + native_bad_entry_end]
    sub rsi, rdi
    mov r8d, IMAGE_NATIVE_BAD_ENTRY
    call launch_admit
    cmp rax, LAUNCH_MALFORMED
    jne failed

    lea rsi, [rip + passing]
    call serial_string
    mov al, 0x10
    jmp finish

failed:
    lea rsi, [rip + failing]
    call serial_string
    mov al, 0x11
finish:
    mov dx, 0xf4
    out dx, al
    hlt

passing: .incbin "messages/catalog-passing.bin"
failing: .incbin "messages/catalog-failing.bin"

# Place the next object at the alignment required by the catalog.
.p2align 4, 0
