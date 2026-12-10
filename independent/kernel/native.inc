.equ NATIVE_MAGIC, 0x31585649  # IVX1
.equ NATIVE_VERSION, 1
.equ NATIVE_HEADER, 16
.equ NATIVE_EXT_MAGIC, 0x32585649  # IVX2
.equ NATIVE_EXT_VERSION, 2
.equ NATIVE_EXT_HEADER, 20
.equ NATIVE_TEST_ID, 3         # No capability handles granted.

# RSI/RCX describe an image. R8D identifies a volume or catalog slot.
# Return the entry offset in EDX and requested volume data pages in R10D,
# or set carry for an invalid image.
native_validate:
    cmp rcx, NATIVE_HEADER
    jbe .Lnative_reject
    cmp dword ptr [rsi], NATIVE_MAGIC
    jne .Lnative_extended
    cmp rcx, PAGE_SIZE
    ja .Lnative_reject
    cmp dword ptr [rsi + 4], NATIVE_VERSION
    jne .Lnative_reject
    mov r10d, 1
    mov r11d, NATIVE_HEADER
    jmp .Lnative_span
.Lnative_extended:
    cmp r8d, IMAGE_VOLUME_IVX
    jne .Lnative_reject
    cmp rcx, NATIVE_EXT_HEADER
    jbe .Lnative_reject
    cmp rcx, VM_USER_CODE_MAX_PAGES * PAGE_SIZE
    ja .Lnative_reject
    cmp dword ptr [rsi], NATIVE_EXT_MAGIC
    jne .Lnative_reject
    cmp dword ptr [rsi + 4], NATIVE_EXT_VERSION
    jne .Lnative_reject
    mov r10d, [rsi + NATIVE_HEADER]
    lea r11d, [r10d - 1]
    cmp r11d, VM_VOLUME_DATA_MAX_PAGES - 1
    ja .Lnative_reject
    mov r11d, NATIVE_EXT_HEADER
.Lnative_span:
    cmp dword ptr [rsi + 8], ecx
    jne .Lnative_reject
    mov edx, [rsi + 12]
    cmp edx, r11d
    jb .Lnative_reject
    cmp rdx, rcx
    jae .Lnative_reject
    clc
    ret

# Enter the early self-test process with a kernel-embedded IVX image in
# RSI/RCX and catalog ID in R8D. Return its exit status or set carry.
native_exec:
    mov rdi, rsi
    mov rsi, rcx
    sub rsp, 8
    call launch_admit
    lea rsp, [rsp + 8]
    test rax, rax
    js .Lnative_reject
    mov edx, eax
    mov rcx, rsi
    mov rsi, rdi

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
    mov r8d, IMAGE_NATIVE_BAD_ENTRY
    call native_exec
    jnc .Lnative_test_failed
    lea rsi, [rip + native_status]
    lea rcx, [rip + native_status_end]
    sub rcx, rsi
    mov r8d, IMAGE_NATIVE_STATUS
    call native_exec
    jc .Lnative_test_failed
    cmp rax, 42
    jne .Lnative_test_failed
    lea rsi, [rip + native_overflow]
    lea rcx, [rip + native_overflow_end]
    sub rcx, rsi
    mov r8d, IMAGE_NATIVE_OVERFLOW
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
