.equ SURFACE_TEST_SPAWN_PEER, 4
.equ SURFACE_TEST_DISPLAYED, 1
.equ SURFACE_TEST_REAPED, 2

# Run after the ordinary boot checks, so the display scene is opt-in.
surface_fixture_run:
    push rbx
    mov rbx, [r12 + CTX_WORKSPACE]
    call surface_scene_init
    lea rdi, [rip + surface_fixture_init]
    lea rsi, [rip + surface_fixture_init_end]
    sub rsi, rdi
    mov r8d, IMAGE_SURFACE_INIT
    call tasks_run
    jc .Lsurface_fixture_return
    lea rsi, [rip + surface_fixture_ready]
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    je .Lsurface_fixture_report
    lea rsi, [rip + surface_fixture_headless]
.Lsurface_fixture_report:
    call serial_string
    clc
.Lsurface_fixture_return:
    pop rbx
    ret

# A test-only barrier keeps the scene stable until QMP has sampled it.
surface_fixture_sync:
    cmp edi, SURFACE_TEST_DISPLAYED
    jne .Lsurface_sync_reaped
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_SURFACE_PEER
    jne .Lsurface_sync_denied
    lea rsi, [rip + surface_fixture_displayed]
    jmp .Lsurface_sync_enter
.Lsurface_sync_reaped:
    cmp edi, SURFACE_TEST_REAPED
    jne .Lsurface_sync_denied
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_SURFACE_INIT
    jne .Lsurface_sync_denied
    lea rsi, [rip + surface_fixture_reaped]
.Lsurface_sync_enter:
    sub rsp, 8
    call serial_string
    add rsp, 8
.Lsurface_sync_wait:
    mov dx, 0x3fd
    in al, dx
    test al, 1
    jz .Lsurface_sync_pause
    mov dx, 0x3f8
    in al, dx
    cmp al, 'g'
    je .Lsurface_sync_complete
.Lsurface_sync_pause:
    pause
    jmp .Lsurface_sync_wait
.Lsurface_sync_complete:
    xor eax, eax
    ret
.Lsurface_sync_denied:
    mov rax, -13
    ret

.macro surface_expect number, result
    mov eax, \number
    int 0x80
    cmp rax, \result
    je .Lsurface_expect_ok\@
    mov edi, 1
    mov eax, 1
    int 0x80
    ud2
.Lsurface_expect_ok\@:
.endm

surface_fixture_init:
    mov edi, 32
    mov esi, 32
    mov eax, SURFACE_CREATE_SYSCALL
    int 0x80
    cmp rax, -19
    je .Lsurface_fixture_exit
    cmp rax, 1
    jne .Lsurface_fixture_failed
    mov r15, rax

    xor edi, edi
    mov esi, 32
    surface_expect SURFACE_CREATE_SYSCALL, -22
    mov edi, 32
    mov esi, 33
    surface_expect SURFACE_CREATE_SYSCALL, -22
    mov edi, 1
    mov esi, 1
    surface_expect SURFACE_CREATE_SYSCALL, -17

    mov rdi, r15
    mov esi, 1
    mov edx, 2
    mov r10d, 2
    lea r8, [rip + .Lsurface_fixture_init_row]
    surface_expect SURFACE_UPLOAD_SYSCALL, 0
    mov rdi, r15
    surface_expect SURFACE_PRESENT_SYSCALL, 0

    # An upload alone does not present these pixels.
    mov rdi, r15
    mov esi, 8
    mov edx, 3
    mov r10d, 1
    lea r8, [rip + .Lsurface_fixture_init_row]
    surface_expect SURFACE_UPLOAD_SYSCALL, 0

    mov edi, SURFACE_TEST_SPAWN_PEER
    surface_expect SERVICE_SPAWN, SERVICE_VOLUME_PID
    mov edi, SERVICE_VOLUME_PID
    surface_expect SERVICE_WAIT, 270

    mov edi, 2
    surface_expect SURFACE_PRESENT_SYSCALL, -13
    mov edi, 2
    surface_expect SURFACE_RELEASE_SYSCALL, -13
    mov edi, SURFACE_TEST_REAPED
    surface_expect SURFACE_TEST_SYNC_SYSCALL, 0

    mov rdi, r15
    surface_expect SURFACE_RELEASE_SYSCALL, 0
    mov edi, 1
    mov esi, 1
    surface_expect SURFACE_CREATE_SYSCALL, 3
    mov rdi, r15
    surface_expect SURFACE_RELEASE_SYSCALL, -13
    mov edi, 3
    surface_expect SURFACE_PRESENT_SYSCALL, 0
    # The normal exit path must release the newly presented surface as well.
.Lsurface_fixture_exit:
    xor edi, edi
    jmp .Lsurface_fixture_finish
.Lsurface_fixture_failed:
    mov edi, 1
.Lsurface_fixture_finish:
    mov eax, 1
    int 0x80
    ud2
.Lsurface_fixture_init_row:
    .long 0x00ed412a, 0xa528a4ec
surface_fixture_init_end:

surface_fixture_peer:
    mov edi, 32
    mov esi, 32
    surface_expect SURFACE_CREATE_SYSCALL, 2
    mov r15, rax
    # Handle 1 was issued to init. Knowing its value supplies no rights.
    mov edi, 1
    mov esi, 1
    mov edx, 2
    mov r10d, 1
    lea r8, [rip + .Lsurface_fixture_peer_row]
    surface_expect SURFACE_UPLOAD_SYSCALL, -13
    mov edi, 1
    surface_expect SURFACE_PRESENT_SYSCALL, -13
    mov edi, 1
    surface_expect SURFACE_RELEASE_SYSCALL, -13

    mov rdi, r15
    mov esi, 31
    xor edx, edx
    mov r10d, 2
    lea r8, [rip + .Lsurface_fixture_peer_row]
    surface_expect SURFACE_UPLOAD_SYSCALL, -22
    mov rdi, r15
    xor esi, esi
    mov edx, 32
    mov r10d, 1
    surface_expect SURFACE_UPLOAD_SYSCALL, -22
    mov rdi, r15
    xor esi, esi
    xor edx, edx
    mov r10d, 1
    mov r8d, VM_USER_CODE + PAGE_SIZE - 2
    surface_expect SURFACE_UPLOAD_SYSCALL, -14

    mov rdi, r15
    xor esi, esi
    xor edx, edx
    mov r10d, 2
    lea r8, [rip + .Lsurface_fixture_peer_row]
    surface_expect SURFACE_UPLOAD_SYSCALL, 0
    mov rdi, r15
    mov esi, 15
    mov edx, 15
    mov r10d, 2
    lea r8, [rip + .Lsurface_fixture_peer_edge]
    surface_expect SURFACE_UPLOAD_SYSCALL, 0
    mov rdi, r15
    surface_expect SURFACE_PRESENT_SYSCALL, 0
    mov edi, SURFACE_TEST_DISPLAYED
    surface_expect SURFACE_TEST_SYNC_SYSCALL, 0

    # User-mode writes to the GOP aperture still fault.
    movabs rax, MMIO_VIRTUAL_BASE
    mov dword ptr [rax], 0
    mov edi, 1
    mov eax, 1
    int 0x80
    ud2
.Lsurface_fixture_peer_row:
    .long 0x0040d6a9, 0x00f2ae32
.Lsurface_fixture_peer_edge:
    .long 0x00e168d5, 0x001117ff
surface_fixture_peer_end:
.purgem surface_expect

surface_fixture_displayed: .asciz "INV surfaces: two owners presented\r\n"
surface_fixture_reaped: .asciz "INV surfaces: child fault and release observed\r\n"
surface_fixture_ready: .asciz "INV surfaces: ownership and cleanup checked\r\n"
surface_fixture_headless: .asciz "INV surfaces: headless request denied\r\n"
