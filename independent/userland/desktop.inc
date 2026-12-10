.include "userland/desktop_draw.inc"

.equ DESKTOP_WAIT_CALL, 5
.equ DESKTOP_CLOSE_CALL, 11
.equ DESKTOP_OPEN_PATH_CALL, 12
.equ DESKTOP_READ_DIR_CALL, 14
.equ DESKTOP_LAUNCH_CALL, 15

.equ LAUNCHER_OPEN, 0
.equ LAUNCHER_QUIT, 1
.equ LAUNCHER_PREVIOUS, 2
.equ LAUNCHER_NEXT, 3
.equ LAUNCHER_NO_ACTION, -1
.equ LAUNCHER_DENIED, 1
.equ LAUNCHER_BUSY, 2
.equ LAUNCHER_STOPPED, 3
.equ LAUNCHER_FULL, 4
.equ LAUNCHER_CHILD_LIMIT, 2
.if LAUNCHER_CHILD_LIMIT != TASK_DESKTOP_APP_LIMIT
.error "launcher child tracking must match the desktop app quota"
.endif

.equ LAUNCHER_COUNT, 0
.equ LAUNCHER_INDEX, 4
.equ LAUNCHER_ACTION, 8
.equ LAUNCHER_PRESSED, 12
.equ LAUNCHER_CHILDREN, 16
.equ LAUNCHER_FEEDBACK, LAUNCHER_CHILDREN + LAUNCHER_CHILD_LIMIT * 8
.equ LAUNCHER_NAMES, LAUNCHER_FEEDBACK + 8
.equ LAUNCHER_ENTRY_LENGTH, VOLUME_NAME_BYTES
.equ LAUNCHER_ENTRY_BYTES, VOLUME_NAME_BYTES + 8
.equ LAUNCHER_SCAN_NAME, LAUNCHER_NAMES + VOLUME_ENTRIES * LAUNCHER_ENTRY_BYTES
.equ LAUNCHER_LINE, LAUNCHER_SCAN_NAME + VOLUME_NAME_BYTES
.equ LAUNCHER_LINE_WIDTH, 8
.equ LAUNCHER_STACK_BYTES, LAUNCHER_LINE + 16
.equ LAUNCHER_MUTED, 0x59636a

# The framebuffer is private to this task. The directory catalog, selection,
# and live child PIDs are on the stack, separate from the uploaded canvas.
desktop_start:
    mov r15d, DESKTOP_DATA
    sub rsp, LAUNCHER_STACK_BYTES
    mov rbx, rsp
    xor eax, eax
    mov [rbx + LAUNCHER_COUNT], rax
    mov [rbx + LAUNCHER_ACTION], eax
    mov dword ptr [rbx + LAUNCHER_PRESSED], LAUNCHER_NO_ACTION
    mov [rbx + LAUNCHER_CHILDREN], rax
    mov [rbx + LAUNCHER_CHILDREN + 8], rax
    mov [rbx + LAUNCHER_FEEDBACK], eax
    call .Ldesktop_scan
    cmp dword ptr [rbx + LAUNCHER_COUNT], 0
    jne .Ldesktop_create
    mov dword ptr [rbx + LAUNCHER_ACTION], LAUNCHER_QUIT
.Ldesktop_create:
    mov edi, DESKTOP_CANVAS_SIZE
    mov esi, edi
    mov eax, DESKTOP_CREATE_CALL
    int 0x80
    test rax, rax
    js .Ldesktop_exit_failure
    mov r12, rax
    call .Ldesktop_draw_launcher

.Ldesktop_event_loop:
    xor r13d, r13d
    xor r14d, r14d
    xor r8d, r8d
.Ldesktop_poll_child:
    mov rdi, [rbx + LAUNCHER_CHILDREN + r13 * 8]
    test rdi, rdi
    jz .Ldesktop_next_child
    mov esi, 1                    # Poll without blocking the launcher.
    mov eax, DESKTOP_WAIT_CALL
    int 0x80
    cmp rax, -11
    je .Ldesktop_next_child
    mov qword ptr [rbx + LAUNCHER_CHILDREN + r13 * 8], 0
    or r14, rax
    mov r8d, 1
