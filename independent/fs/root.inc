# Initialize the optional disk and publish its validated directory.
root_prepare:
    sub rsp, 8
    mov rax, [r12 + CTX_WORKSPACE]
    mov qword ptr [rax + VOLUME_STATE], 0
    call virtio_block_init
    jc .Lroot_prepare_done
    mov rdi, rax
    call volume_mount
.Lroot_prepare_done:
    add rsp, 8
    ret

root_file_name: .asciz "hello.txt"
    .zero 22
