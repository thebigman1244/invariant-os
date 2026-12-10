.kobject2
.entry entry
.global serial_string
.global serial_hex64
.global print_newline
.global launch_admit
.global task_fault
.extern cpu_init
.extern cpu_vector_syscall
.extern frame_init
.extern frame_owned
.extern vm_init
.extern ipc_reset
.extern scheduler_run
.extern process_smoke
.extern process_guest_start
.extern process_guest_end
.include "boot/abi.inc"
.include "kernel/cpu-layout.inc"
.include "kernel/process-probe-profile.inc"

image_start:
    .long IMAGE_MAGIC, IMAGE_VERSION, 0, 0
entry:
    cli
    cld
    mov r12, rdi
    call serial_init
    cmp dword ptr [r12 + CTX_MAGIC], HANDOFF_MAGIC
    jne failed
    call cpu_init
    mov r13, [r12 + CTX_DESCRIPTOR_SIZE]
    mov r14, [r12 + CTX_MAP_SIZE]
    mov r15, [r12 + CTX_MAP]
    call frame_init
    jc failed
    call vm_init
    jc failed
    call frame_owned
    mov r15, rax
    call scheduler_run
    jc failed
    call ipc_reset
    call process_smoke
    jc failed
    call frame_owned
    cmp rax, r15
    jne failed

    # Confirm that process_smoke restored the ring-0 gate and its original slot.
    mov rdi, [r12 + CTX_WORKSPACE]
    add rdi, CPU_IDT + 0x80 * CPU_VECTOR_STRIDE
    cmp byte ptr [rdi + 5], 0x8e
    jne failed
    mov eax, [rdi + 8]
    shl rax, 32
    movzx edx, word ptr [rdi + 6]
    shl edx, 16
    mov dx, [rdi]
    or rax, rdx
    lea rcx, [rip + cpu_vector_syscall]
    cmp rax, rcx
    jne failed

    lea rsi, [rip + passed_message]
    call serial_string
    mov al, 0x10
    jmp finish
task_fault:
failed:
    lea rsi, [rip + failed_message]
    call serial_string
    mov al, 0x11
finish:
    mov dx, 0xf4
    out dx, al
    cli
    hlt

# This image only admits the original early-process template.
native_validate:
    stc
    ret

.include "kernel/launch-admit.inc"
.p2align 4, 0
launch_catalog:
    .zero IMAGE_PROCESS_PROBE * 16
    .long process_guest_start - image_start, process_guest_end - process_guest_start, TASK_ROLE_NONE, 0
    .zero (IMAGE_DESKTOP - IMAGE_PROCESS_PROBE) * 16

passed_message: .asciz "INV process probe: scheduler, CPL3 paths, gate restore and frame reclamation passed\r\n"
failed_message: .asciz "INV process probe: bootstrap check failed\r\n"
newline: .asciz "\r\n"
.include "kernel/print-newline.inc"
.include "boot/serial.inc"
.p2align 4, 0
