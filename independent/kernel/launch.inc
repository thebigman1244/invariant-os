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

# Entries encode a kernel-relative start, exact size, role, and IVX mode.
# Profiles that omit a program leave its catalog slot empty.
.macro launch_image identity, first, last, role, ivx=0
    .if (. - launch_catalog) != (\identity * 16)
        .error "executable ID does not match its catalog slot"
    .endif
    .long \first - image_start, \last - \first, \role, \ivx
.endm

.p2align 4, 0
launch_catalog:
    .zero 16
    launch_image IMAGE_PROCESS_PROBE, process_guest_start, process_guest_end, TASK_ROLE_NONE
    launch_image IMAGE_NATIVE_BAD_ENTRY, native_bad_entry, native_bad_entry_end, TASK_ROLE_NONE, 1
    launch_image IMAGE_NATIVE_STATUS, native_status, native_status_end, TASK_ROLE_NONE, 1
    launch_image IMAGE_NATIVE_OVERFLOW, native_overflow, native_overflow_end, TASK_ROLE_NONE, 1
    launch_image IMAGE_SCHEDULE_INIT, init_start, init_end, TASK_ROLE_INIT
    launch_image IMAGE_RECEIVER, receiver_start, receiver_end, TASK_ROLE_RECEIVER
    launch_image IMAGE_SENDER, sender_start, sender_end, TASK_ROLE_SENDER
    launch_image IMAGE_FAULT_SERVICE, fault_service_start, fault_service_end, TASK_ROLE_NONE
.if INVARIANT_CONSOLE
    launch_image IMAGE_CONSOLE, console_start, console_end, TASK_ROLE_INIT
    launch_image IMAGE_EDITOR, editor_start, editor_end, TASK_ROLE_NONE
.else
    .zero 32
.endif
.if INVARIANT_TEST == 25
    launch_image IMAGE_SURFACE_INIT, surface_fixture_init, surface_fixture_init_end, TASK_ROLE_INIT
    launch_image IMAGE_SURFACE_PEER, surface_fixture_peer, surface_fixture_peer_end, TASK_ROLE_NONE
.else
    .zero 32
.endif
.if INVARIANT_TEST == 31
    launch_image IMAGE_SURFACE_INPUT_INIT, .Lsurface_input_fixture_init, .Lsurface_input_fixture_init_end, TASK_ROLE_INIT
    launch_image IMAGE_SURFACE_INPUT_PEER, surface_input_fixture_peer, surface_input_fixture_peer_end, TASK_ROLE_NONE
.else
    .zero 32
.endif
.if INVARIANT_TEST == 30
    launch_image IMAGE_NET_INIT, net_task_init, net_task_init_end, TASK_ROLE_INIT
    launch_image IMAGE_NET_PEER, net_task_payload, net_task_payload_end, TASK_ROLE_NONE
.else
    .zero 32
.endif
.if INVARIANT_DESKTOP
    launch_image IMAGE_DESKTOP, desktop_start, desktop_end, TASK_ROLE_INIT
.else
    .zero 16
.endif
.if (. - launch_catalog) != ((IMAGE_DESKTOP + 1) * 16)
    .error "invalid executable catalog size"
.endif
.purgem launch_image
