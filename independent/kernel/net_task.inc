# Profile 30 exposes one exchange to a kernel-selected ring-3 task. The
# destination is fixed by policy, and the grant is consumed before any I/O.
.equ NET_EXCHANGE_SYSCALL, 36
.equ NET_TASK_SPAWN, 4
.equ NET_FIXTURE_ACTIVE, 106448
.equ NET_GRANT_SEQUENCE, TASKS_CONSOLE_FOREGROUND + 8
.if NET_GRANT_SEQUENCE + 8 > TASKS_BASE + TASKS_WORKSPACE_BYTES
.error "network grant state exceeds task workspace"
.endif
.equ NET_GRANT_BASE, 0x4e000000
.equ NET_TX, 0
.equ NET_RX, UDP_DATA_LIMIT
.equ NET_USER_RX, NET_RX + UDP_DATA_LIMIT
.equ NET_USER_CAPACITY, NET_USER_RX + 8
.equ NET_LOCALS, NET_USER_CAPACITY + 16

# Only service dispatch reaches this entry after checking the caller is init.
net_task_spawn:
    cmp byte ptr [rbx + NET_FIXTURE_ACTIVE], 1
    jne .Lnet_denied
    lea rdi, [rip + net_task_payload]
    lea rsi, [rip + net_task_payload_end]
    sub rsi, rdi
    mov edx, SERVICE_VOLUME_PID
    sub rsp, 8
    mov r8d, IMAGE_NET_PEER
    call tasks_prepare
    test rax, rax
    js .Lnet_spawn_return
    inc qword ptr [rbx + NET_GRANT_SEQUENCE]
    mov rcx, [rbx + NET_GRANT_SEQUENCE]
    add rcx, NET_GRANT_BASE
    mov [rdx + TASK_NET_GRANT], rcx
    mov rsi, [rdx + TASK_CONTEXT]
    mov [rsi + TASK_SAVE_RDI], rcx
    call tasks_publish
.Lnet_spawn_return:
    lea rsp, [rsp + 8]
    ret

# RDI grant, RSI user source, RDX length, R10 user reply, R8 capacity.
# Return reply length, -13 for a missing or foreign grant, -22 for an invalid
# span, or -5 for an exchange failure. No failed call changes reply bytes.
net_task_exchange:
    test rdi, rdi
    jz .Lnet_denied
    cmp rdi, [r13 + TASK_NET_GRANT]
    jne .Lnet_denied
    lea rax, [rdx - 1]
    cmp rax, UDP_DATA_LIMIT - 1
    ja .Lnet_bad_argument
    lea rax, [r8 - 1]
    cmp rax, UDP_DATA_LIMIT - 1
    ja .Lnet_bad_argument
    mov rax, r10
    sub rax, VM_USER_STACK_TOP - PAGE_SIZE
    cmp rax, PAGE_SIZE
    jae .Lnet_bad_argument
    add rax, r8
    cmp rax, PAGE_SIZE
    ja .Lnet_bad_argument
    push rbp
    sub rsp, NET_LOCALS
    mov rbp, rdx
    mov [rsp + NET_USER_RX], r10
    mov [rsp + NET_USER_CAPACITY], r8d
    lea rdi, [rsp + NET_TX]
    call copy_from_user
    jc .Lnet_bad_span
    mov qword ptr [r13 + TASK_NET_GRANT], 0
    lea rdi, [rsp + NET_TX]
    mov esi, ebp
    lea rdx, [rsp + NET_RX]
    mov ecx, [rsp + NET_USER_CAPACITY]
    call udp_roundtrip
    jc .Lnet_failed
    mov ebp, eax
    lea rsi, [rsp + NET_RX]
    mov rdi, [rsp + NET_USER_RX]
    mov edx, ebp
    call copy_to_user
    jc .Lnet_bad_span
    mov eax, ebp
    jmp .Lnet_return
.Lnet_failed:
    mov rax, -5
    jmp .Lnet_return
.Lnet_bad_span:
    mov rax, PROCESS_BAD_ARGUMENT
.Lnet_return:
    lea rsp, [rsp + NET_LOCALS]
    pop rbp
    ret
.Lnet_bad_argument:
    mov rax, PROCESS_BAD_ARGUMENT
    ret
.Lnet_denied:
    mov rax, -13
    ret
