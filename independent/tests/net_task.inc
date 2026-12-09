.equ NET_TEST_OK, 73
.equ NET_TEST_REJECTED, 74
.equ NET_TEST_CAPACITY, 19

net_task_fixture_run:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    mov byte ptr [rbx + NET_FIXTURE_ACTIVE], 1
    lea rdi, [rip + net_task_init]
    lea rsi, [rip + net_task_init_end]
    sub rsi, rdi
    mov r8d, IMAGE_NET_INIT
    call tasks_run
    mov byte ptr [rbx + NET_FIXTURE_ACTIVE], 0
    jc .Lnet_fixture_return
    lea rsi, [rip + net_task_success]
    cmp qword ptr [rbx + TASKS_VOLUME_STATUS], NET_TEST_OK
    je .Lnet_fixture_report
    lea rsi, [rip + net_task_rejected]
    cmp qword ptr [rbx + TASKS_VOLUME_STATUS], NET_TEST_REJECTED
    je .Lnet_fixture_report
    stc
    jmp .Lnet_fixture_return
.Lnet_fixture_report:
    call serial_string
    clc
.Lnet_fixture_return:
    pop rbx
    ret

.macro net_test_expect number, expected, failure
    mov eax, \number
    int 0x80
    cmp rax, \expected
    jne \failure
.endm

net_task_init:
    mov edi, NET_TASK_SPAWN
    net_test_expect SERVICE_SPAWN, SERVICE_VOLUME_PID, .Lnet_init_bad
    # Init lacks this grant even when it supplies the exact issued value.
    mov edi, NET_GRANT_BASE + 1
    xor esi, esi
    xor edx, edx
    xor r10d, r10d
    xor r8d, r8d
    net_test_expect NET_EXCHANGE_SYSCALL, -13, .Lnet_init_bad
    mov edi, SERVICE_VOLUME_PID
    mov eax, SERVICE_WAIT
    int 0x80
    cmp rax, NET_TEST_OK
    je .Lnet_init_done
    cmp rax, NET_TEST_REJECTED
    jne .Lnet_init_bad
.Lnet_init_done:
    xor edi, edi
    jmp .Lnet_init_exit
.Lnet_init_bad:
    mov edi, 1
.Lnet_init_exit:
    mov eax, PROCESS_CALL_EXIT
    int 0x80
    ud2
net_task_init_end:

.equ NET_REQUEST_BYTES, UDP_DATA_LIMIT
.equ NET_WITNESS_BYTES, 11

net_task_payload:
    mov r12, rdi
    sub rsp, 32
    mov rdi, rsp
    mov al, 0xa5
    mov ecx, 32
    rep stosb

    lea rdi, [r12 + 1]
    net_test_expect NET_EXCHANGE_SYSCALL, -13, .Lnet_payload_bad
    mov rdi, r12
    lea rsi, [rip + .Lnet_payload_request]
    mov edx, NET_REQUEST_BYTES
    mov r10d, VM_USER_STACK_TOP - 4      # Span crosses the mapped stack end.
    mov r8d, NET_TEST_CAPACITY
    net_test_expect NET_EXCHANGE_SYSCALL, -22, .Lnet_payload_bad
    mov esi, VM_USER_STACK_TOP - 4      # The source must fit a single page too.
    mov r10, rsp
    net_test_expect NET_EXCHANGE_SYSCALL, -22, .Lnet_payload_bad
    lea rsi, [rip + .Lnet_payload_request]
    mov edx, UDP_DATA_LIMIT + 1
    net_test_expect NET_EXCHANGE_SYSCALL, -22, .Lnet_payload_bad

    mov edx, NET_REQUEST_BYTES
    mov eax, NET_EXCHANGE_SYSCALL
    int 0x80
    mov r15d, NET_TEST_REJECTED
    xor r14d, r14d
    cmp rax, -5
    je .Lnet_verify_tail
    cmp rax, NET_WITNESS_BYTES
    jne .Lnet_payload_bad
    mov r14d, eax
    mov r15d, NET_TEST_OK
    mov rsi, rsp
    lea rdi, [rip + .Lnet_payload_response]
    mov ecx, eax
    repe cmpsb
    jne .Lnet_payload_bad
.Lnet_verify_tail:
    lea rdi, [rsp + r14]
    mov ecx, 32
    sub ecx, r14d
    mov al, 0xa5
    repe scasb
    jne .Lnet_payload_bad
    mov rdi, r12
    net_test_expect NET_EXCHANGE_SYSCALL, -13, .Lnet_payload_bad
    mov edi, r15d
    jmp .Lnet_payload_exit
.Lnet_payload_bad:
    mov edi, 1
.Lnet_payload_exit:
    mov eax, PROCESS_CALL_EXIT
    int 0x80
    ud2
.Lnet_payload_request:
    .ascii "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!?"
.Lnet_payload_response:
    .ascii "UDP to task"
net_task_payload_end:
.if .Lnet_payload_response - .Lnet_payload_request != NET_REQUEST_BYTES
.error "network task test request length does not match"
.endif
.if net_task_payload_end - .Lnet_payload_response != NET_WITNESS_BYTES
.error "network task test response length does not match"
.endif
.purgem net_test_expect

net_task_success: .asciz "INV net: task capability delivered checked UDP payload\r\n"
net_task_rejected: .asciz "INV net: task capability rejected UDP reply without changing output\r\n"