.Ldesktop_next_child:
    inc r13d
    cmp r13d, LAUNCHER_CHILD_LIMIT
    jb .Ldesktop_poll_child
    test r8d, r8d
    jz .Ldesktop_poll
    xor eax, eax
    mov ecx, LAUNCHER_STOPPED
    test r14, r14
    cmovnz eax, ecx
    mov [rbx + LAUNCHER_FEEDBACK], eax
    call .Ldesktop_draw_launcher

.Ldesktop_poll:
    mov rdi, r12
    mov eax, DESKTOP_INPUT_CALL
    int 0x80
    test rax, rax
    js .Ldesktop_exit_failure
    jz .Ldesktop_idle
    bt rax, DESKTOP_KEY_BIT
    jc .Ldesktop_key
    bt rax, DESKTOP_PRESS_BIT
    jc .Ldesktop_press
    bt rax, DESKTOP_RELEASE_BIT
    jnc .Ldesktop_event_loop
    call .Ldesktop_hit_button
    cmp eax, [rbx + LAUNCHER_PRESSED]
    mov dword ptr [rbx + LAUNCHER_PRESSED], LAUNCHER_NO_ACTION
    jne .Ldesktop_event_loop
    test eax, eax
    jns .Ldesktop_activate
    jmp .Ldesktop_event_loop

.Ldesktop_press:
    call .Ldesktop_hit_button
    mov [rbx + LAUNCHER_PRESSED], eax
    cmp eax, LAUNCHER_QUIT
    ja .Ldesktop_event_loop
    mov [rbx + LAUNCHER_ACTION], eax
    call .Ldesktop_draw_launcher
    jmp .Ldesktop_event_loop

.Ldesktop_key:
    mov ecx, LAUNCHER_PREVIOUS
    cmp al, 0x80                  # Left arrow from the desktop keyboard ABI.
    je .Ldesktop_key_activate
    cmp al, '['
    je .Ldesktop_key_activate
    mov ecx, LAUNCHER_NEXT
    cmp al, 0x81                  # Right arrow from the desktop keyboard ABI.
    je .Ldesktop_key_activate
    cmp al, ']'
    je .Ldesktop_key_activate
    cmp al, 9
    je .Ldesktop_key_tab
    cmp al, 13
    jne .Ldesktop_event_loop
    mov ecx, [rbx + LAUNCHER_ACTION]
.Ldesktop_key_activate:
    mov dword ptr [rbx + LAUNCHER_PRESSED], LAUNCHER_NO_ACTION
    mov eax, ecx
    jmp .Ldesktop_activate
.Ldesktop_key_tab:
    cmp dword ptr [rbx + LAUNCHER_COUNT], 0
    je .Ldesktop_event_loop
    mov dword ptr [rbx + LAUNCHER_PRESSED], LAUNCHER_NO_ACTION
    xor dword ptr [rbx + LAUNCHER_ACTION], 1
    call .Ldesktop_draw_launcher
    jmp .Ldesktop_event_loop

.Ldesktop_activate:
    cmp eax, LAUNCHER_PREVIOUS
    je .Ldesktop_previous
    cmp eax, LAUNCHER_NEXT
    je .Ldesktop_next
    cmp eax, LAUNCHER_QUIT
    jne .Ldesktop_open
    mov rax, [rbx + LAUNCHER_CHILDREN]
    or rax, [rbx + LAUNCHER_CHILDREN + 8]
    jnz .Ldesktop_in_use
    jmp .Ldesktop_exit_success

.Ldesktop_open:
    cmp dword ptr [rbx + LAUNCHER_COUNT], 0
    je .Ldesktop_event_loop

    call .Ldesktop_selected_name
    mov esi, [rdi + LAUNCHER_ENTRY_LENGTH]
    mov eax, DESKTOP_OPEN_PATH_CALL
    int 0x80
    test rax, rax
    js .Ldesktop_denied
    mov r9, rax
    mov rdi, rax
    mov eax, DESKTOP_LAUNCH_CALL
    int 0x80
    mov r10, rax
    mov rdi, r9
    mov eax, DESKTOP_CLOSE_CALL
    int 0x80
    cmp r10, -28
    je .Ldesktop_full
    test r10, r10
    jle .Ldesktop_denied

    cmp qword ptr [rbx + LAUNCHER_CHILDREN], 0
    je .Ldesktop_save_first
    cmp qword ptr [rbx + LAUNCHER_CHILDREN + 8], 0
    jne .Ldesktop_exit_failure
    mov [rbx + LAUNCHER_CHILDREN + 8], r10
    jmp .Ldesktop_launched
.Ldesktop_save_first:
    mov [rbx + LAUNCHER_CHILDREN], r10
.Ldesktop_launched:
    mov dword ptr [rbx + LAUNCHER_FEEDBACK], 0
    jmp .Ldesktop_feedback

.Ldesktop_previous:
    cmp dword ptr [rbx + LAUNCHER_COUNT], 1
    jbe .Ldesktop_event_loop
    mov eax, [rbx + LAUNCHER_INDEX]
    test eax, eax
    jnz .Ldesktop_predecessor
    mov eax, [rbx + LAUNCHER_COUNT]
.Ldesktop_predecessor:
    dec eax
    jmp .Ldesktop_choose
.Ldesktop_next:
    mov ecx, [rbx + LAUNCHER_COUNT]
    cmp ecx, 1
    jbe .Ldesktop_event_loop
    mov eax, [rbx + LAUNCHER_INDEX]
    inc eax
    cmp eax, ecx
    jb .Ldesktop_choose
    xor eax, eax
.Ldesktop_choose:
    mov [rbx + LAUNCHER_INDEX], eax
    mov dword ptr [rbx + LAUNCHER_ACTION], LAUNCHER_OPEN
    mov dword ptr [rbx + LAUNCHER_FEEDBACK], 0
    jmp .Ldesktop_feedback

.Ldesktop_denied:
    mov dword ptr [rbx + LAUNCHER_FEEDBACK], LAUNCHER_DENIED
    jmp .Ldesktop_feedback
.Ldesktop_full:
    mov dword ptr [rbx + LAUNCHER_FEEDBACK], LAUNCHER_FULL
    jmp .Ldesktop_feedback
.Ldesktop_in_use:
    mov dword ptr [rbx + LAUNCHER_FEEDBACK], LAUNCHER_BUSY
.Ldesktop_feedback:
    call .Ldesktop_draw_launcher
    jmp .Ldesktop_event_loop

.Ldesktop_idle:
    mov edi, 2
    mov eax, DESKTOP_SLEEP_CALL
    int 0x80
    jmp .Ldesktop_event_loop

.Ldesktop_exit_failure:
    mov edi, 1
    jmp .Ldesktop_exit
.Ldesktop_exit_success:
    xor edi, edi
.Ldesktop_exit:
    mov eax, DESKTOP_EXIT_CALL
    int 0x80
    ud2

# Syscall 14 enumerates only regular root files. Keep the exact counted
# name for launch, after checking its suffix and the fixed catalog bounds.
.Ldesktop_scan:
    xor r13d, r13d
.Ldesktop_scan_next:
    cmp r13d, VOLUME_ENTRIES
    jae .Ldesktop_scan_done
    mov edi, r13d
    lea rsi, [rbx + LAUNCHER_SCAN_NAME]
    mov eax, DESKTOP_READ_DIR_CALL
    int 0x80
    cmp eax, 1
    jne .Ldesktop_scan_done
    inc r13d
    xor ecx, ecx
.Ldesktop_scan_length:
    cmp ecx, VOLUME_NAME_BYTES
    jae .Ldesktop_scan_next
    cmp byte ptr [rsi + rcx], 0
    je .Ldesktop_scan_suffix
    inc ecx
    jmp .Ldesktop_scan_length
.Ldesktop_scan_suffix:
    cmp ecx, 4
    jb .Ldesktop_scan_next
    cmp dword ptr [rsi + rcx - 4], 0x7876692e  # .ivx
    jne .Ldesktop_scan_next
    imul eax, dword ptr [rbx + LAUNCHER_COUNT], LAUNCHER_ENTRY_BYTES
    lea rdi, [rbx + rax + LAUNCHER_NAMES]
    mov [rdi + LAUNCHER_ENTRY_LENGTH], ecx
    mov ecx, VOLUME_NAME_BYTES / 8
    rep movsq
    inc dword ptr [rbx + LAUNCHER_COUNT]
    jmp .Ldesktop_scan_next
.Ldesktop_scan_done:
    ret

.Ldesktop_selected_name:
    imul eax, dword ptr [rbx + LAUNCHER_INDEX], LAUNCHER_ENTRY_BYTES
    lea rdi, [rbx + rax + LAUNCHER_NAMES]
    ret

# RAX contains an event. Only currently visible controls can be activated.
.Ldesktop_hit_button:
    movzx ecx, ax
    shr eax, 16
    cmp eax, 6
    jbe .Ldesktop_hit_navigation
    cmp eax, 27
    jb .Ldesktop_hit_none
    cmp eax, 31
    ja .Ldesktop_hit_none
    cmp ecx, 16
    jae .Ldesktop_hit_quit
    cmp dword ptr [rbx + LAUNCHER_COUNT], 0
    je .Ldesktop_hit_none
    mov eax, LAUNCHER_OPEN
    ret
.Ldesktop_hit_quit:
    mov eax, LAUNCHER_QUIT
    ret
.Ldesktop_hit_navigation:
    cmp dword ptr [rbx + LAUNCHER_COUNT], 1
    jbe .Ldesktop_hit_none
    cmp ecx, 8
    jb .Ldesktop_hit_previous
    cmp ecx, 24
    jb .Ldesktop_hit_none
    mov eax, LAUNCHER_NEXT
    ret
.Ldesktop_hit_previous:
    mov eax, LAUNCHER_PREVIOUS
    ret
.Ldesktop_hit_none:
    mov eax, LAUNCHER_NO_ACTION
    ret

.Ldesktop_draw_launcher:
    desktop_box 0, 0, 32, 32, DESKTOP_PAPER
    desktop_box 0, 0, 32, 7, DESKTOP_INK
    desktop_label .Ldesktop_title, 8, 1, DESKTOP_PAPER
    cmp dword ptr [rbx + LAUNCHER_COUNT], 1
    jbe .Ldesktop_draw_selection
    desktop_box 0, 0, 8, 7, DESKTOP_BLUE
    desktop_box 24, 0, 8, 7, DESKTOP_BLUE
    desktop_label .Ldesktop_left_arrow, 2, 1, DESKTOP_PAPER
    desktop_label .Ldesktop_right_arrow, 27, 1, DESKTOP_PAPER

.Ldesktop_draw_selection:
    cmp dword ptr [rbx + LAUNCHER_COUNT], 0
    je .Ldesktop_draw_empty
    mov eax, [rbx + LAUNCHER_FEEDBACK]
    cmp eax, LAUNCHER_DENIED
    je .Ldesktop_draw_denied
    cmp eax, LAUNCHER_BUSY
    je .Ldesktop_draw_busy
    cmp eax, LAUNCHER_STOPPED
    je .Ldesktop_draw_stopped
    cmp eax, LAUNCHER_FULL
    je .Ldesktop_draw_full
    call .Ldesktop_draw_name
    jmp .Ldesktop_draw_open
.Ldesktop_draw_denied:
    desktop_label .Ldesktop_denied_label, 1, 7, DESKTOP_INK
    jmp .Ldesktop_draw_open
.Ldesktop_draw_busy:
    desktop_label .Ldesktop_busy_label, 1, 7, DESKTOP_INK
    jmp .Ldesktop_draw_open
.Ldesktop_draw_stopped:
    desktop_label .Ldesktop_stopped_label, 1, 7, DESKTOP_INK
    jmp .Ldesktop_draw_open
.Ldesktop_draw_full:
    desktop_label .Ldesktop_full_label, 1, 7, DESKTOP_INK
    jmp .Ldesktop_draw_open
.Ldesktop_draw_empty:
    desktop_label .Ldesktop_no_app, 1, 7, DESKTOP_INK
    desktop_label .Ldesktop_open_label, 1, 27, LAUNCHER_MUTED
    jmp .Ldesktop_draw_quit

.Ldesktop_draw_open:
    cmp dword ptr [rbx + LAUNCHER_ACTION], LAUNCHER_OPEN
    jne .Ldesktop_open_normal
    desktop_box 0, 27, 16, 5, DESKTOP_ORANGE
    desktop_label .Ldesktop_open_label, 1, 27, DESKTOP_INK
    jmp .Ldesktop_draw_quit
.Ldesktop_open_normal:
    desktop_box 0, 27, 16, 5, DESKTOP_BLUE
    desktop_label .Ldesktop_open_label, 1, 27, DESKTOP_PAPER
.Ldesktop_draw_quit:
    cmp dword ptr [rbx + LAUNCHER_ACTION], LAUNCHER_QUIT
    jne .Ldesktop_quit_normal
    desktop_box 16, 27, 16, 5, DESKTOP_ORANGE
    desktop_label .Ldesktop_quit_label, 17, 27, DESKTOP_INK
    jmp .Ldesktop_draw_present
.Ldesktop_quit_normal:
    desktop_box 16, 27, 16, 5, DESKTOP_BLUE
    desktop_label .Ldesktop_quit_label, 17, 27, DESKTOP_PAPER
.Ldesktop_draw_present:
    call .Ldesktop_upload
    test rax, rax
    js .Ldesktop_exit_failure
    ret

# Render the stem in up to four consecutive rows. Keep the suffix visible
# only for the valid empty-stem filename ".ivx".
.Ldesktop_draw_name:
    call .Ldesktop_selected_name
    mov r13, rdi
    mov r14d, [rdi + LAUNCHER_ENTRY_LENGTH]
    cmp r14d, 4
    je .Ldesktop_draw_name_start
    sub r14d, 4
.Ldesktop_draw_name_start:
    mov ebp, 7
.Ldesktop_draw_name_row:
    lea rdi, [rbx + LAUNCHER_LINE]
    mov rsi, r13
    mov ecx, LAUNCHER_LINE_WIDTH
    cmp ecx, r14d
    cmova ecx, r14d
    sub r14d, ecx
    add r13, rcx
    rep movsb
    mov byte ptr [rdi], 0
    lea rdi, [rbx + LAUNCHER_LINE]
    mov esi, 1
    mov edx, ebp
    mov ecx, DESKTOP_INK
    call .Ldesktop_draw_text
    add ebp, 5
    test r14d, r14d
    jnz .Ldesktop_draw_name_row
    ret

.Ldesktop_title: .asciz "Apps"
.Ldesktop_left_arrow: .asciz "<"
.Ldesktop_right_arrow: .asciz ">"
.Ldesktop_open_label: .asciz "Open"
.Ldesktop_quit_label: .asciz "Quit"
.Ldesktop_no_app: .asciz "No app"
.Ldesktop_denied_label: .asciz "Denied"
.Ldesktop_busy_label: .asciz "App open"
.Ldesktop_stopped_label: .asciz "Stopped"
.Ldesktop_full_label: .asciz "Full"

desktop_drawing_functions
desktop_end:

.purgem desktop_box
.purgem desktop_label
.purgem desktop_drawing_functions
