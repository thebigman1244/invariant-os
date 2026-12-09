.equ ROOT_FILE_LENGTH, 105024
.equ ROOT_FILE_BYTES, 105032
.equ ROOT_FILE_HANDLE, 1

# The bootstrap policy grants only PID 1 a handle to the verified root file.
# Publish the length last so a failed mount or read cannot expose stale bytes.
root_prepare:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    mov qword ptr [rbx + ROOT_FILE_LENGTH], 0
    call virtio_block_init
    jc .Lroot_prepare_done
    mov rdi, rax
    call volume_mount
    jc .Lroot_prepare_done
    lea rdi, [rip + root_file_name]
    lea rsi, [rbx + ROOT_FILE_BYTES]
    call volume_read
    jc .Lroot_prepare_done
    mov [rbx + ROOT_FILE_LENGTH], rax
.Lroot_prepare_done:
    pop rbx
    ret

# RDI handle, RSI offset. A nonnegative result is one unsigned file byte.
root_read_byte:
    cmp qword ptr [r13 + TASK_PID], SERVICE_INIT_PID
    jne .Lroot_read_denied
    cmp rdi, ROOT_FILE_HANDLE
    jne .Lroot_read_denied
    mov rax, [rbx + ROOT_FILE_LENGTH]
    test rax, rax
    jz .Lroot_read_missing
    cmp rsi, rax
    jae .Lroot_read_bounds
    movzx eax, byte ptr [rbx + ROOT_FILE_BYTES + rsi]
    ret
.Lroot_read_denied:
    mov rax, -13
    ret
.Lroot_read_missing:
    mov rax, -2
    ret
.Lroot_read_bounds:
    mov rax, -22
    ret

root_file_name: .asciz "hello.txt"
    .zero 22
