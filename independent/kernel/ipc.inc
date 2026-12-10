.include "kernel/ipc-runtime.inc"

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
