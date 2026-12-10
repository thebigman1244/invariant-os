.equ SURFACE_INPUT_FOCUS, SURFACE_TABLE + SURFACE_SLOTS * SURFACE_RECORD_BYTES
.equ SURFACE_INPUT_HEAD, SURFACE_INPUT_FOCUS + 8
.equ SURFACE_INPUT_COUNT, SURFACE_INPUT_HEAD + 4
.equ SURFACE_INPUT_BUTTONS, SURFACE_INPUT_COUNT + 4
.equ SURFACE_INPUT_RING, SURFACE_INPUT_BUTTONS + 8
.equ SURFACE_INPUT_LIMIT, 4
.equ SURFACE_INPUT_CAPTURE, SURFACE_INPUT_RING + SURFACE_INPUT_LIMIT * 8
.equ SURFACE_INPUT_MASK, SURFACE_INPUT_LIMIT - 1
.equ SURFACE_INPUT_MOTION, 35
.equ SURFACE_INPUT_PRESS, 36
.equ SURFACE_INPUT_RELEASE, 37
.equ SURFACE_INPUT_VALID, 38
.equ SURFACE_INPUT_KEYBOARD, 39
.if SURFACE_INPUT_CAPTURE + 8 > TASKS_BASE + TASKS_WORKSPACE_BYTES
.error "surface input ring exceeds task workspace"
.endif
.if INVARIANT_DESKTOP && SURFACE_INPUT_CAPTURE + 8 > TASKS_DESKTOP_NEXT_PID
.error "desktop input state overlaps the PID sequence"
.endif

# Poll only an owned handle. An unfocused owner has no queued events.
surface_poll_input:
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    jne .Lsurface_input_unavailable
    cmp byte ptr [rbx + MOUSE_READY], 1
    jne .Lsurface_input_unavailable
    sub rsp, 8
    call surface_find_owned
    add rsp, 8
    test rax, rax
    jz .Lsurface_input_denied
    cmp [rbx + SURFACE_INPUT_FOCUS], rax
    jne .Lsurface_input_empty
    cmp dword ptr [rbx + SURFACE_INPUT_COUNT], 0
    je .Lsurface_input_empty
    mov ecx, [rbx + SURFACE_INPUT_HEAD]
    mov rax, [rbx + SURFACE_INPUT_RING + rcx * 8]
    inc ecx
    and ecx, SURFACE_INPUT_MASK
    mov [rbx + SURFACE_INPUT_HEAD], ecx
    dec dword ptr [rbx + SURFACE_INPUT_COUNT]
    ret
.Lsurface_input_empty:
    xor eax, eax
    ret
.Lsurface_input_denied:
    mov rax, -13
    ret
.Lsurface_input_unavailable:
    mov rax, -19
    ret

# RDI is a live record pointer or zero. A focus change discards unread events.
surface_change_focus:
    cmp [rbx + SURFACE_INPUT_FOCUS], rdi
    je .Lsurface_focus_done
.if INVARIANT_DESKTOP
    # Pointer routing still needs the hit record, coordinates and event.
    push rax
    push rdi
    push rsi
    push rdx
    push r8
    mov rsi, rdi
    mov rdi, [rbx + SURFACE_INPUT_FOCUS]
    call surface_render_focus_change
    pop r8
    pop rdx
    pop rsi
    pop rdi
    pop rax
.endif
    mov [rbx + SURFACE_INPUT_FOCUS], rdi
    mov qword ptr [rbx + SURFACE_INPUT_HEAD], 0
.if INVARIANT_DESKTOP
    # The old owner's press event may have been discarded with its queue.
    mov qword ptr [rbx + SURFACE_INPUT_CAPTURE], 0
.endif
.Lsurface_focus_done:
    ret

# Poll each device once per tick. Keyboard characters go to the focused
# desktop surface. The pointer fixtures continue to exercise mouse events.
surface_input_tick:
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    jne .Lsurface_tick_done
    cmp byte ptr [rbx + MOUSE_READY], 1
    jne .Lsurface_tick_done
    sub rsp, 24
    call keyboard_poll
.if INVARIANT_DESKTOP
    test eax, eax
    jz .Lsurface_tick_mouse
    cmp eax, KBD_WINDOW_FORWARD
    je .Lsurface_tick_switch
    cmp eax, KBD_WINDOW_REVERSE
    je .Lsurface_tick_switch
    cmp qword ptr [rbx + SURFACE_INPUT_FOCUS], 0
    je .Lsurface_tick_mouse
    mov r8, rax
    bts r8, SURFACE_INPUT_VALID
    bts r8, SURFACE_INPUT_KEYBOARD
    call surface_queue_event
    jmp .Lsurface_tick_mouse
.Lsurface_tick_switch:
    sub eax, KBD_WINDOW_FORWARD
    mov edi, eax
    call surface_cycle_focus
.Lsurface_tick_mouse:
.endif
    call mouse_poll
    test rax, rax
    jz .Lsurface_tick_return
    mov [rsp], rax
    mov rax, [rbx + POINTER_STATE + POINTER_X]
    mov [rsp + 8], rax
    mov rdi, [rsp]
    call framebuffer_pointer_apply

    mov r8, [rsp]
    shr r8, 32
    and r8d, 7
    movzx r9d, byte ptr [rbx + SURFACE_INPUT_BUTTONS]
    mov [rbx + SURFACE_INPUT_BUTTONS], r8b
    xor r9d, r8d
    mov rax, [rbx + POINTER_STATE + POINTER_X]
    cmp [rsp + 8], rax
    setne cl
    test r9d, r9d
    jnz .Lsurface_tick_event
    test cl, cl
    jz .Lsurface_tick_return
.Lsurface_tick_event:
    shl r8, 32
    bts r8, SURFACE_INPUT_VALID
    test cl, cl
    jz .Lsurface_tick_button
    bts r8, SURFACE_INPUT_MOTION
.Lsurface_tick_button:
    test r9b, 1
    jz .Lsurface_tick_route
    bt r8, 32
    jnc .Lsurface_tick_release
    bts r8, SURFACE_INPUT_PRESS
    jmp .Lsurface_tick_route
.Lsurface_tick_release:
    bts r8, SURFACE_INPUT_RELEASE
.Lsurface_tick_route:
    mov [rsp + 16], r8
    mov esi, eax
    shr rax, 32
    mov edx, eax
    call surface_hit_test
    mov r8, [rsp + 16]
    bt r8, SURFACE_INPUT_RELEASE
    jc .Lsurface_tick_release_owner
    bt r8, SURFACE_INPUT_PRESS
    jnc .Lsurface_tick_deliver
.if INVARIANT_DESKTOP
    # Clicking the background keeps keyboard focus without capturing the press.
    mov qword ptr [rbx + SURFACE_INPUT_CAPTURE], 0
    test rax, rax
    jz .Lsurface_tick_return
.endif
    mov rdi, rax
    call surface_change_focus
.if INVARIANT_DESKTOP
    mov [rbx + SURFACE_INPUT_CAPTURE], rax
.endif
    jmp .Lsurface_tick_deliver
.Lsurface_tick_release_owner:
    # Pair the release even outside the tile without forwarding outside motion.
.if INVARIANT_DESKTOP
    mov rdi, [rbx + SURFACE_INPUT_CAPTURE]
    mov qword ptr [rbx + SURFACE_INPUT_CAPTURE], 0
.else
    mov rdi, [rbx + SURFACE_INPUT_FOCUS]
.endif
    test rdi, rdi
    jz .Lsurface_tick_return
    cmp rax, rdi
    je .Lsurface_tick_deliver
    mov rax, rdi
    mov esi, [rbx + POINTER_STATE + POINTER_X]
    mov edx, [rbx + POINTER_STATE + POINTER_Y]
    call surface_clamp_local
    btr r8, SURFACE_INPUT_MOTION
.Lsurface_tick_deliver:
    test rax, rax
    jz .Lsurface_tick_return
    cmp [rbx + SURFACE_INPUT_FOCUS], rax
    jne .Lsurface_tick_return
    shl edx, 16
    or edx, esi
    or r8, rdx
    call surface_queue_event
.Lsurface_tick_return:
    add rsp, 24
.Lsurface_tick_done:
    ret

# Keep the newest four events, evicting the oldest on overflow.
surface_queue_event:
    mov ecx, [rbx + SURFACE_INPUT_HEAD]
    mov eax, [rbx + SURFACE_INPUT_COUNT]
    cmp eax, SURFACE_INPUT_LIMIT
    jb .Lsurface_tick_append
    lea eax, [rcx + 1]
    and eax, SURFACE_INPUT_MASK
    mov [rbx + SURFACE_INPUT_HEAD], eax
    jmp .Lsurface_tick_store
.Lsurface_tick_append:
    inc dword ptr [rbx + SURFACE_INPUT_COUNT]
    add ecx, eax
    and ecx, SURFACE_INPUT_MASK
.Lsurface_tick_store:
    mov [rbx + SURFACE_INPUT_RING + rcx * 8], r8
    ret

# The clamped hotspot is ESI/EDX. Return the visible record and local
# coordinates. Unsigned differences implement half-open tile bounds.
surface_hit_test:
    lea rax, [rbx + SURFACE_TABLE]
    mov ecx, SURFACE_SLOTS
.Lsurface_hit_next:
    cmp dword ptr [rax + SURFACE_VISIBLE], 1
    jne .Lsurface_hit_advance
    mov r10d, esi
    sub r10d, [rax + SURFACE_X]
    shr r10d, SURFACE_SCALE_SHIFT
    cmp r10d, [rax + SURFACE_WIDTH]
    jae .Lsurface_hit_advance
    mov r11d, edx
    sub r11d, [rax + SURFACE_Y]
    shr r11d, SURFACE_SCALE_SHIFT
    cmp r11d, [rax + SURFACE_HEIGHT]
    jae .Lsurface_hit_advance
    mov esi, r10d
    mov edx, r11d
    ret
.Lsurface_hit_advance:
    add rax, SURFACE_RECORD_BYTES
    loop .Lsurface_hit_next
    xor eax, eax
    ret

# RAX is a live focused record. The hotspot is already clipped to the screen.
# Clamp its local coordinates to the nearest surface pixel for an outside Up.
surface_clamp_local:
    xor r10d, r10d
    sub esi, [rax + SURFACE_X]
    cmovb esi, r10d
    shr esi, SURFACE_SCALE_SHIFT
    mov ecx, [rax + SURFACE_WIDTH]
    dec ecx
    cmp esi, ecx
    cmova esi, ecx
    sub edx, [rax + SURFACE_Y]
    cmovb edx, r10d
    shr edx, SURFACE_SCALE_SHIFT
    mov ecx, [rax + SURFACE_HEIGHT]
    dec ecx
    cmp edx, ecx
    cmova edx, ecx
    ret


.if INVARIANT_DESKTOP
# EDI is zero for the next window and one for the previous window.
# Keep pointer press/release paired by ignoring shortcuts during capture.
surface_cycle_focus:
    cmp qword ptr [rbx + SURFACE_INPUT_CAPTURE], 0
    jne .Lsurface_cycle_done
    lea r8, [rbx + SURFACE_TABLE]
    lea r9, [r8 + TASK_DESKTOP_APP_LIMIT * SURFACE_RECORD_BYTES]
    mov rax, [rbx + SURFACE_INPUT_FOCUS]
    test rax, rax
    jnz .Lsurface_cycle_have_start
    mov rax, r9
    test edi, edi
    cmovnz rax, r8
.Lsurface_cycle_have_start:
    mov ecx, TASK_DESKTOP_APP_LIMIT + 1
.Lsurface_cycle_next:
    test edi, edi
    jnz .Lsurface_cycle_previous
    add rax, SURFACE_RECORD_BYTES
    cmp rax, r9
    cmova rax, r8
    jmp .Lsurface_cycle_check
.Lsurface_cycle_previous:
    sub rax, SURFACE_RECORD_BYTES
    cmp rax, r8
    cmovb rax, r9
.Lsurface_cycle_check:
    cmp dword ptr [rax + SURFACE_VISIBLE], 1
    je .Lsurface_cycle_found
    loop .Lsurface_cycle_next
.Lsurface_cycle_done:
    ret
.Lsurface_cycle_found:
    mov rdi, rax
    jmp surface_change_focus
.endif
