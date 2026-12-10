# Initialize the optional disk and publish its validated directory.
root_prepare:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
.if INVARIANT_INSTALLED_DISK
    mov qword ptr [rbx + VOLUME_INSTALLED_LBA], 0
    mov qword ptr [rbx + VOLUME_INSTALLED_SECTORS], 0
.endif
    call volume_unpublish
    call virtio_block_init
    jc .Lroot_prepare_done
    mov rdi, rax
.if INVARIANT_INSTALLED_DISK
    call installed_find_volume
    jc .Lroot_prepare_done
    mov [rbx + VOLUME_INSTALLED_LBA], rax
    mov [rbx + VOLUME_INSTALLED_SECTORS], rdx
.endif
    call volume_mount
.Lroot_prepare_done:
    pop rbx
    ret

.if !INVARIANT_INSTALLED_DISK
root_finish:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    cmp byte ptr [rbx + VOLUME_IS_V6], 0
    je .Lroot_finish_done
    call v6_drop
.Lroot_finish_done:
    pop rbx
    ret
.endif

root_file_name: .asciz "hello.txt"
    .zero 22
