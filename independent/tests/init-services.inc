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
