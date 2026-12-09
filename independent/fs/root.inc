.equ ROOT_FILE_LENGTH, 105024
.equ ROOT_FILE_BYTES, 105032

# Cache the verified root file for the bootstrap VFS.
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

root_file_name: .asciz "hello.txt"
    .zero 22
