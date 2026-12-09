# RDI: supervisor-owned image snapshot, RSI: bytes, R8D: kernel-selected
# source class. Return entry offset or a negative error. Preserve RDI, RSI,
# and RDX so callers can pass the exact admitted bytes to their mapper.
launch_admit:
    cmp r8d, LAUNCH_VOLUME_IVX
    je .Llaunch_volume
    cmp r8d, LAUNCH_BUILTIN
    je .Llaunch_embedded
    cmp r8d, LAUNCH_SELF_TEST_IVX
    jne .Llaunch_denied
.Llaunch_embedded:
    test rsi, rsi
    jz .Llaunch_bad_span
    cmp rsi, PAGE_SIZE
    ja .Llaunch_bad_span
    lea rax, [rip + image_start]
    cmp rdi, rax
    jb .Llaunch_bad_span
    lea rax, [rip + image_end]
    sub rax, rdi
    jbe .Llaunch_bad_span
    cmp rsi, rax
    ja .Llaunch_bad_span
    xor eax, eax
    cmp r8d, LAUNCH_BUILTIN
    je .Llaunch_done
    jmp .Llaunch_ivx
.Llaunch_volume:
.if INVARIANT_DENY_VOLUME_EXEC
    jmp .Llaunch_denied
.endif
.Llaunch_ivx:
    push rdx
    push rsi
    sub rsp, 8
    mov rcx, rsi
    mov rsi, rdi
    call native_validate
    lea rsp, [rsp + 8]
    mov eax, edx
    pop rsi
    pop rdx
    jnc .Llaunch_done
    mov rax, LAUNCH_MALFORMED
.Llaunch_done:
    ret
.Llaunch_bad_span:
    mov rax, PROCESS_BAD_ARGUMENT
    ret
.Llaunch_denied:
    mov rax, LAUNCH_DENIED
    ret
