.equ INIT_SYS_KEYBOARD_POLL, 19
.equ INIT_SYS_IDENTITY, 0
.equ INIT_SYS_EXIT, 1
.equ INIT_SYS_SEND, 2
.equ INIT_SYS_RECEIVE, 3
.equ INIT_SYS_SPAWN, 4
.equ INIT_SYS_WAIT, 5
.equ INIT_SYS_YIELD, 6
.equ INIT_SYS_SLEEP, 8
.equ INIT_SYS_ROOT_READ, 9
.equ INIT_SYS_ROOT_OPEN, 10
.equ INIT_SYS_ROOT_CLOSE, 11
.equ INIT_SYS_ROOT_OPEN_PATH, 12
.equ INIT_SYS_ROOT_BULK, 13
.equ INIT_SYS_ROOT_DIR, 14
.equ INIT_SYS_ROOT_LAUNCH, 15
.equ INIT_SYS_ROOT_OPEN_WRITE, 16
.equ INIT_SYS_ROOT_REPLACE, 17
.equ INIT_SYS_ROOT_CREATE_STATE, 18
.equ INIT_TRIALS, 8
.equ INIT_FOREIGN_WRITE_HANDLE, 4
.equ INIT_PIT_SPIN_CYCLES, 50000000
.equ INIT_FAULT_STATUS, 256 + 6

# PID 1 starts and supervises each group of services. The blocked receiver
# waits while the sender and fault service run.
init_start:
    mov r10d, INIT_TRIALS
    mov r9d, 10
    mov eax, INIT_SYS_IDENTITY
    int 0x80
    cmp rax, 1
    jne .Linit_exit_error
.if INVARIANT_TEST == 15
    mov r9d, 22
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    mov edi, 0x40000ffb
    mov esi, 9
    int 0x80
    cmp rax, -14
    jne .Linit_exit_error
    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    mov rdi, -2
    int 0x80
    cmp rax, -14
    jne .Linit_exit_error
    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_root_other]
    mov esi, 9
    int 0x80
    cmp rax, -2
    jne .Linit_exit_error
    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_root_name]
    mov esi, 9
    int 0x80
    test rax, rax
    jle .Linit_exit_error
    inc r9d
    mov rdi, rax
    xor esi, esi
    lea r8, [rip + .Linit_root_expected]
    lea r11, [rip + .Linit_root_expected_end]
.Linit_root_check:
    mov eax, INIT_SYS_ROOT_READ
    int 0x80
    movzx ecx, byte ptr [r8]
    cmp rax, rcx
    jne .Linit_exit_error
    inc r8
    inc rsi
    cmp r8, r11
    jb .Linit_root_check
    mov eax, INIT_SYS_ROOT_READ
    int 0x80
    cmp rax, -22
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_CLOSE
    int 0x80
    test rax, rax
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_READ
    xor esi, esi
    int 0x80
    cmp rax, -13
    jne .Linit_exit_error
    mov rdx, rdi
    sub rsp, 16
    movabs rax, 0x78742e6f6c6c6568  # hello.tx
    mov [rsp], rax
    mov byte ptr [rsp + 8], 't'
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    mov rdi, rsp
    mov esi, 9
    int 0x80
    add rsp, 16
    test rax, rax
    jle .Linit_exit_error
    cmp rax, rdx
    je .Linit_exit_error
    cmp rax, 2
    jne .Linit_exit_error
    call .Linit_check_bulk
    test eax, eax
    jne .Linit_exit_error
.endif

.if INVARIANT_TEST == 17 || INVARIANT_TEST == 18
    call .Linit_check_write
.endif
.if INVARIANT_TEST >= 19 && INVARIANT_TEST <= 21
    call .Linit_check_creation
.endif

.if !INVARIANT_DESKTOP
    # The optional root volume may supply one startup program for init.
    mov r9d, 28
    lea rdi, [rip + .Linit_volume_program]
    mov esi, 11
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    int 0x80
    cmp rax, -2
    je .Linit_trial
    test rax, rax
    jle .Linit_exit_error
    mov rdi, rax
    mov eax, INIT_SYS_ROOT_LAUNCH
    int 0x80
    mov r8, rax
    mov eax, INIT_SYS_ROOT_CLOSE
    int 0x80
    test rax, rax
    jne .Linit_exit_error
    cmp r8, LAUNCH_MALFORMED
    je .Linit_trial
.if INVARIANT_DENY_VOLUME_EXEC
    cmp r8, LAUNCH_DENIED
    je .Linit_trial
.endif
    cmp r8, 5
    jne .Linit_exit_error
    mov rdi, r8
    mov eax, INIT_SYS_WAIT
    int 0x80
    test rax, rax
    js .Linit_exit_error

.endif
.Linit_trial:
.if INVARIANT_TEST == 22
    cmp r10d, INIT_TRIALS
    jne .Linit_after_keyboard
    call .Linit_keyboard_check
    test eax, eax
    jne .Linit_exit_error
.Linit_after_keyboard:
.endif
.if INVARIANT_TEST == 24
    cmp r10d, INIT_TRIALS
    jne .Linit_after_mouse
    call .Linit_mouse_check
    test eax, eax
    jne .Linit_exit_error
.Linit_after_mouse:
.endif
    mov r9d, 11
    mov eax, INIT_SYS_SPAWN
    mov edi, 1
    int 0x80
    cmp rax, 2
    jne .Linit_exit_error

    mov r9d, 12
    mov eax, INIT_SYS_YIELD
    int 0x80
    test rax, rax
    js .Linit_exit_error

    mov r9d, 13
    mov eax, INIT_SYS_SPAWN
    mov edi, 2
    int 0x80
    cmp rax, 3
    jne .Linit_exit_error

    mov r9d, 14
    mov eax, INIT_SYS_SPAWN
    mov edi, 3
    int 0x80
    cmp rax, 4
    jne .Linit_exit_error

    mov r9d, 19
    mov eax, INIT_SYS_SLEEP
    mov edi, 2
    int 0x80
    test rax, rax
    jne .Linit_exit_error

    mov r9d, 15
    mov eax, INIT_SYS_WAIT
    mov edi, 2
    int 0x80
    cmp rax, 42
    jne .Linit_exit_error

    mov r9d, 16
    mov eax, INIT_SYS_WAIT
    mov edi, 3
    int 0x80
    test rax, rax
    jne .Linit_exit_error

    mov r9d, 17
    mov eax, INIT_SYS_WAIT
    mov edi, 4
    int 0x80
    cmp rax, INIT_FAULT_STATUS
    jne .Linit_exit_error

    mov r9d, 18
    mov eax, INIT_SYS_WAIT
    mov edi, 4
    int 0x80
    test rax, rax
    jns .Linit_exit_error

    dec r10d
    jnz .Linit_trial

    mov r9d, 20
    mov eax, INIT_SYS_SLEEP
    xor edi, edi
    int 0x80
    cmp rax, -22
    jne .Linit_exit_error
    mov eax, INIT_SYS_SLEEP
    mov edi, 3
    int 0x80
    test rax, rax
    jne .Linit_exit_error
    xor edi, edi
    jmp .Linit_exit

.Linit_exit_error:
    mov edi, r9d
.Linit_exit:
    mov eax, INIT_SYS_EXIT
    int 0x80
    ud2
.Linit_volume_program: .ascii "service.ivx"
.if INVARIANT_TEST == 15
.Linit_check_bulk:
    push r10
    sub rsp, 64
    mov r9d, 27
    xor edi, edi
    mov rsi, rsp
    mov eax, INIT_SYS_ROOT_DIR
    int 0x80
    cmp rax, 1
    jne .Linit_bulk_fail
    cmp byte ptr [rsp], 'h'
    jne .Linit_bulk_fail
    mov edi, 1
    mov eax, INIT_SYS_ROOT_DIR
    int 0x80
    cmp rax, 1
    jne .Linit_bulk_fail
    mov edi, 2
    mov eax, INIT_SYS_ROOT_DIR
    int 0x80
    test rax, rax
    jne .Linit_bulk_fail
    mov rdi, rsp
    mov esi, 10
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    int 0x80
    test rax, rax
    jle .Linit_bulk_fail
    mov rdi, rax
    xor esi, esi
    mov edx, 0x40000000
    mov r10d, 32
    mov eax, INIT_SYS_ROOT_BULK
    int 0x80
    cmp rax, -14
    jne .Linit_bulk_fail
    mov edx, 0x40002fff
    mov r11b, [rdx]
    mov eax, INIT_SYS_ROOT_BULK
    int 0x80
    cmp rax, -14
    jne .Linit_bulk_fail
    cmp [rdx], r11b
    jne .Linit_bulk_fail
    mov rdx, rsp
    mov eax, INIT_SYS_ROOT_BULK
    int 0x80
    mov r8, rdi
    lea rsi, [rip + .Linit_readme]
    lea rcx, [rip + .Linit_readme_end]
    sub rcx, rsi
    cmp rax, rcx
    jne .Linit_bulk_fail
    mov rdi, rsp
    repe cmpsb
    jne .Linit_bulk_fail
    mov rdi, r8
    mov rsi, rax
    mov eax, INIT_SYS_ROOT_BULK
    int 0x80
    test rax, rax
    jne .Linit_bulk_fail
    mov eax, INIT_SYS_ROOT_CLOSE
    int 0x80
    jmp .Linit_bulk_return
