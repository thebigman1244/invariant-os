.kobject2
.entry entry
.global launch_admit
.global task_service_dispatch
.global vfs_release_owner
.global ipc_reset
.global ipc_send
.global ipc_receive
.global process_install_gate
.global process_restore_gate
.global pic_timer_start
.extern serial_init
.extern serial_string
.extern serial_hex64
.extern print_newline
.extern cpu_init
.extern cpu_install_irq
.extern cpu_write_gate
.extern cpu_vector_syscall
.extern cpu_vector_timer
.extern frame_init
.extern frame_owned
.extern vm_init
.extern tasks_run
.extern tasks_spawn
.extern tasks_find
.extern tasks_collect
.extern tasks_prepare
.extern tasks_publish
.extern tasks_release_resources
.include "boot/abi.inc"
.include "kernel/cpu-layout.inc"
.include "kernel/scheduled-probe-profile.inc"

.equ PROBE_SPAWN, 4
.equ PROBE_WAIT, 5
.equ PROBE_YIELD, 6
.equ PROBE_PREEMPTIONS, 7
.equ PROBE_SLEEP, 8
.equ PROBE_TRIALS, 3
.equ PROBE_KERNEL_TRIALS, 2
.equ PROBE_FAULT_STATUS, 256 + 6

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
    mov rbp, rax
    call registry_probe
    jc failed

    mov r14d, PROBE_KERNEL_TRIALS
.Lprobe_again:
    lea rdi, [rip + init_body]
    lea rsi, [rip + init_end]
    sub rsi, rdi
    mov r8d, IMAGE_SCHEDULE_INIT
    call tasks_run
    jc failed
    mov rbx, [r12 + CTX_WORKSPACE]
    cmp qword ptr [rbx + TASKS_ACTIVE], 0
    jne failed
    cmp qword ptr [rbx + TASKS_FAILURE], 0
    jne failed
    cmp qword ptr [rbx + TASKS_LAUNCHES], 1 + 3 * PROBE_TRIALS
    jne failed
    cmp qword ptr [rbx + TASKS_REAPS], 1 + 3 * PROBE_TRIALS
    jne failed
    cmp qword ptr [rbx + TASKS_IPC_BLOCKS], PROBE_TRIALS
    jne failed
    cmp qword ptr [rbx + TASKS_IPC_WAKES], PROBE_TRIALS
    jne failed
    cmp qword ptr [rbx + TASKS_TIMER_SWITCHES], 2 * PROBE_TRIALS
    jb failed
    cmp qword ptr [rbx + TASKS_IDLE_TICKS], 3
    jb failed
    lea rdi, [rbx + CPU_IDT + PROCESS_GATE * 16]
    lea rsi, [rip + cpu_vector_syscall]
    call probe_gate
    jc failed
    lea rdi, [rbx + CPU_IDT + TIMER_VECTOR * 16]
    lea rsi, [rip + cpu_vector_timer]
    call probe_gate
    jc failed
    call frame_owned
    cmp rax, rbp
    jne failed
    dec r14d
    jnz .Lprobe_again
    lea rsi, [rip + passed]
    call serial_string
    mov al, 0x10
    jmp finish

# Compare both halves of the live interrupt gate offset and its privilege.
probe_gate:
    cmp byte ptr [rdi + 5], 0x8e
    jne .Lgate_bad
    mov eax, [rdi + 8]
    shl rax, 32
    movzx edx, word ptr [rdi + 6]
    shl edx, 16
    mov dx, [rdi]
    or rax, rdx
    cmp rax, rsi
    jne .Lgate_bad
    clc
    ret
.Lgate_bad:
    stc
    ret

