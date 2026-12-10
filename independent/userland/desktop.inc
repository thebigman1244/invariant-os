.include "userland/desktop_draw.inc"

.equ DESKTOP_WAIT_CALL, 5
.equ DESKTOP_CLOSE_CALL, 11
.equ DESKTOP_OPEN_PATH_CALL, 12
.equ DESKTOP_LAUNCH_CALL, 15

desktop_start:
    mov r15d, DESKTOP_DATA
    xor ebx, ebx                  # Selected launcher action.
    mov ebp, -1                   # Button held by the pointer.
    xor r13d, r13d                # Running app PID.
    xor r14d, r14d                # Title or launch feedback.
    mov edi, DESKTOP_CANVAS_SIZE
    mov esi, edi
    mov eax, DESKTOP_CREATE_CALL
    int 0x80
    test rax, rax
    js .Ldesktop_exit_failure
    mov r12, rax
    call .Ldesktop_draw_launcher

.Ldesktop_event_loop:
    test r13d, r13d
    jz .Ldesktop_poll
    mov rdi, r13
    mov esi, 1                    # Poll the child without blocking input.
    mov eax, DESKTOP_WAIT_CALL
    int 0x80
    cmp rax, -11
    je .Ldesktop_poll
    xor r13d, r13d
    xor r14d, r14d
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
    cmp eax, ebp
    mov ebp, -1
    jne .Ldesktop_event_loop
    test eax, eax
    js .Ldesktop_event_loop
    jmp .Ldesktop_activate

.Ldesktop_press:
    call .Ldesktop_hit_button
    mov ebp, eax
    test eax, eax
    js .Ldesktop_event_loop
    mov ebx, eax
    call .Ldesktop_draw_launcher
    jmp .Ldesktop_event_loop

.Ldesktop_key:
    cmp al, 9
    jne .Ldesktop_enter
    xor ebx, 1
    call .Ldesktop_draw_launcher
    jmp .Ldesktop_event_loop
.Ldesktop_enter:
    cmp al, 13
    jne .Ldesktop_event_loop
    mov eax, ebx
.Ldesktop_activate:
    test r13d, r13d
    jnz .Ldesktop_in_use
    test eax, eax
    jnz .Ldesktop_exit_success

    lea rdi, [rip + .Ldesktop_application]
    lea rsi, [rip + .Ldesktop_application_end]
    sub rsi, rdi
    mov eax, DESKTOP_OPEN_PATH_CALL
    int 0x80
    test rax, rax
    js .Ldesktop_missing
    mov r9, rax
    mov rdi, rax
    mov eax, DESKTOP_LAUNCH_CALL
    int 0x80
    mov r10, rax
    mov rdi, r9
    mov eax, DESKTOP_CLOSE_CALL
    int 0x80
    test r10, r10
    js .Ldesktop_denied
    mov r13, r10
    xor r14d, r14d
    jmp .Ldesktop_feedback
.Ldesktop_missing:
    cmp rax, -2
    jne .Ldesktop_denied
    mov r14d, 1
    jmp .Ldesktop_feedback
.Ldesktop_denied:
    mov r14d, 2
    jmp .Ldesktop_feedback
.Ldesktop_in_use:
    mov r14d, 3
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

# RAX contains an event. Return 0 for Count, 1 for Quit, or -1.
.Ldesktop_hit_button:
    movzx ecx, ax
    cmp ecx, 2
    jb .Ldesktop_hit_none
    cmp ecx, 29
    ja .Ldesktop_hit_none
    shr eax, 16
    cmp eax, 11
    jb .Ldesktop_hit_none
    cmp eax, 19
    jbe .Ldesktop_hit_count
    cmp eax, 21
    jb .Ldesktop_hit_none
    cmp eax, 29
    ja .Ldesktop_hit_none
    mov eax, 1
    ret
.Ldesktop_hit_count:
    xor eax, eax
    ret
.Ldesktop_hit_none:
    mov eax, -1
    ret

.Ldesktop_draw_launcher:
    desktop_box 0, 0, 32, 32, DESKTOP_PAPER
    desktop_box 0, 0, 32, 10, DESKTOP_INK
    test ebx, ebx
    jnz .Ldesktop_mark_quit
    desktop_box 2, 11, 28, 9, DESKTOP_ORANGE
    jmp .Ldesktop_fill_buttons
.Ldesktop_mark_quit:
    desktop_box 2, 21, 28, 9, DESKTOP_ORANGE
.Ldesktop_fill_buttons:
    desktop_box 3, 12, 26, 7, DESKTOP_BLUE
    desktop_box 3, 22, 26, 7, DESKTOP_BLUE
    desktop_label .Ldesktop_count, 6, 13, DESKTOP_PAPER
    desktop_label .Ldesktop_quit, 8, 23, DESKTOP_PAPER

    cmp r14d, 1
    je .Ldesktop_title_missing
    cmp r14d, 2
    je .Ldesktop_title_denied
    cmp r14d, 3
    je .Ldesktop_title_running
    desktop_label .Ldesktop_title, 2, 3, DESKTOP_PAPER
    jmp .Ldesktop_finish_launcher
.Ldesktop_title_missing:
    desktop_label .Ldesktop_no_app, 2, 3, DESKTOP_PAPER
    jmp .Ldesktop_finish_launcher
.Ldesktop_title_denied:
    desktop_label .Ldesktop_app_denied, 2, 3, DESKTOP_PAPER
    jmp .Ldesktop_finish_launcher
.Ldesktop_title_running:
    desktop_label .Ldesktop_app_running, 1, 3, DESKTOP_PAPER
.Ldesktop_finish_launcher:
    call .Ldesktop_upload
    test rax, rax
    js .Ldesktop_exit_failure
    ret

.Ldesktop_title: .asciz "Apps"
.Ldesktop_count: .asciz "Count"
.Ldesktop_quit: .asciz "Quit"
.Ldesktop_no_app: .asciz "No app"
.Ldesktop_app_denied: .asciz "Denied"
.Ldesktop_app_running: .asciz "App open"

.Ldesktop_application: .ascii "/counter.ivx"
.Ldesktop_application_end:

desktop_drawing_functions
desktop_end:

.purgem desktop_box
.purgem desktop_label
.purgem desktop_drawing_functions
