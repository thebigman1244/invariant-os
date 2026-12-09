# R12 is the handoff. QEMU test variants attach a scratch volume as disk 2.
volume_validation:
    sub rsp, 8
    call virtio_block_init
    jc .Lvolume_validation_fail
    mov rdi, rax
    call volume_mount
.if INVARIANT_TEST == 13
    jnc .Lvolume_validation_fail
    lea rsi, [rip + volume_bad_directory_message]
    jmp .Lvolume_validation_pass
.else
    jc .Lvolume_validation_fail
.endif

    lea rdi, [rip + volume_test_missing]
    mov rsi, [r12 + CTX_WORKSPACE]
    add rsi, 104512
    call volume_read
    jnc .Lvolume_validation_fail
    lea rdi, [rip + volume_test_name]
    mov rsi, [r12 + CTX_WORKSPACE]
    add rsi, 104512
    call volume_read
.if INVARIANT_TEST == 14
    jnc .Lvolume_validation_fail
    lea rsi, [rip + volume_bad_data_message]
    jmp .Lvolume_validation_pass
.else
    jc .Lvolume_validation_fail
.endif
    lea rsi, [rip + volume_test_payload]
    lea rcx, [rip + volume_test_payload_end]
    sub rcx, rsi
    cmp rax, rcx
    jne .Lvolume_validation_fail
    mov rdi, [r12 + CTX_WORKSPACE]
    add rdi, 104512
    repe cmpsb
    jne .Lvolume_validation_fail
    lea rsi, [rip + volume_read_message]

.Lvolume_validation_pass:
    call serial_string
    add rsp, 8
    clc
    ret
.Lvolume_validation_fail:
    add rsp, 8
    stc
    ret

volume_test_missing: .asciz "missing"
    .zero 24
volume_test_name: .asciz "hello.txt"
    .zero 22
volume_test_payload: .ascii "Invariant read from a persistent volume.\n"
volume_test_payload_end:
volume_read_message: .asciz "INV kernel: mounted and read an Invariant volume\r\n"
volume_bad_directory_message: .asciz "INV kernel: rejected bad volume directory CRC\r\n"
volume_bad_data_message: .asciz "INV kernel: rejected bad volume file CRC\r\n"
