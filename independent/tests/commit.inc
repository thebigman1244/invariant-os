generation_commit_test:
    sub rsp, 8
    lea rdi, [rip + generation_service_name]
    call volume_find
    jc .Lgeneration_test_return
    mov rdi, rax
    lea rsi, [rip + native_status]
    lea rdx, [rip + native_status_end]
    sub rdx, rsi
    call volume_commit_file
    jc .Lgeneration_test_return
    lea rsi, [rip + generation_committed_message]
    call serial_string
    clc
.Lgeneration_test_return:
    lea rsp, [rsp + 8]
    ret

generation_service_name: .asciz "service.ivx"
    .zero 20
generation_committed_message: .asciz "INV kernel: flushed replacement volume generation\r\n"
