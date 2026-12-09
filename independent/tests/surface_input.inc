.equ SURFACE_INPUT_FIXTURE_READY, 1
.equ SURFACE_INPUT_FIXTURE_FIRST, 2
.equ SURFACE_INPUT_FIXTURE_OUTSIDE, 3
.equ SURFACE_INPUT_FIXTURE_REAPED, 4
.equ SURFACE_INPUT_FIXTURE_RELEASED, 5
.equ SURFACE_INPUT_FIXTURE_MOVED, 6
.equ SURFACE_INPUT_FIXTURE_DRAG_RELEASED, 7
.equ SURFACE_INPUT_FIXTURE_WAIT, 3000

surface_input_fixture_run:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    call surface_scene_init
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    jne .Lsurface_input_start
    cmp byte ptr [rbx + KBD_READY], 1
    jne .Lsurface_input_start
    call console_pointer_init
    jc .Lsurface_input_run_failed
.Lsurface_input_start:
    lea rdi, [rip + .Lsurface_input_fixture_init]
    lea rsi, [rip + .Lsurface_input_fixture_init_end]
    sub rsi, rdi
    mov r8d, IMAGE_SURFACE_INPUT_INIT
    call tasks_run
    jc .Lsurface_input_run_failed
    call console_pointer_restore
    lea rsi, [rip + .Lsurface_input_success]
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    je .Lsurface_input_report
    lea rsi, [rip + .Lsurface_input_headless]
.Lsurface_input_report:
    call serial_string
    clc
    pop rbx
    ret
.Lsurface_input_run_failed:
    stc
    pop rbx
    ret

# Native fixture reporting. The UART readiness probe is nonblocking so the
# PIT keeps advancing while the host drives the PS/2 device through QMP.
surface_input_fixture_sync:
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_SURFACE_INPUT_PEER
    jne .Lsurface_input_sync_init
    cmp rdi, SURFACE_INPUT_FIXTURE_READY
    jne .Lsurface_input_sync_denied
    lea rsi, [rip + .Lsurface_input_ready]
    jmp .Lsurface_input_sync_print
.Lsurface_input_sync_init:
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_SURFACE_INPUT_INIT
    jne .Lsurface_input_sync_denied
    test rdi, rdi
    jz .Lsurface_input_sync_uart
    cmp rdi, SURFACE_INPUT_FIXTURE_FIRST
    je .Lsurface_input_sync_first
    cmp rdi, SURFACE_INPUT_FIXTURE_MOVED
    je .Lsurface_input_sync_moved
    cmp rdi, SURFACE_INPUT_FIXTURE_DRAG_RELEASED
    je .Lsurface_input_sync_drag_released
    cmp qword ptr [rbx + SURFACE_INPUT_FOCUS], 0
    jne .Lsurface_input_sync_denied
    cmp dword ptr [rbx + SURFACE_INPUT_COUNT], 0
    jne .Lsurface_input_sync_denied
    lea rsi, [rip + .Lsurface_input_outside]
    cmp rdi, SURFACE_INPUT_FIXTURE_OUTSIDE
    je .Lsurface_input_sync_print
    lea rsi, [rip + .Lsurface_input_reaped]
    cmp rdi, SURFACE_INPUT_FIXTURE_REAPED
    je .Lsurface_input_sync_print
    lea rsi, [rip + .Lsurface_input_released]
    cmp rdi, SURFACE_INPUT_FIXTURE_RELEASED
    jne .Lsurface_input_sync_denied
    jmp .Lsurface_input_sync_print
.Lsurface_input_sync_first:
    lea rsi, [rip + .Lsurface_input_first]
    jmp .Lsurface_input_sync_print
.Lsurface_input_sync_moved:
    lea rsi, [rip + .Lsurface_input_moved]
    jmp .Lsurface_input_sync_print
.Lsurface_input_sync_drag_released:
    lea rsi, [rip + .Lsurface_input_drag_released]
.Lsurface_input_sync_print:
    sub rsp, 8
    call serial_string
    add rsp, 8
    xor eax, eax
    ret
.Lsurface_input_sync_uart:
    # UART COM1 is above the 8-bit immediate I/O address range.
    mov dx, 0x3fd
    in al, dx
    test al, 1
    jz .Lsurface_input_sync_no_byte
    mov dx, 0x3f8
    in al, dx
    movzx eax, al
    ret
.Lsurface_input_sync_no_byte:
    xor eax, eax
    ret
.Lsurface_input_sync_denied:
    mov rax, -13
    ret

.macro surface_input_expect number, value
    mov eax, \number
    int 0x80
    cmp rax, \value
    je .Lsurface_input_expect_ok\@
    mov edi, 1
    mov eax, 1
    int 0x80
    ud2
.Lsurface_input_expect_ok\@:
.endm

# Poll the owned handle in R15. Wait only for the requested event bit.
# The fixture cooperatively sleeps so host interaction cannot hit the CPU watchdog.
.macro surface_input_wait bit
    mov r11d, SURFACE_INPUT_FIXTURE_WAIT
.Lsurface_input_wait_next\@:
    mov rdi, r15
    mov eax, SURFACE_INPUT_SYSCALL
    int 0x80
    test rax, rax
    js .Lsurface_input_wait_error\@
    bt rax, \bit
    jc .Lsurface_input_wait_ok\@
    mov edi, 1
    mov eax, 8
    int 0x80
    dec r11d
    jnz .Lsurface_input_wait_next\@
.Lsurface_input_wait_error\@:
    mov edi, 2
    mov eax, 1
    int 0x80
    ud2
.Lsurface_input_wait_ok\@:
.endm

.macro surface_input_phase phase
    mov edi, \phase
    surface_input_expect SURFACE_TEST_SYNC_SYSCALL, 0
.endm

.Lsurface_input_fixture_init:
    mov edi, 32
    mov esi, 32
    mov eax, SURFACE_CREATE_SYSCALL
    int 0x80
    cmp rax, -19
    je .Lsurface_input_check_headless
    cmp rax, 1
    jne .Lsurface_input_init_bad
    mov r15, rax
    mov rdi, r15
    surface_input_expect SURFACE_INPUT_SYSCALL, 0
    mov rdi, r15
    mov esi, 1
    mov edx, 2
    mov r10d, 1
    lea r8, [rip + .Lsurface_input_init_color]
    surface_input_expect SURFACE_UPLOAD_SYSCALL, 0
    mov rdi, r15
    surface_input_expect SURFACE_PRESENT_SYSCALL, 0

    mov edi, 4
    surface_input_expect SERVICE_SPAWN, SERVICE_VOLUME_PID
    surface_input_wait SURFACE_INPUT_PRESS
    cmp eax, 0x00020001
    jne .Lsurface_input_init_bad
    bt rax, 32
    jnc .Lsurface_input_init_bad
    mov edi, 2
    surface_input_expect SURFACE_INPUT_SYSCALL, -13
    surface_input_wait SURFACE_INPUT_RELEASE
    cmp eax, 0x00020001
    jne .Lsurface_input_init_bad
    bt rax, 32
    jc .Lsurface_input_init_bad
    surface_input_phase SURFACE_INPUT_FIXTURE_FIRST
    surface_input_wait SURFACE_INPUT_MOTION
    cmp eax, 0x00020002
    jne .Lsurface_input_init_bad
    bt rax, 32
    jc .Lsurface_input_init_bad
    surface_input_phase SURFACE_INPUT_FIXTURE_MOVED

    surface_input_wait SURFACE_INPUT_PRESS
    cmp eax, 0x00020002
    jne .Lsurface_input_init_bad
    mov r11d, SURFACE_INPUT_FIXTURE_WAIT
.Lsurface_input_wait_drag_release:
    mov rdi, r15
    mov eax, SURFACE_INPUT_SYSCALL
    int 0x80
    test rax, rax
    jnz .Lsurface_input_check_drag_release
    mov edi, 1
    mov eax, 8
    int 0x80
    dec r11d
    jnz .Lsurface_input_wait_drag_release
    jmp .Lsurface_input_init_bad
.Lsurface_input_check_drag_release:
    cmp eax, 0x0002001f  # x=48 is outside. Report local x=31 to the press owner.
    jne .Lsurface_input_init_bad
    shr rax, 32
    cmp eax, (1 << (SURFACE_INPUT_RELEASE - 32)) | (1 << (SURFACE_INPUT_VALID - 32))
    jne .Lsurface_input_init_bad
    surface_input_phase SURFACE_INPUT_FIXTURE_DRAG_RELEASED

    mov r11d, SURFACE_INPUT_FIXTURE_WAIT
.Lsurface_input_wait_host:
    xor edi, edi
    mov eax, SURFACE_TEST_SYNC_SYSCALL
    int 0x80
    cmp eax, 'g'
    je .Lsurface_input_outside_check
    mov edi, 1
    mov eax, 8
    int 0x80
    dec r11d
    jnz .Lsurface_input_wait_host
    jmp .Lsurface_input_init_bad
.Lsurface_input_outside_check:
    mov rdi, r15
    surface_input_expect SURFACE_INPUT_SYSCALL, 0
    surface_input_phase SURFACE_INPUT_FIXTURE_OUTSIDE

    mov edi, SERVICE_VOLUME_PID
    surface_input_expect SERVICE_WAIT, 270
    mov edi, 2
    surface_input_expect SURFACE_INPUT_SYSCALL, -13
    surface_input_phase SURFACE_INPUT_FIXTURE_REAPED
    surface_input_wait SURFACE_INPUT_PRESS
    cmp eax, 0x00020001
    jne .Lsurface_input_init_bad
    mov rdi, r15
    surface_input_expect SURFACE_RELEASE_SYSCALL, 0
    mov rdi, r15
    surface_input_expect SURFACE_INPUT_SYSCALL, -13
    mov edi, 1
    mov esi, 1
    surface_input_expect SURFACE_CREATE_SYSCALL, 3
    mov edi, 3
    surface_input_expect SURFACE_PRESENT_SYSCALL, 0
    mov edi, 3
    surface_input_expect SURFACE_INPUT_SYSCALL, 0
    surface_input_phase SURFACE_INPUT_FIXTURE_RELEASED
    jmp .Lsurface_input_init_ok
.Lsurface_input_check_headless:
    mov edi, 1
    surface_input_expect SURFACE_INPUT_SYSCALL, -19
.Lsurface_input_init_ok:
    xor edi, edi
    jmp .Lsurface_input_init_exit
.Lsurface_input_init_bad:
    mov edi, 3
.Lsurface_input_init_exit:
    mov eax, 1
    int 0x80
    ud2
.Lsurface_input_init_color:
    .long 0x00ed412a
.Lsurface_input_fixture_init_end:

surface_input_fixture_peer:
    mov edi, 32
    mov esi, 32
    surface_input_expect SURFACE_CREATE_SYSCALL, 2
    mov r15, rax
    mov edi, 1
    surface_input_expect SURFACE_INPUT_SYSCALL, -13
    mov rdi, r15
    mov esi, 15
    mov edx, 15
    mov r10d, 1
    lea r8, [rip + .Lsurface_input_peer_color]
    surface_input_expect SURFACE_UPLOAD_SYSCALL, 0
    mov rdi, r15
    surface_input_expect SURFACE_PRESENT_SYSCALL, 0
    surface_input_phase SURFACE_INPUT_FIXTURE_READY
    surface_input_wait SURFACE_INPUT_PRESS
    cmp eax, 0x000f000f
    jne .Lsurface_input_peer_bad
    bt rax, 32
    jnc .Lsurface_input_peer_bad
    mov edi, 1
    surface_input_expect SURFACE_INPUT_SYSCALL, -13
    surface_input_wait SURFACE_INPUT_RELEASE
    cmp eax, 0x000f000f
    jne .Lsurface_input_peer_bad
    movabs rax, MMIO_VIRTUAL_BASE
    mov dword ptr [rax], 0  # Fault and release the focused edge surface.
.Lsurface_input_peer_bad:
    mov edi, 4
    mov eax, 1
    int 0x80
    ud2
.Lsurface_input_peer_color:
    .long 0x0040d6a9
surface_input_fixture_peer_end:

.Lsurface_input_ready: .asciz "INV surface input: two owners ready\r\n"
.Lsurface_input_first: .asciz "INV surface input: init received its click\r\n"
.Lsurface_input_moved: .asciz "INV surface input: focused owner received local motion\r\n"
.Lsurface_input_drag_released: .asciz "INV surface input: outside release matched the press owner\r\n"
.Lsurface_input_outside: .asciz "INV surface input: outside click cleared focus\r\n"
.Lsurface_input_reaped: .asciz "INV surface input: focused peer reaped\r\n"
.Lsurface_input_released: .asciz "INV surface input: focused handle released\r\n"
.Lsurface_input_success: .asciz "INV surface input: owner delivery and focus cleanup checked\r\n"
.Lsurface_input_headless: .asciz "INV surface input: headless input denied\r\n"
.purgem surface_input_expect
.purgem surface_input_wait
.purgem surface_input_phase
