# Initialize the optional disk and publish its validated directory.
root_prepare:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    call volume_unpublish
    call virtio_block_init
    jc .Lroot_prepare_done
    mov rdi, rax
    call volume_mount
.Lroot_prepare_done:
    pop rbx
    ret

root_file_name: .asciz "hello.txt"
    .zero 22
