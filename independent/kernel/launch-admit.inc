# RDI/RSI name the exact supervisor-owned image; R8D selects its catalog ID
# or the untrusted volume source. Return entry offset and role in RAX/R9D
# and the volume data page count in R10D, or negative errno in RAX.
# Preserve RDI, RSI, RDX and R8.
launch_admit:
    xor r9d, r9d
    cmp r8d, IMAGE_VOLUME_IVX
    je .Llaunch_volume
    cmp r8d, IMAGE_DESKTOP
    ja .Llaunch_denied
    mov r10d, r8d
    shl r10d, 4
    lea r11, [rip + launch_catalog]
    add r11, r10
    mov r10d, [r11 + 4]
    test r10d, r10d
    jz .Llaunch_denied
    cmp rsi, r10
    jne .Llaunch_bad_span
    cmp rsi, 2 * PAGE_SIZE
    ja .Llaunch_bad_span
    lea rax, [rip + image_start]
    mov r10d, [r11]
    add rax, r10
    cmp rdi, rax
    jne .Llaunch_bad_span
    mov r9d, [r11 + 8]
    xor eax, eax
    cmp dword ptr [r11 + 12], 0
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
