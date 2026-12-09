.macro task_counter title, field
    lea rsi, [rip + \title]
    call serial_string
    mov rax, [rbx + \field]
    call serial_hex64
    call print_newline
.endm

task_validation_run:
    push rbx
    lea rdi, [rip + init_start]
    lea rsi, [rip + init_end]
    sub rsi, rdi
    mov r8d, IMAGE_SCHEDULE_INIT
    call tasks_run
    jc .Ltask_validation_fail
    mov rbx, [r12 + CTX_WORKSPACE]
    lea rdi, [rbx + VFS_HANDLE_TABLE]
    mov ecx, VFS_HANDLE_COUNT
.Ltask_check_handles:
    cmp qword ptr [rdi + VFS_HANDLE_ID], 0
    jne .Ltask_handles_leaked
    add rdi, VFS_HANDLE_STRIDE
    loop .Ltask_check_handles
    task_counter task_switches_message, TASKS_SWITCHES
    task_counter task_timer_switches_message, TASKS_TIMER_SWITCHES
    task_counter task_blocks_message, TASKS_IPC_BLOCKS
    task_counter task_wakes_message, TASKS_IPC_WAKES
    task_counter task_launches_message, TASKS_LAUNCHES
    task_counter task_reaps_message, TASKS_REAPS
    task_counter task_idle_message, TASKS_IDLE_TICKS
    cmp qword ptr [rbx + TASKS_VOLUME_STATUS], -1
    je .Ltask_no_volume_program
    task_counter task_volume_message, TASKS_VOLUME_STATUS
.Ltask_no_volume_program:
.if INVARIANT_TEST == 15
    lea rsi, [rip + task_root_message]
    call serial_string
.elseif INVARIANT_TEST == 17
    lea rsi, [rip + task_root_write_message]
    call serial_string
.elseif INVARIANT_TEST == 18
    lea rsi, [rip + task_root_readonly_message]
    call serial_string
.elseif INVARIANT_TEST == 19
    lea rsi, [rip + task_root_create_message]
    call serial_string
.elseif INVARIANT_TEST == 20
    lea rsi, [rip + task_root_create_readonly_message]
    call serial_string
.elseif INVARIANT_TEST == 21
    lea rsi, [rip + task_root_create_full_message]
    call serial_string
.endif
.if INVARIANT_TEST == 22
    lea rsi, [rip + task_input_message]
    call serial_string
.elseif INVARIANT_TEST == 24
    lea rsi, [rip + task_mouse_message]
    call serial_string
.endif
    lea rsi, [rip + task_validation_message]
    call serial_string
    clc
    jmp .Ltask_validation_done
.Ltask_validation_fail:
    mov rbx, [r12 + CTX_WORKSPACE]
    lea rsi, [rip + task_result_message]
    call serial_string
    mov rax, [rbx + TASKS_RESULT]
    call serial_hex64
    call print_newline
.Ltask_handles_leaked:
    stc
.Ltask_validation_done:
    pop rbx
    ret

task_switches_message:       .asciz "INV sched: context switches 0x"
task_timer_switches_message: .asciz "INV sched: PIT task switches 0x"
task_blocks_message:         .asciz "INV sched: IPC blocks 0x"
task_wakes_message:          .asciz "INV sched: IPC wakes 0x"
task_launches_message:       .asciz "INV sched: launched 0x"
task_reaps_message:          .asciz "INV sched: reaped 0x"
task_idle_message:           .asciz "INV sched: idle PIT ticks 0x"
task_root_message:           .asciz "INV kernel: init verified its read-only file handle\r\n"
task_root_write_message:     .asciz "INV kernel: init replaced a file through a writable handle\r\n"
task_root_readonly_message:  .asciz "INV kernel: init read persisted bytes and was denied a write grant\r\n"
task_root_create_message:    .asciz "INV kernel: init created a durable state file\r\n"
task_root_create_readonly_message: .asciz "INV kernel: init read persisted state and was denied creation\r\n"
task_root_create_full_message: .asciz "INV kernel: init was denied creation in a full root directory\r\n"
task_validation_message:     .asciz "INV kernel: init supervised eight service cycles\r\n"
task_result_message: .asciz "INV sched error: init exit status 0x"
task_volume_message: .asciz "INV sched: volume executable exit 0x"

task_input_message: .asciz "INV input: init verified native keyboard events\r\n"

.if INVARIANT_TEST == 24
task_mouse_message: .asciz "INV input: init verified native mouse and keyboard events\r\n"
.endif