.Linit_bulk_fail:
    mov eax, 1
.Linit_bulk_return:
    add rsp, 64
    pop r10
    ret
.Linit_readme: .ascii "Native volume format 1.\n"
.Linit_readme_end:
.Linit_root_name: .ascii "hello.txt"
.Linit_root_other: .ascii "other.txt"
.Linit_root_expected: .ascii "Invariant read from a persistent volume.\n"
.Linit_root_expected_end:
.endif
.if INVARIANT_TEST == 17 || INVARIANT_TEST == 18
.Linit_write_name: .ascii "hello.txt"
.Linit_write_other: .ascii "other.txt"
.Linit_write_bytes: .ascii "One durable user replacement.\n"
.Linit_write_end:
.equ INIT_WRITE_BYTES, .Linit_write_end - .Linit_write_bytes

.Linit_check_write:
    mov r9d, 40
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_write_name]
    mov esi, 9
    int 0x80
    test rax, rax
    jle .Linit_exit_error
    mov r14, rax

.if INVARIANT_TEST == 17
    # The read handle cannot replace a file, and the grant is path-specific.
    inc r9d
    mov eax, INIT_SYS_ROOT_REPLACE
    mov rdi, r14
    lea rsi, [rip + .Linit_write_bytes]
    mov edx, offset INIT_WRITE_BYTES
    int 0x80
    cmp rax, -13
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_OPEN_WRITE
    lea rdi, [rip + .Linit_write_other]
    mov esi, 9
    int 0x80
    cmp rax, -13
    jne .Linit_exit_error
.endif

    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_WRITE
    lea rdi, [rip + .Linit_write_name]
    mov esi, 9
    int 0x80
.if INVARIANT_TEST == 17
    test rax, rax
    jle .Linit_exit_error
    mov r15, rax
    mov eax, INIT_SYS_ROOT_READ
    mov rdi, r15
    xor esi, esi
    int 0x80
    cmp rax, -13
    jne .Linit_exit_error

    # Neither a bad source nor a bad length starts a transaction.
    inc r9d
    mov eax, INIT_SYS_ROOT_REPLACE
    mov esi, 0x40000fff
    mov edx, 2
    int 0x80
    cmp rax, -14
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_REPLACE
    lea rsi, [rip + .Linit_write_bytes]
    xor edx, edx
    int 0x80
    cmp rax, -22
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_REPLACE
    mov edx, 513
    int 0x80
    cmp rax, -22
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_READ
    mov rdi, r14
    xor esi, esi
    int 0x80
    cmp rax, 'O'
    jne .Linit_exit_error

    inc r9d
    mov eax, INIT_SYS_ROOT_REPLACE
    mov rdi, r15
    lea rsi, [rip + .Linit_write_bytes]
    mov edx, offset INIT_WRITE_BYTES
    int 0x80
    cmp rax, offset INIT_WRITE_BYTES
    jne .Linit_exit_error

    # A completed commit replaces the mount. Old handles must stay revoked.
    inc r9d
    mov eax, INIT_SYS_ROOT_REPLACE
    int 0x80
    cmp rax, -13
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_READ
    mov rdi, r14
    xor esi, esi
    int 0x80
    cmp rax, -13
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_write_name]
    mov esi, 9
    int 0x80
    test rax, rax
    jle .Linit_exit_error
    cmp rax, r14
    je .Linit_exit_error
    mov r14, rax
.else
    cmp rax, -30
    jne .Linit_exit_error
.endif

    inc r9d
    push r10
    sub rsp, 64
    mov eax, INIT_SYS_ROOT_BULK
    mov rdi, r14
    xor esi, esi
    mov rdx, rsp
    mov r10d, 64
    int 0x80
    cmp rax, offset INIT_WRITE_BYTES
    jne .Linit_exit_error
    mov rdi, rsp
    lea rsi, [rip + .Linit_write_bytes]
    mov ecx, offset INIT_WRITE_BYTES
    repe cmpsb
    jne .Linit_exit_error
    add rsp, 64
    pop r10

.if INVARIANT_TEST == 17
    # Keep a live write handle for the receiver's cross-task denial test.
    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_WRITE
    lea rdi, [rip + .Linit_write_name]
    mov esi, 9
    int 0x80
    cmp rax, INIT_FOREIGN_WRITE_HANDLE
    jne .Linit_exit_error
.endif
    ret

.endif
.if INVARIANT_TEST >= 19 && INVARIANT_TEST <= 21
.Linit_create_hello: .ascii "hello.txt"
.Linit_create_state: .ascii "state.txt"
.Linit_create_bytes: .ascii "State created by native init.\n"
.Linit_create_end:
.equ INIT_CREATE_BYTES, .Linit_create_end - .Linit_create_bytes

.Linit_check_creation:
    mov r9d, 50
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_create_hello]
    mov esi, 9
    int 0x80
    test rax, rax
    jle .Linit_exit_error
    mov r14, rax

.if INVARIANT_TEST == 19
    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_create_state]
    mov esi, 9
    int 0x80
    cmp rax, -2
    jne .Linit_exit_error

    inc r9d
    mov eax, INIT_SYS_ROOT_CREATE_STATE
    mov edi, 0x40000fff
    mov esi, 2
    int 0x80
    cmp rax, -14
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_CREATE_STATE
    lea rdi, [rip + .Linit_create_bytes]
    xor esi, esi
    int 0x80
    cmp rax, -22
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_CREATE_STATE
    mov esi, 513
    int 0x80
    cmp rax, -22
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_READ
    mov rdi, r14
    xor esi, esi
    int 0x80
    cmp rax, 'O'
    jne .Linit_exit_error
.endif

    inc r9d
    mov eax, INIT_SYS_ROOT_CREATE_STATE
    lea rdi, [rip + .Linit_create_bytes]
    mov esi, offset INIT_CREATE_BYTES
    int 0x80
.if INVARIANT_TEST == 19
    cmp rax, offset INIT_CREATE_BYTES
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_READ
    mov rdi, r14
    xor esi, esi
    int 0x80
    cmp rax, -13
    jne .Linit_exit_error
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_create_hello]
    mov esi, 9
    int 0x80
    test rax, rax
    jle .Linit_exit_error
    mov r14, rax
.elseif INVARIANT_TEST == 20
    cmp rax, -30
    jne .Linit_exit_error
.else
    cmp rax, -28
    jne .Linit_exit_error
.endif
    mov eax, INIT_SYS_ROOT_READ
    mov rdi, r14
    xor esi, esi
    int 0x80
    cmp rax, 'O'
    jne .Linit_exit_error

    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_PATH
    lea rdi, [rip + .Linit_create_state]
    mov esi, 9
    int 0x80
.if INVARIANT_TEST == 21
    cmp rax, -2
    jne .Linit_exit_error
    ret
.else
    test rax, rax
    jle .Linit_exit_error
    mov r15, rax

.if INVARIANT_TEST == 19
    inc r9d
    mov eax, INIT_SYS_ROOT_CREATE_STATE
    lea rdi, [rip + .Linit_create_bytes]
    mov esi, offset INIT_CREATE_BYTES
    int 0x80
    cmp rax, -17
    jne .Linit_exit_error
.endif

    inc r9d
    push r10
    sub rsp, 64
    mov eax, INIT_SYS_ROOT_BULK
    mov rdi, r15
    xor esi, esi
    mov rdx, rsp
    mov r10d, 64
    int 0x80
    cmp rax, offset INIT_CREATE_BYTES
    jne .Linit_exit_error
    mov rdi, rsp
    lea rsi, [rip + .Linit_create_bytes]
    mov ecx, offset INIT_CREATE_BYTES
    repe cmpsb
    jne .Linit_exit_error
    add rsp, 64
    pop r10

    inc r9d
    mov eax, INIT_SYS_ROOT_OPEN_WRITE
    lea rdi, [rip + .Linit_create_state]
    mov esi, 9
    int 0x80
.if INVARIANT_TEST == 19
    test rax, rax
    jle .Linit_exit_error
    mov rdi, rax
    mov eax, INIT_SYS_ROOT_CLOSE
    int 0x80
    test rax, rax
    jne .Linit_exit_error
.else
    cmp rax, -30
    jne .Linit_exit_error
.endif
    ret
.endif
.endif
.if INVARIANT_TEST == 22
.Linit_keyboard_check:
    mov r9d, 49
    lea r8, [rip + .Linit_keyboard_expected]
    lea r11, [rip + .Linit_keyboard_end]
.Linit_keyboard_next:
    mov eax, INIT_SYS_KEYBOARD_POLL
    int 0x80
    test rax, rax
    jz .Linit_keyboard_sleep
    js .Linit_keyboard_bad
    cmp al, [r8]
    jne .Linit_keyboard_bad
    inc r8
    cmp r8, r11
    jb .Linit_keyboard_next
    xor eax, eax
    ret
.Linit_keyboard_sleep:
    mov eax, INIT_SYS_SLEEP
    mov edi, 1
    int 0x80
    test rax, rax
    jz .Linit_keyboard_next
.Linit_keyboard_bad:
    mov eax, 1
    ret
.Linit_keyboard_expected:
    .byte 'a', 'A', '1', 8, 13
.Linit_keyboard_end:
.endif
.if INVARIANT_TEST == 24
.include "tests/mouse.inc"
.endif
init_end:

receiver_start:
.if INVARIANT_TEST == 24
    mov eax, MOUSE_POLL_SYSCALL
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail
.endif
    mov eax, INIT_SYS_KEYBOARD_POLL
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail
    push 0x56434552
    mov eax, INIT_SYS_IDENTITY
    int 0x80
    cmp rax, 2
    jne .Lreceiver_fail

    mov eax, INIT_SYS_ROOT_READ
    mov edi, 2  # The fixture leaves this actual handle open in init.
    xor esi, esi
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail
    mov eax, INIT_SYS_ROOT_OPEN
    mov edi, 1
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail

.if INVARIANT_TEST == 17
    mov eax, INIT_SYS_ROOT_OPEN_WRITE
    lea rdi, [rip + .Lreceiver_write_name]
    mov esi, 9
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail
    mov eax, INIT_SYS_ROOT_REPLACE
    mov edi, INIT_FOREIGN_WRITE_HANDLE
    lea rsi, [rip + .Lreceiver_write_name]
    mov edx, 9
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail
.endif
.if INVARIANT_TEST == 19
    mov eax, INIT_SYS_ROOT_CREATE_STATE
    lea rdi, [rip + .Lreceiver_create_bytes]
    mov esi, 1
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail
.endif

    mov eax, INIT_SYS_SEND
    mov edi, 1
    mov esi, 99
    int 0x80
    cmp rax, -13
    jne .Lreceiver_fail

    mov eax, INIT_SYS_RECEIVE
    mov edi, 1
    int 0x80
    cmp rax, 42
    jne .Lreceiver_fail
    cmp qword ptr [rsp], 0x56434552
    jne .Lreceiver_fail
    mov edi, eax
    jmp .Lreceiver_exit

.Lreceiver_fail:
    mov edi, 31
.Lreceiver_exit:
    mov eax, INIT_SYS_EXIT
    int 0x80
    ud2
.if INVARIANT_TEST == 17
.Lreceiver_write_name: .ascii "hello.txt"
.elseif INVARIANT_TEST == 19
.Lreceiver_create_bytes: .byte 'X'
.endif
receiver_end:

# No syscalls occur inside the spin. A timer IRQ can switch away even when
# the service has never yielded. Both service images include their own copy.
.macro init_busy_service
    rdtsc
    shl rdx, 32
    or rax, rdx
    mov r10, rax
.Lbusy_service_spin\@:
    pause
    rdtsc
    shl rdx, 32
    or rax, rdx
    sub rax, r10
    cmp rax, INIT_PIT_SPIN_CYCLES
    jb .Lbusy_service_spin\@
.endm

sender_start:
    push 0x31444e53
    mov eax, INIT_SYS_IDENTITY
    int 0x80
    cmp rax, 3
    jne .Lsender_fail

    mov eax, INIT_SYS_RECEIVE
    mov edi, 1
    int 0x80
    cmp rax, -13
    jne .Lsender_fail

    init_busy_service
    cmp qword ptr [rsp], 0x31444e53
    jne .Lsender_fail

    mov eax, INIT_SYS_SEND
    mov edi, 1
    mov esi, 42
    int 0x80
    test rax, rax
    jne .Lsender_fail
    xor edi, edi
    jmp .Lsender_exit

.Lsender_fail:
    mov edi, 21
.Lsender_exit:
    mov eax, INIT_SYS_EXIT
    int 0x80
    ud2
sender_end:

fault_service_start:
    init_busy_service
    ud2
fault_service_end:
