.equ SURFACE_SCENE_ACTIVE, 106080
.equ SURFACE_SEQUENCE, TASKS_CONSOLE_FOREGROUND + 8
.equ SURFACE_TABLE, SURFACE_SEQUENCE + 8
.equ SURFACE_SLOTS, 4
.equ SURFACE_RECORD_BYTES, 64
.equ SURFACE_HANDLE, 0
.equ SURFACE_OWNER, 8
.equ SURFACE_FRAME, 16
.equ SURFACE_WIDTH, 24
.equ SURFACE_HEIGHT, 28
.equ SURFACE_X, 32
.equ SURFACE_Y, 36
.equ SURFACE_VISIBLE, 40
.equ SURFACE_LIMIT, 32
.equ SURFACE_EDGE_VISIBLE, 16
.equ SURFACE_MARGIN, 16
.equ SURFACE_TILE_STEP, 48
.if INVARIANT_DESKTOP
.equ SURFACE_SCALE_SHIFT, 2
.equ SURFACE_DESKTOP_X, 24
.equ SURFACE_DESKTOP_STEP, 152
.equ SURFACE_DESKTOP_Y, 24
.equ SURFACE_FOCUS_GAP, 8
.equ SURFACE_FOCUS_HEIGHT, 4
.equ SURFACE_FOCUS_COLOR, 0x00e89459
.equ SURFACE_MIN_WIDTH, SURFACE_DESKTOP_X + TASK_DESKTOP_APP_LIMIT * SURFACE_DESKTOP_STEP + (SURFACE_LIMIT << SURFACE_SCALE_SHIFT)
.if TASK_DESKTOP_APP_LIMIT + 1 > SURFACE_SLOTS
.error "desktop windows exceed the surface table"
.endif
.equ SURFACE_MIN_HEIGHT, SURFACE_DESKTOP_Y + (SURFACE_LIMIT << SURFACE_SCALE_SHIFT)
.equ SURFACE_BACKGROUND, 0x0017202b
.else
.equ SURFACE_SCALE_SHIFT, 0
.equ SURFACE_MIN_WIDTH, SURFACE_MARGIN + 2 * SURFACE_TILE_STEP + SURFACE_LIMIT + SURFACE_EDGE_VISIBLE
.equ SURFACE_MIN_HEIGHT, SURFACE_MARGIN + SURFACE_LIMIT + SURFACE_EDGE_VISIBLE
.equ SURFACE_BACKGROUND, 0x00101922
.endif
.if SURFACE_SCENE_ACTIVE + 8 > TASKS_BASE
.error "surface scene state exceeds the space below task state"
.endif
.if SURFACE_TABLE + SURFACE_SLOTS * SURFACE_RECORD_BYTES > TASKS_BASE + TASKS_WORKSPACE_BYTES
.error "surface table exceeds task workspace"
.endif
.if SURFACE_LIMIT * SURFACE_LIMIT * 4 != PAGE_SIZE
.error "maximum surface must fit exactly one frame"
.endif

# The desktop owns this framebuffer until shutdown. Where no desktop is
# built, the boot profiles use an independent scene for exercising surfaces.
surface_scene_init:
    mov byte ptr [rbx + SURFACE_SCENE_ACTIVE], 0
    cmp qword ptr [rbx + FB_VIRTUAL_ADDRESS], 0
    je .Lsurface_scene_done
    cmp dword ptr [r12 + CTX_FB_WIDTH], SURFACE_MIN_WIDTH
    jb .Lsurface_scene_done
    cmp dword ptr [r12 + CTX_FB_HEIGHT], SURFACE_MIN_HEIGHT
    jb .Lsurface_scene_done

    mov rdi, [rbx + FB_VIRTUAL_ADDRESS]
    mov r8d, [r12 + CTX_FB_WIDTH]
    mov r9d, [r12 + CTX_FB_HEIGHT]
    mov edx, [r12 + CTX_FB_STRIDE]
    sub edx, r8d
    shl edx, 2
    mov eax, SURFACE_BACKGROUND
    cmp dword ptr [r12 + CTX_FB_FORMAT], 0
    jne .Lsurface_scene_row
    bswap eax
    shr eax, 8
.Lsurface_scene_row:
    mov ecx, r8d
    rep stosd
    add rdi, rdx
    dec r9d
    jnz .Lsurface_scene_row
    sfence
    mov byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
.Lsurface_scene_done:
    ret

# Create a bounded surface for the calling task. No pages are user-mapped.
surface_create:
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    jne .Lsurface_unavailable
.if INVARIANT_DESKTOP
    cmp byte ptr [r13 + TASK_DISPLAY_GRANTED], 1
    jne .Lsurface_call_denied
    cmp dword ptr [r13 + TASK_DESKTOP_SLOT], TASK_DESKTOP_APP_LIMIT
    ja .Lsurface_call_denied
.endif
    lea rax, [rdi - 1]
    cmp rax, SURFACE_LIMIT - 1
    ja .Lsurface_bounds
    lea rax, [rsi - 1]
    cmp rax, SURFACE_LIMIT - 1
    ja .Lsurface_bounds

    push rbp
    push r15
    sub rsp, 8
    mov [rsp], edi
    mov [rsp + 4], esi
.if INVARIANT_DESKTOP
    # A task keeps its reserved window even if its first present is delayed.
    imul eax, dword ptr [r13 + TASK_DESKTOP_SLOT], SURFACE_RECORD_BYTES
    lea rbp, [rbx + SURFACE_TABLE + rax]
    cmp [rbp + SURFACE_OWNER], r13
    je .Lsurface_duplicate
    cmp qword ptr [rbp + SURFACE_HANDLE], 0
    jne .Lsurface_full
.else
    xor ebp, ebp
    lea r15, [rbx + SURFACE_TABLE]
    mov ecx, SURFACE_SLOTS
.Lsurface_free_slot:
    cmp [r15 + SURFACE_OWNER], r13
    je .Lsurface_duplicate
    cmp qword ptr [r15 + SURFACE_HANDLE], 0
    jne .Lsurface_next_slot
    test rbp, rbp
    cmovz rbp, r15
.Lsurface_next_slot:
    add r15, SURFACE_RECORD_BYTES
    loop .Lsurface_free_slot

    test rbp, rbp
    jz .Lsurface_full
.endif
    mov r15, [rbx + SURFACE_SEQUENCE]
    inc r15
    jle .Lsurface_full
    call vm_zero_frame
    jc .Lsurface_no_frame
    mov [rbp + SURFACE_FRAME], rax
    mov eax, [rsp]
    mov [rbp + SURFACE_WIDTH], eax
    mov eax, [rsp + 4]
    mov [rbp + SURFACE_HEIGHT], eax
    mov [rbp + SURFACE_OWNER], r13
    mov [rbp + SURFACE_HANDLE], r15
    mov [rbx + SURFACE_SEQUENCE], r15

.if INVARIANT_DESKTOP
    imul eax, dword ptr [r13 + TASK_DESKTOP_SLOT], SURFACE_DESKTOP_STEP
    add eax, SURFACE_DESKTOP_X
    mov edx, SURFACE_DESKTOP_Y
.else
    # Three fixed top tiles and one edge tile, clipped by the renderer.
    lea rdx, [rbx + SURFACE_TABLE]
    mov rax, rbp
    sub rax, rdx
    shr eax, 6
    cmp eax, 1
    je .Lsurface_edge_tile
    test eax, eax
    jz .Lsurface_top_tile
    dec eax
.Lsurface_top_tile:
    imul eax, SURFACE_TILE_STEP
    add eax, SURFACE_MARGIN
    mov edx, SURFACE_MARGIN
    jmp .Lsurface_store_tile
.Lsurface_edge_tile:
    mov eax, [r12 + CTX_FB_WIDTH]
    sub eax, SURFACE_EDGE_VISIBLE
    mov edx, [r12 + CTX_FB_HEIGHT]
    sub edx, SURFACE_EDGE_VISIBLE
.Lsurface_store_tile:
.endif
    mov [rbp + SURFACE_X], eax
    mov [rbp + SURFACE_Y], edx
    mov dword ptr [rbp + SURFACE_VISIBLE], 0
    mov rax, r15
    jmp .Lsurface_create_return
.Lsurface_duplicate:
    mov rax, -17
    jmp .Lsurface_create_return
.Lsurface_full:
    mov rax, -28
    jmp .Lsurface_create_return
.Lsurface_no_frame:
    mov rax, -12
.Lsurface_create_return:
    add rsp, 8
    pop r15
    pop rbp
    ret

# Return only a record owned by the trusted current task. Preserve the
# remaining syscall arguments for upload_row.
surface_find_owned:
    test rdi, rdi
    jz .Lsurface_not_owned
    lea rax, [rbx + SURFACE_TABLE]
    mov ecx, SURFACE_SLOTS
.Lsurface_find:
    cmp [rax + SURFACE_HANDLE], rdi
    je .Lsurface_found
    add rax, SURFACE_RECORD_BYTES
    loop .Lsurface_find
    jmp .Lsurface_not_owned
.Lsurface_found:
    cmp [rax + SURFACE_OWNER], r13
    je .Lsurface_find_return
.Lsurface_not_owned:
    xor eax, eax
.Lsurface_find_return:
    ret

# RDI handle, RSI x, RDX y, R10 width, R8 pointer to source pixels.
surface_upload_row:
    sub rsp, 8
    call surface_find_owned
    test rax, rax
    jz .Lsurface_upload_denied
    mov ecx, [rax + SURFACE_HEIGHT]
    cmp rdx, rcx
    jae .Lsurface_upload_bounds
    mov ecx, [rax + SURFACE_WIDTH]
    cmp rsi, rcx
    jae .Lsurface_upload_bounds
    sub rcx, rsi
    test r10, r10
    jz .Lsurface_upload_bounds
    cmp r10, rcx
    ja .Lsurface_upload_bounds

    mov ecx, [rax + SURFACE_WIDTH]
    imul rdx, rcx
    add rdx, rsi
    mov rdi, [rax + SURFACE_FRAME]
    lea rdi, [rdi + rdx * 4]
    mov rsi, r8
    lea rdx, [r10 * 4]
    call copy_from_user
    jc .Lsurface_upload_fault
    xor eax, eax
    jmp .Lsurface_upload_return
.Lsurface_upload_bounds:
    mov rax, -22
    jmp .Lsurface_upload_return
.Lsurface_upload_fault:
    mov rax, -14
    jmp .Lsurface_upload_return
.Lsurface_upload_denied:
    mov rax, -13
.Lsurface_upload_return:
    add rsp, 8
    ret

surface_present:
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    jne .Lsurface_unavailable
    sub rsp, 8
    call surface_find_owned
    test rax, rax
    jz .Lsurface_call_denied
    mov rdi, rax
.if INVARIANT_DESKTOP
    cmp dword ptr [rdi + SURFACE_VISIBLE], 0
    jne .Lsurface_present_visible
    mov dword ptr [rdi + SURFACE_VISIBLE], 1
    call surface_change_focus
.Lsurface_present_visible:
.else
    mov dword ptr [rdi + SURFACE_VISIBLE], 1
.endif
    mov esi, 1
    call surface_render_tile
    xor eax, eax
    add rsp, 8
    ret

surface_release:
    sub rsp, 8
    call surface_find_owned
    test rax, rax
    jz .Lsurface_call_denied
    mov rdi, rax
    call surface_destroy
    jc .Lsurface_release_error
    xor eax, eax
    add rsp, 8
    ret
.Lsurface_release_error:
    mov rax, -5
    add rsp, 8
    ret
.Lsurface_call_denied:
    mov rax, -13
    add rsp, 8
    ret
.Lsurface_unavailable:
    mov rax, -19
    ret
.Lsurface_bounds:
    mov rax, -22
    ret

# Called on normal exit, fault, and watchdog termination. At most one record
# belongs to this task. Return carry only for an allocator inconsistency.
surface_release_owner:
    lea rax, [rbx + SURFACE_TABLE]
    mov ecx, SURFACE_SLOTS
.Lsurface_owner_slot:
    cmp [rax + SURFACE_OWNER], rdi
    je .Lsurface_owner_found
    add rax, SURFACE_RECORD_BYTES
    loop .Lsurface_owner_slot
    clc
    ret
.Lsurface_owner_found:
    mov rdi, rax

surface_destroy:
    push rbp
    push r15
    sub rsp, 8
    mov rbp, rdi
    mov r15, [rdi + SURFACE_FRAME]
.if INVARIANT_DESKTOP
    cmp [rbx + SURFACE_INPUT_CAPTURE], rdi
    jne .Lsurface_destroy_focus
    mov qword ptr [rbx + SURFACE_INPUT_CAPTURE], 0
.Lsurface_destroy_focus:
.endif
.if INVARIANT_SURFACE_INPUT
    cmp [rbx + SURFACE_INPUT_FOCUS], rdi
    jne .Lsurface_destroy_unfocused
    xor edi, edi
.if INVARIANT_DESKTOP
    # Return focus to the launcher's reserved record if it is visible.
    lea rax, [rbx + SURFACE_TABLE]
    cmp rax, rbp
    je .Lsurface_restore_focus
    cmp dword ptr [rax + SURFACE_VISIBLE], 1
    cmove rdi, rax
.Lsurface_restore_focus:
.endif
    call surface_change_focus
    mov rdi, rbp
.Lsurface_destroy_unfocused:
.endif
    cmp dword ptr [rdi + SURFACE_VISIBLE], 0
    je .Lsurface_destroy_clear
    xor esi, esi
    call surface_render_tile
.Lsurface_destroy_clear:
    mov rdi, rbp
    mov ecx, SURFACE_RECORD_BYTES / 8
    xor eax, eax
    rep stosq
    mov rdi, r15
    call frame_free
    lea rsp, [rsp + 8]
    pop r15
    pop rbp
    ret

# RDI is a trusted owned record. ESI selects backing pixels or the scene's
# opaque background. Clip the tile to the screen before address arithmetic.
surface_render_tile:
    push rbx
    push rbp
    push r13
    push r14
    push r15
.if INVARIANT_SURFACE_INPUT
    sub rsp, 16
    mov [rsp], rdi
    mov [rsp + 8], esi
    call console_pointer_restore
    mov rdi, [rsp]
    mov esi, [rsp + 8]
    add rsp, 16
.endif
    mov r10d, esi
    mov r11, rdi
    mov eax, [r11 + SURFACE_X]
    mov edx, [r11 + SURFACE_Y]
    mov r8d, [r12 + CTX_FB_WIDTH]
    mov ebp, [r12 + CTX_FB_HEIGHT]
    sub r8d, eax
    jbe .Lsurface_render_done
    sub ebp, edx
    jbe .Lsurface_render_done
    mov ecx, [r11 + SURFACE_WIDTH]
    lea r15, [rcx * 4]
    shl ecx, SURFACE_SCALE_SHIFT
    cmp r8d, ecx
    cmova r8d, ecx
    mov ecx, [r11 + SURFACE_HEIGHT]
    shl ecx, SURFACE_SCALE_SHIFT
    cmp ebp, ecx
    cmova ebp, ecx
    mov r14d, [r12 + CTX_FB_STRIDE]
    shl r14, 2
    imul rdx, r14
    lea rdx, [rdx + rax * 4]
    mov rbx, [rbx + FB_VIRTUAL_ADDRESS]
    add rbx, rdx
    mov r13, [r11 + SURFACE_FRAME]
    mov r9d, [r12 + CTX_FB_FORMAT]
.Lsurface_render_row:
    mov rdi, rbx
    mov ecx, r8d
    test r10d, r10d
    jz .Lsurface_render_background
    mov rsi, r13
.Lsurface_render_pixel:
    lodsd
    and eax, 0x00ffffff
    test r9d, r9d
    jnz .Lsurface_render_store
    bswap eax
    shr eax, 8
.Lsurface_render_store:
    .rept (1 << SURFACE_SCALE_SHIFT)
    stosd
    .endr
    sub ecx, 1 << SURFACE_SCALE_SHIFT
    jnz .Lsurface_render_pixel
    jmp .Lsurface_render_next
.Lsurface_render_background:
    mov eax, SURFACE_BACKGROUND
    test r9d, r9d
    jnz .Lsurface_render_clear
    bswap eax
    shr eax, 8
.Lsurface_render_clear:
    rep stosd
.Lsurface_render_next:
    add rbx, r14
    dec ebp
.if INVARIANT_DESKTOP
    # Desktop geometry is fully on screen, so each source row has four copies.
    test ebp, (1 << SURFACE_SCALE_SHIFT) - 1
    jnz .Lsurface_render_row
.endif
    add r13, r15
    test ebp, ebp
    jnz .Lsurface_render_row
    sfence
.Lsurface_render_done:
.if INVARIANT_SURFACE_INPUT
    call console_pointer_repaint
.endif
    pop r15
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret


.if INVARIANT_DESKTOP
# Change only the compositor's cue. Pixels uploaded to a surface remain
# unpublished until its owner presents them. Restore the cursor once before
# writing the strips, then sample the new backing under it.
# RDI is the old focused record, RSI is the new one.
surface_render_focus_change:
    sub rsp, 24
    mov [rsp], rdi
    mov [rsp + 8], rsi
    call console_pointer_restore
    mov rdi, [rsp]
    mov eax, SURFACE_BACKGROUND
    call .Lsurface_focus_strip
    mov rdi, [rsp + 8]
    mov eax, SURFACE_FOCUS_COLOR
    call .Lsurface_focus_strip
    sfence
    call console_pointer_repaint
    add rsp, 24
    ret

.Lsurface_focus_strip:
    test rdi, rdi
    jz .Lsurface_focus_skip
    cmp dword ptr [rdi + SURFACE_VISIBLE], 1
    jne .Lsurface_focus_skip
    mov edx, [rdi + SURFACE_Y]
    sub edx, SURFACE_FOCUS_GAP
    jb .Lsurface_focus_skip
    mov r8d, [rdi + SURFACE_WIDTH]
    shl r8d, SURFACE_SCALE_SHIFT
    mov r10d, [r12 + CTX_FB_STRIDE]
    shl r10d, 2
    imul rdx, r10
    mov r11d, [rdi + SURFACE_X]
    lea rdx, [rdx + r11 * 4]
    add rdx, [rbx + FB_VIRTUAL_ADDRESS]
    cmp dword ptr [r12 + CTX_FB_FORMAT], 0
    jne .Lsurface_focus_color_ready
    bswap eax
    shr eax, 8
.Lsurface_focus_color_ready:
    mov r9d, SURFACE_FOCUS_HEIGHT
.Lsurface_focus_row:
    mov rdi, rdx
    mov ecx, r8d
    rep stosd
    add rdx, r10
    dec r9d
    jnz .Lsurface_focus_row
.Lsurface_focus_skip:
    ret
.endif
