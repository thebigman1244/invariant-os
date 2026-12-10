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
.p2align 4, 0
launch_catalog:
.Llaunch_slot_IMAGE_VOLUME_IVX:
    .zero 16
.Llaunch_slot_IMAGE_PROCESS_PROBE:
    .long process_guest_start - image_start, process_guest_end - process_guest_start, TASK_ROLE_NONE, 0
.Llaunch_slot_IMAGE_NATIVE_BAD_ENTRY:
    .long native_bad_entry - image_start, native_bad_entry_end - native_bad_entry, TASK_ROLE_NONE, 1
.Llaunch_slot_IMAGE_NATIVE_STATUS:
    .long native_status - image_start, native_status_end - native_status, TASK_ROLE_NONE, 1
.Llaunch_slot_IMAGE_NATIVE_OVERFLOW:
    .long native_overflow - image_start, native_overflow_end - native_overflow, TASK_ROLE_NONE, 1
.Llaunch_slot_IMAGE_SCHEDULE_INIT:
    .long init_start - image_start, init_end - init_start, TASK_ROLE_INIT, 0
.Llaunch_slot_IMAGE_RECEIVER:
    .long receiver_start - image_start, receiver_end - receiver_start, TASK_ROLE_RECEIVER, 0
.Llaunch_slot_IMAGE_SENDER:
    .long sender_start - image_start, sender_end - sender_start, TASK_ROLE_SENDER, 0
.Llaunch_slot_IMAGE_FAULT_SERVICE:
    .long fault_service_start - image_start, fault_service_end - fault_service_start, TASK_ROLE_NONE, 0
.Llaunch_slot_IMAGE_CONSOLE:
.if INVARIANT_CONSOLE
    .long console_start - image_start, console_end - console_start, TASK_ROLE_INIT, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_EDITOR:
.if INVARIANT_CONSOLE
    .long editor_start - image_start, editor_end - editor_start, TASK_ROLE_NONE, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_SURFACE_INIT:
.if INVARIANT_TEST == 25
    .long surface_fixture_init - image_start, surface_fixture_init_end - surface_fixture_init, TASK_ROLE_INIT, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_SURFACE_PEER:
.if INVARIANT_TEST == 25
    .long surface_fixture_peer - image_start, surface_fixture_peer_end - surface_fixture_peer, TASK_ROLE_NONE, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_SURFACE_INPUT_INIT:
.if INVARIANT_TEST == 31
    .long .Lsurface_input_fixture_init - image_start, .Lsurface_input_fixture_init_end - .Lsurface_input_fixture_init, TASK_ROLE_INIT, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_SURFACE_INPUT_PEER:
.if INVARIANT_TEST == 31
    .long surface_input_fixture_peer - image_start, surface_input_fixture_peer_end - surface_input_fixture_peer, TASK_ROLE_NONE, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_NET_INIT:
.if INVARIANT_TEST == 30
    .long net_task_init - image_start, net_task_init_end - net_task_init, TASK_ROLE_INIT, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_NET_PEER:
.if INVARIANT_TEST == 30
    .long net_task_payload - image_start, net_task_payload_end - net_task_payload, TASK_ROLE_NONE, 0
.else
    .zero 16
.endif
.Llaunch_slot_IMAGE_DESKTOP:
.if INVARIANT_DESKTOP
    .long desktop_start - image_start, desktop_end - desktop_start, TASK_ROLE_INIT, 0
.else
    .zero 16
.endif
.Llaunch_catalog_end:
