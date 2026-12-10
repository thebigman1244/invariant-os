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
    mov [r8 + rax * 4 + IPC_SLOTS], edx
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
    mov eax, [r8 + rdx * 4 + IPC_SLOTS]
    mov dword ptr [r8 + rdx * 4 + IPC_SLOTS], 0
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
