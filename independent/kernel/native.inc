.equ NATIVE_MAGIC, 0x31585649  # IVX1
.equ NATIVE_VERSION, 1
.equ NATIVE_HEADER, 16
.equ NATIVE_TEST_ID, 3         # No capability handles granted.

# RSI: kernel-owned image bytes. RCX: byte length. Returns user exit status
# in RAX, with carry set for image rejection, failed setup, or cleanup error.
# All image bytes fit in one new executable page. The data page stays NX.
# RSI/RCX describe an image. Returns its in-range entry offset in EDX.
native_validate:
    cmp rcx, NATIVE_HEADER
    jbe .Lnative_reject
    cmp rcx, PAGE_SIZE
    ja .Lnative_reject
    cmp dword ptr [rsi], NATIVE_MAGIC
    jne .Lnative_reject
    cmp dword ptr [rsi + 4], NATIVE_VERSION
    jne .Lnative_reject
    cmp dword ptr [rsi + 8], ecx
    jne .Lnative_reject
    mov edx, [rsi + 12]
    cmp edx, NATIVE_HEADER
    jb .Lnative_reject
    cmp rdx, rcx
    jae .Lnative_reject
    clc
    ret

native_exec:
    sub rsp, 8
    call native_validate
    lea rsp, [rsp + 8]
    jc .Lnative_reject

    push rbx
    push r13
    push r14
    mov ebx, edx
    mov r13, rcx
    call vm_zero_frame
    jc .Lnative_failed
    mov r14, rax
    mov rdi, rax
    mov rcx, r13
    rep movsb
    mov rdi, r14
    mov esi, NATIVE_TEST_ID
    mov edx, ebx
    call process_exec
    setc bl
    mov r13, rax
    mov rdi, r14
    call frame_free
    jc .Lnative_failed
    test bl, bl
    jnz .Lnative_failed
    mov rax, r13
    clc
    jmp .Lnative_done
.Lnative_failed:
    stc
.Lnative_done:
    pop r14
    pop r13
    pop rbx
    ret
.Lnative_reject:
    stc
    ret

native_self_test:
    sub rsp, 8
    lea rsi, [rip + native_bad_entry]
    lea rcx, [rip + native_bad_entry_end]
    sub rcx, rsi
    call native_exec
    jnc .Lnative_test_failed
    lea rsi, [rip + native_status]
    lea rcx, [rip + native_status_end]
    sub rcx, rsi
    call native_exec
    jc .Lnative_test_failed
    cmp rax, 42
    jne .Lnative_test_failed
    lea rsi, [rip + native_overflow]
    lea rcx, [rip + native_overflow_end]
    sub rcx, rsi
    call native_exec
    jc .Lnative_test_failed
    cmp rax, 255
    jne .Lnative_test_failed
    add rsp, 8
    clc
    ret
.Lnative_test_failed:
    add rsp, 8
    stc
    ret

native_bad_entry:
    .long NATIVE_MAGIC, NATIVE_VERSION, 17, 17
    .byte 0
native_bad_entry_end:

native_status:
    .incbin "status.ivx"
native_status_end:
native_overflow:
    .incbin "overflow.ivx"
native_overflow_end:
