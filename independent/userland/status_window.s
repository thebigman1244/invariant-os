.intel_syntax noprefix
.text
.include "userland/desktop_draw.inc"

.equ STATUS_PID_CALL, 0
.equ STATUS_TIME_CALL, 38
.equ STATUS_SECONDS_Y, 26

.Lstatus_image:
    .long 0x31585649, 1
    .long .Lstatus_end - .Lstatus_image
    .long .Lstatus_start - .Lstatus_image
.Lstatus_start:
    mov r15d, DESKTOP_DATA
    xor ebp, ebp
    mov eax, STATUS_PID_CALL
    int 0x80
    test rax, rax
    jle .Lstatus_failed
    mov r13, rax
    mov eax, STATUS_TIME_CALL
    int 0x80
    test rax, rax
    js .Lstatus_failed
    mov r14, rax

    mov edi, DESKTOP_CANVAS_SIZE
    mov esi, edi
    mov eax, DESKTOP_CREATE_CALL
    int 0x80
    test rax, rax
    js .Lstatus_failed
    mov r12, rax

    desktop_box 0, 0, 32, 32, DESKTOP_PAPER
    desktop_box 0, 0, 32, 9, DESKTOP_INK
    desktop_box 25, 1, 6, 8, DESKTOP_ORANGE
    desktop_label .Lstatus_title, 1, 3, DESKTOP_PAPER
    desktop_label .Lstatus_cross, 26, 3, DESKTOP_INK
    desktop_label .Lstatus_pid, 1, 10, DESKTOP_INK
    desktop_box 1, 15, 30, 5, DESKTOP_BLUE
    mov rax, r13
    mov edx, 15
    call .Lstatus_draw_number
    desktop_label .Lstatus_secs, 1, 21, DESKTOP_INK
    call .Lstatus_draw_seconds
    call .Ldesktop_upload
    test rax, rax
    js .Lstatus_failed

.Lstatus_poll:
    mov rdi, r12
    mov eax, DESKTOP_INPUT_CALL
    int 0x80
    test rax, rax
    js .Lstatus_failed
    jz .Lstatus_idle
    bt rax, DESKTOP_KEY_BIT
    jc .Lstatus_key
    bt rax, DESKTOP_PRESS_BIT
    jc .Lstatus_press
    bt rax, DESKTOP_RELEASE_BIT
    jnc .Lstatus_poll
    call .Lstatus_hit_close
    and eax, ebp
    xor ebp, ebp
    test eax, eax
    jz .Lstatus_poll
    jmp .Lstatus_close
.Lstatus_press:
    call .Lstatus_hit_close
    mov ebp, eax
    jmp .Lstatus_poll
.Lstatus_key:
    cmp al, 27
    je .Lstatus_close
    jmp .Lstatus_poll

.Lstatus_idle:
    mov eax, STATUS_TIME_CALL
    int 0x80
    test rax, rax
    js .Lstatus_failed
    cmp rax, r14
    je .Lstatus_sleep
    mov r14, rax
    call .Lstatus_draw_seconds
    call .Lstatus_publish_seconds
    test rax, rax
    js .Lstatus_failed
.Lstatus_sleep:
    mov edi, 10
    mov eax, DESKTOP_SLEEP_CALL
    int 0x80
    jmp .Lstatus_poll

.Lstatus_failed:
    mov edi, 1
    jmp .Lstatus_exit
.Lstatus_close:
    xor edi, edi
.Lstatus_exit:
    mov eax, DESKTOP_EXIT_CALL
    int 0x80
    ud2

.Lstatus_hit_close:
    movzx ecx, ax
    shr eax, 16
    dec eax
    cmp eax, 7
    ja .Lstatus_hit_none
    sub ecx, 25
    cmp ecx, 5
    ja .Lstatus_hit_none
    mov eax, 1
    ret
.Lstatus_hit_none:
    xor eax, eax
    ret

.Lstatus_draw_seconds:
    desktop_box 1, STATUS_SECONDS_Y, 30, 5, DESKTOP_BLUE
    mov rax, r14
    mov edx, STATUS_SECONDS_Y
    jmp .Lstatus_draw_number

# RAX is the number and EDX the row. Retain a lower bound when the value
# cannot fit in the field.
.Lstatus_draw_number:
    cmp rax, 999999
    ja .Lstatus_draw_limit
    sub rsp, 16
    mov r8d, edx
    lea rdi, [rsp + 15]
    mov byte ptr [rdi], 0
    mov ecx, 10
    mov esi, 31
.Lstatus_digit:
    xor edx, edx
    div ecx
    add dl, '0'
    dec rdi
    mov [rdi], dl
    sub esi, 4
    test rax, rax
    jnz .Lstatus_digit
    mov edx, r8d
    mov ecx, DESKTOP_PAPER
    call .Ldesktop_draw_text
    add rsp, 16
    ret
.Lstatus_draw_limit:
    lea rdi, [rip + .Lstatus_limit]
    mov esi, 3
    mov ecx, DESKTOP_PAPER
    jmp .Ldesktop_draw_text

# Only overwrite the five rows occupied by the changing value.
.Lstatus_publish_seconds:
    lea r8, [r15 + STATUS_SECONDS_Y * DESKTOP_CANVAS_SIZE * 4]
    mov edx, STATUS_SECONDS_Y
.Lstatus_upload:
    mov rdi, r12
    xor esi, esi
    mov r10d, DESKTOP_CANVAS_SIZE
    mov eax, DESKTOP_UPLOAD_CALL
    int 0x80
    test rax, rax
    js .Lstatus_publish_done
    add r8, DESKTOP_CANVAS_SIZE * 4
    inc edx
    cmp edx, STATUS_SECONDS_Y + 5
    jb .Lstatus_upload
    mov rdi, r12
    mov eax, DESKTOP_PRESENT_CALL
    int 0x80
.Lstatus_publish_done:
    ret

.Lstatus_title: .asciz "Status"
.Lstatus_cross: .asciz "X"
.Lstatus_pid: .asciz "PID"
.Lstatus_secs: .asciz "Secs"
.Lstatus_limit: .asciz "999999+"

desktop_drawing_functions
.Lstatus_end:
