.equ IPC_HEAD, 102400
.equ IPC_COUNT, IPC_HEAD + 4
.equ IPC_SLOTS, IPC_COUNT + 4
.equ IPC_CAPACITY, 16
.equ IPC_INDEX_MASK, IPC_CAPACITY - 1
.equ IPC_SEND_PID, 1
.equ IPC_RECEIVE_PID, 2
.equ IPC_HANDLE, 1
.equ IPC_WOULD_BLOCK, -11
.equ IPC_DENIED, -13
.equ IPC_INVALID, -22

# One non-blocking endpoint with a single producer and consumer. The caller
# supplies a kernel-verified PID. The handle is meaningful only in its owner's
# authority set. Calls require one CPU and interrupts disabled.
ipc_reset:
    mov rdi, [r12 + CTX_WORKSPACE]
    add rdi, IPC_HEAD
    xor eax, eax
    mov ecx, IPC_CAPACITY + 2
    cld
    rep stosd
    ret

# RDI = PID, RSI = handle, RDX = unsigned 31-bit payload.
ipc_send:
    cmp rdi, IPC_SEND_PID
    jne .Lipc_denied
    cmp rsi, IPC_HANDLE
    jne .Lipc_denied
    cmp rdx, 0x7fffffff
    ja .Lipc_invalid
    mov r8, [r12 + CTX_WORKSPACE]
    mov ecx, [r8 + IPC_COUNT]
    cmp ecx, IPC_CAPACITY
    jae .Lipc_would_block
    mov eax, [r8 + IPC_HEAD]
    add eax, ecx
    and eax, IPC_INDEX_MASK
    mov [r8 + IPC_SLOTS + rax * 4], edx
    inc ecx
    mov [r8 + IPC_COUNT], ecx
    xor eax, eax
    ret

# RDI = PID, RSI = handle. A nonnegative RAX is the payload.
ipc_receive:
    cmp rdi, IPC_RECEIVE_PID
    jne .Lipc_denied
    cmp rsi, IPC_HANDLE
    jne .Lipc_denied
    mov r8, [r12 + CTX_WORKSPACE]
    mov ecx, [r8 + IPC_COUNT]
    test ecx, ecx
    jz .Lipc_would_block
    mov edx, [r8 + IPC_HEAD]
    mov eax, [r8 + IPC_SLOTS + rdx * 4]
    mov dword ptr [r8 + IPC_SLOTS + rdx * 4], 0
    inc edx
    and edx, IPC_INDEX_MASK
    mov [r8 + IPC_HEAD], edx
    dec ecx
    mov [r8 + IPC_COUNT], ecx
    ret

.Lipc_would_block:
    mov rax, IPC_WOULD_BLOCK
    ret
.Lipc_denied:
    mov rax, IPC_DENIED
    ret
.Lipc_invalid:
    mov rax, IPC_INVALID
    ret

.macro ipc_test_receive pid, handle, result
    mov edi, \pid
    mov rsi, \handle
    call ipc_receive
    cmp rax, \result
    jne .Lipc_test_failed
.endm

.macro ipc_test_send pid, handle, payload, result
    mov edi, \pid
    mov rsi, \handle
    mov rdx, \payload
    call ipc_send
    cmp rax, \result
    jne .Lipc_test_failed
.endm

# Run only at bootstrap. Leaves the endpoint empty on either result.
ipc_self_test:
    push rbx
    call ipc_reset
    ipc_test_receive IPC_RECEIVE_PID, IPC_HANDLE, IPC_WOULD_BLOCK
    ipc_test_receive IPC_SEND_PID, IPC_HANDLE, IPC_DENIED
    ipc_test_receive IPC_RECEIVE_PID, 0x100000001, IPC_DENIED
    ipc_test_receive 3, IPC_HANDLE, IPC_DENIED
    ipc_test_send IPC_RECEIVE_PID, IPC_HANDLE, 1, IPC_DENIED
    ipc_test_send IPC_SEND_PID, 2, 1, IPC_DENIED
    ipc_test_send 3, IPC_HANDLE, 1, IPC_DENIED
    ipc_test_send IPC_SEND_PID, IPC_HANDLE, 0x80000000, IPC_INVALID
    ipc_test_send IPC_SEND_PID, IPC_HANDLE, -1, IPC_INVALID
    ipc_test_receive IPC_RECEIVE_PID, IPC_HANDLE, IPC_WOULD_BLOCK

    xor ebx, ebx
.Lipc_test_fill:
    ipc_test_send IPC_SEND_PID, IPC_HANDLE, rbx, 0
    inc ebx
    cmp ebx, IPC_CAPACITY
    jb .Lipc_test_fill
    ipc_test_send IPC_SEND_PID, IPC_HANDLE, 1, IPC_WOULD_BLOCK

    xor ebx, ebx
.Lipc_test_drain_half:
    ipc_test_receive IPC_RECEIVE_PID, IPC_HANDLE, rbx
    inc ebx
    cmp ebx, IPC_CAPACITY / 2
    jb .Lipc_test_drain_half

    mov ebx, IPC_CAPACITY
.Lipc_test_fill_wrap:
    ipc_test_send IPC_SEND_PID, IPC_HANDLE, rbx, 0
    inc ebx
    cmp ebx, IPC_CAPACITY + IPC_CAPACITY / 2
    jb .Lipc_test_fill_wrap
    ipc_test_send IPC_SEND_PID, IPC_HANDLE, 1, IPC_WOULD_BLOCK

    mov ebx, IPC_CAPACITY / 2
.Lipc_test_drain_wrap:
    ipc_test_receive IPC_RECEIVE_PID, IPC_HANDLE, rbx
    inc ebx
    cmp ebx, IPC_CAPACITY + IPC_CAPACITY / 2
    jb .Lipc_test_drain_wrap
    ipc_test_receive IPC_RECEIVE_PID, IPC_HANDLE, IPC_WOULD_BLOCK

    ipc_test_send IPC_SEND_PID, IPC_HANDLE, 0x7fffffff, 0
    ipc_test_receive IPC_RECEIVE_PID, IPC_HANDLE, 0x7fffffff
    ipc_test_send IPC_SEND_PID, IPC_HANDLE, 1, 0
    call ipc_reset
    ipc_test_receive IPC_RECEIVE_PID, IPC_HANDLE, IPC_WOULD_BLOCK
    pop rbx
    clc
    ret

.Lipc_test_failed:
    call ipc_reset
    pop rbx
    stc
    ret

.purgem ipc_test_receive
.purgem ipc_test_send