# A rejected span leaves frame ownership intact. A prepared PID stays
# hidden and blocks duplicate reservation until published once.
registry_probe:
    sub rsp, 8
    call receiver_request
    inc rsi
    call tasks_prepare
    cmp rax, PROCESS_BAD_ARGUMENT
    jne .Lregistry_fail
    call frame_owned
    cmp rax, rbp
    jne .Lregistry_fail
    call receiver_request
    call tasks_prepare
    cmp rax, 2
    jne .Lregistry_fail
    mov r15, rdx
    cmp qword ptr [r15 + TASK_STATE], TASK_PREPARED
    jne .Lregistry_fail
    mov edi, 2
    call tasks_find
    test rax, rax
    jnz .Lregistry_fail
    call receiver_request
    call tasks_prepare
    cmp rax, -17
    jne .Lregistry_fail
    mov rdx, r15
    call tasks_publish
    jc .Lregistry_fail
    call tasks_publish
    jnc .Lregistry_fail
    mov edi, 2
    call tasks_find
    cmp rax, r15
    jne .Lregistry_fail
    mov rdi, r15
    call tasks_release_resources
    jc .Lregistry_fail
    mov rdi, r15
    call tasks_release_resources
    jc .Lregistry_fail
    call frame_owned
    cmp rax, rbp
    jne .Lregistry_fail
    add rsp, 8
    clc
    ret
.Lregistry_fail:
    add rsp, 8
    stc
    ret

receiver_request:
    lea rdi, [rip + receiver_body]
    lea rsi, [rip + receiver_end]
    sub rsi, rdi
    mov edx, 2
    mov r8d, IMAGE_RECEIVER
    ret

# This fixture exposes only spawn and wait, with no VFS grants.
task_service_dispatch:
    cmp rax, PROBE_SPAWN
    je .Lprobe_spawn
    cmp rax, PROBE_WAIT
    je .Lprobe_wait
    mov rax, -38
    ret
.Lprobe_spawn:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lprobe_denied
    cmp rdi, 2
    je .Lprobe_receiver
    cmp rdi, 3
    je .Lprobe_sender
    cmp rdi, 4
    jne .Lprobe_no_child
    lea rdi, [rip + fault_body]
    lea rsi, [rip + fault_end]
    mov edx, 4
    mov r8d, IMAGE_FAULT_SERVICE
    jmp .Lprobe_launch
.Lprobe_sender:
    mov edi, 2
    sub rsp, 8
    call tasks_find
    add rsp, 8
    test rax, rax
    jz .Lprobe_no_child
    cmp qword ptr [rax + TASK_STATE], TASK_BLOCKED_IPC
    jne .Lprobe_would_block
    lea rdi, [rip + sender_body]
    lea rsi, [rip + sender_end]
    mov edx, 3
    mov r8d, IMAGE_SENDER
.Lprobe_launch:
    sub rsi, rdi
    jmp tasks_spawn
.Lprobe_receiver:
    sub rsp, 8
    call receiver_request
    add rsp, 8
    jmp tasks_spawn
.Lprobe_wait:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lprobe_denied
    cmp rdi, 2
    jb .Lprobe_no_child
    cmp rdi, 4
    ja .Lprobe_no_child
    sub rsp, 8
    call tasks_find
    add rsp, 8
    test rax, rax
    jz .Lprobe_no_child
    cmp qword ptr [rax + TASK_STATE], TASK_TERMINATED
    je .Lprobe_collect
    # Keep init runnable until both workers have observed preemption.
    cmp rsi, 1
    je .Lprobe_would_block
    mov rcx, [rax + TASK_PID]
    mov [r13 + TASK_WAIT_PID], rcx
    mov qword ptr [r13 + TASK_STATE], TASK_BLOCKED_JOIN
    xor eax, eax
    ret
.Lprobe_collect:
    mov rdi, rax
    jmp tasks_collect
.Lprobe_would_block:
    mov rax, -11
    ret
.Lprobe_denied:
    mov rax, -13
    ret
.Lprobe_no_child:
    mov rax, -10
    ret

vfs_release_owner:
    ret
native_validate:
    stc
    ret
# The scheduled gates replace these early handlers before enabling CPL3.
process_syscall:
process_timer_interrupt:
failed:
    push rax
    lea rsi, [rip + failure]
    call serial_string
    pop rax
    call serial_hex64
    call print_newline
    mov al, 0x11
finish:
    mov dx, 0xf4
    out dx, al
    hlt

.include "kernel/launch-admit.inc"
.p2align 4, 0
launch_catalog:
    .zero IMAGE_SCHEDULE_INIT * 16
    .long init_body - image_start, init_end - init_body, TASK_ROLE_INIT, 0
    .long receiver_body - image_start, receiver_end - receiver_body, TASK_ROLE_RECEIVER, 0
    .long sender_body - image_start, sender_end - sender_body, TASK_ROLE_SENDER, 0
    .long fault_body - image_start, fault_end - fault_body, TASK_ROLE_NONE, 0
    .zero (IMAGE_DESKTOP - IMAGE_FAULT_SERVICE) * 16

init_body:
    mov r10d, PROBE_TRIALS
.Linit_again:
    mov edi, 2
    call .Linit_spawn
    cmp rax, 2
    jne .Linit_fail
.Linit_sender_pending:
    mov eax, PROBE_YIELD
    int 0x80
    mov edi, 3
    call .Linit_spawn
    cmp rax, -11
    je .Linit_sender_pending
    cmp rax, 3
    jne .Linit_fail
    mov edi, 4
    call .Linit_spawn
    cmp rax, 4
    jne .Linit_fail
    mov edi, 3
    mov esi, 1
    call .Linit_wait
    test rax, rax
    jne .Linit_fail
    mov edi, 4
    call .Linit_wait
    cmp rax, PROBE_FAULT_STATUS
    jne .Linit_fail
    mov edi, 2
    xor esi, esi
    call .Linit_wait
    cmp rax, 42
    jne .Linit_fail
    mov edi, 4
    call .Linit_wait
    cmp rax, -10
    jne .Linit_fail
    dec r10d
    jnz .Linit_again
    mov eax, PROBE_SLEEP
    mov edi, 3
    int 0x80
    test rax, rax
    jne .Linit_fail
    xor edi, edi
    jmp .Linit_exit
.Linit_fail:
    mov edi, 1
.Linit_exit:
    mov eax, PROCESS_CALL_EXIT
    int 0x80
    ud2
.Linit_spawn:
    mov eax, PROBE_SPAWN
    int 0x80
    ret
.Linit_wait:
    mov eax, PROBE_WAIT
    int 0x80
    cmp rax, -11
    je .Linit_wait
    ret
init_end:

receiver_body:
    mov eax, PROCESS_CALL_SEND
    mov edi, 1
    mov esi, 99
    int 0x80
    cmp rax, -13
    jne .Lreceiver_failed
    mov eax, PROCESS_CALL_RECEIVE
    mov edi, 1
    int 0x80
    mov edi, eax
    jmp .Lreceiver_exit
.Lreceiver_failed:
    mov edi, 1
.Lreceiver_exit:
    mov eax, PROCESS_CALL_EXIT
    int 0x80
    ud2
receiver_end:

sender_body:
    mov eax, PROCESS_CALL_RECEIVE
    mov edi, 1
    int 0x80
    cmp rax, -13
    jne .Lsender_failed
.Lsender_wait:
    mov eax, PROBE_PREEMPTIONS
    int 0x80
    test rax, rax
    jz .Lsender_wait
    mov eax, PROCESS_CALL_SEND
    mov edi, 1
    mov esi, 42
    int 0x80
    test rax, rax
    jne .Lsender_failed
    xor edi, edi
    jmp .Lsender_exit
.Lsender_failed:
    mov edi, 1
.Lsender_exit:
    mov eax, PROCESS_CALL_EXIT
    int 0x80
    ud2
sender_end:

fault_body:
    mov eax, PROBE_PREEMPTIONS
    int 0x80
    test rax, rax
    jz fault_body
    ud2
fault_end:

passed: .asciz "INV scheduled probe: admission, PIT, IPC, fault isolation and frame cleanup passed\r\n"
failure: .asciz "INV scheduled probe: failure status 0x"
.include "kernel/process-gates.inc"
.include "kernel/scheduler-pic.inc"
.include "kernel/ipc-runtime.inc"
.p2align 4, 0
