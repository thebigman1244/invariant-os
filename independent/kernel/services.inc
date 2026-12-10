.equ SERVICE_SPAWN, 4
.equ SERVICE_WAIT, 5
.equ ROOT_READ_SYSCALL, 9
.equ ROOT_OPEN_SYSCALL, 10
.equ ROOT_CLOSE_SYSCALL, 11
.equ ROOT_OPEN_PATH_SYSCALL, 12
.equ ROOT_BULK_READ_SYSCALL, 13
.equ ROOT_READ_DIR_SYSCALL, 14
.equ ROOT_LAUNCH_SYSCALL, 15
.equ ROOT_OPEN_WRITE_SYSCALL, 16
.equ ROOT_REPLACE_SYSCALL, 17
.equ ROOT_CREATE_STATE_SYSCALL, 18
.equ KEYBOARD_POLL_SYSCALL, 19
.equ MOUSE_POLL_SYSCALL, 29
.equ CONSOLE_PUTCHAR_SYSCALL, 20
.equ CONSOLE_GETCHAR_SYSCALL, 21
.equ CONSOLE_VOLUME_INFO_SYSCALL, 22
.equ CONSOLE_EDIT_SYSCALL, 23
.equ ROOT_RENAME_STATE_SYSCALL, 24
.equ ROOT_REMOVE_STATE_SYSCALL, 25
.equ ROOT_READ_TYPED_DIR_SYSCALL, 26
.equ ROOT_MKDIR_SYSCALL, 27
.equ ROOT_TOUCH_NOTE_SYSCALL, 28
.equ ROOT_COPY_NOTE_SYSCALL, 30
.equ ROOT_SELECT_WRITE_DIRECTORY_SYSCALL, 35
.equ SURFACE_CREATE_SYSCALL, 31
.equ SURFACE_UPLOAD_SYSCALL, 32
.equ SURFACE_PRESENT_SYSCALL, 33
.equ SURFACE_RELEASE_SYSCALL, 34
.equ SURFACE_INPUT_SYSCALL, 37
.equ DESKTOP_UPTIME_SYSCALL, 38
.equ CONSOLE_LAUNCH_SOURCE_SYSCALL, 39
.equ CONSOLE_LAUNCH_OUTPUT_SYSCALL, 40
.equ CONSOLE_LAUNCH_PAIR_SYSCALL, 41
.equ ROOT_REPLACE_PAIR_SYSCALL, 42
.equ ROOT_REPLACE_SLICES_SYSCALL, 43
.equ ROOT_MATCH_READ_PATH_SYSCALL, 44
.equ ROOT_V6_BEGIN_SYSCALL, 45
.equ ROOT_V6_APPEND_SYSCALL, 46
.equ ROOT_V6_COMMIT_SYSCALL, 47
.equ ROOT_V6_ABORT_SYSCALL, 48
.equ SURFACE_TEST_SYNC_SYSCALL, 0x7ff0
.equ SERVICE_RECEIVER_PID, 2
.equ SERVICE_SENDER_PID, 3
.equ SERVICE_FAULT_PID, 4
.equ SERVICE_BAD_CALL, -38
.equ SERVICE_DENIED, -13
.equ SERVICE_NO_CHILD, -10
.equ SERVICE_NOT_FOUND, -2

# Init can launch and join the built-in services and one volume program.
task_service_dispatch:
    cmp rax, SERVICE_SPAWN
    je .Lservice_spawn
    cmp rax, SERVICE_WAIT
    je .Lservice_wait
    cmp rax, ROOT_READ_SYSCALL
    je vfs_read_byte
    cmp rax, ROOT_OPEN_SYSCALL
    je vfs_open_root
    cmp rax, ROOT_CLOSE_SYSCALL
    je vfs_close
    cmp rax, ROOT_OPEN_PATH_SYSCALL
    je vfs_open_path
    cmp rax, ROOT_BULK_READ_SYSCALL
    je vfs_read_bulk
    cmp rax, ROOT_READ_DIR_SYSCALL
    je vfs_read_dir
    cmp rax, ROOT_LAUNCH_SYSCALL
    je .Lservice_launch_volume
    cmp rax, ROOT_OPEN_WRITE_SYSCALL
    je vfs_open_write
    cmp rax, ROOT_REPLACE_SYSCALL
    je vfs_replace_file
    cmp rax, ROOT_REPLACE_PAIR_SYSCALL
    je vfs_replace_pair
    cmp rax, ROOT_REPLACE_SLICES_SYSCALL
    je vfs_replace_slices
    cmp rax, ROOT_MATCH_READ_PATH_SYSCALL
    je vfs_match_read_path
.if !INVARIANT_INSTALLED_DISK
    cmp rax, ROOT_V6_BEGIN_SYSCALL
    je v6_tx_begin
    cmp rax, ROOT_V6_APPEND_SYSCALL
    je v6_tx_append
    cmp rax, ROOT_V6_COMMIT_SYSCALL
    je v6_tx_commit
    cmp rax, ROOT_V6_ABORT_SYSCALL
    je v6_tx_abort
.endif
    cmp rax, ROOT_CREATE_STATE_SYSCALL
    je vfs_create_state
    cmp rax, ROOT_RENAME_STATE_SYSCALL
    je vfs_rename_state
    cmp rax, ROOT_REMOVE_STATE_SYSCALL
    je vfs_remove_state
    cmp rax, ROOT_READ_TYPED_DIR_SYSCALL
    je vfs_read_typed_dir
    cmp rax, ROOT_MKDIR_SYSCALL
    je vfs_mkdir
    cmp rax, ROOT_TOUCH_NOTE_SYSCALL
    je vfs_touch_note
    cmp rax, ROOT_COPY_NOTE_SYSCALL
    je vfs_copy_note
    cmp rax, ROOT_SELECT_WRITE_DIRECTORY_SYSCALL
    je vfs_select_write_directory
.if INVARIANT_SURFACES
    cmp rax, SURFACE_CREATE_SYSCALL
    je surface_create
    cmp rax, SURFACE_UPLOAD_SYSCALL
    je surface_upload_row
    cmp rax, SURFACE_PRESENT_SYSCALL
    je surface_present
    cmp rax, SURFACE_RELEASE_SYSCALL
    je surface_release
    .if INVARIANT_SURFACE_INPUT
    cmp rax, SURFACE_INPUT_SYSCALL
    je surface_poll_input
    .endif
.endif
.if INVARIANT_TEST == 25
    cmp rax, SURFACE_TEST_SYNC_SYSCALL
    je surface_fixture_sync
.elseif INVARIANT_TEST == 31
    cmp rax, SURFACE_TEST_SYNC_SYSCALL
    je surface_input_fixture_sync
.endif
.if INVARIANT_DESKTOP
    cmp rax, DESKTOP_UPTIME_SYSCALL
    je desktop_uptime
.endif
.if INVARIANT_TEST == 30
    cmp rax, NET_EXCHANGE_SYSCALL
    je net_task_exchange
.endif
    cmp rax, KEYBOARD_POLL_SYSCALL
    je keyboard_syscall_poll
    cmp rax, MOUSE_POLL_SYSCALL
    je mouse_syscall_poll
.if INVARIANT_CONSOLE
    cmp rax, CONSOLE_PUTCHAR_SYSCALL
    je console_putchar
    cmp rax, CONSOLE_GETCHAR_SYSCALL
    je console_getchar
    cmp rax, CONSOLE_VOLUME_INFO_SYSCALL
    je console_volume_info
    cmp rax, CONSOLE_EDIT_SYSCALL
    je console_launch_editor
    cmp rax, CONSOLE_LAUNCH_SOURCE_SYSCALL
    je .Lservice_launch_source
    cmp rax, CONSOLE_LAUNCH_OUTPUT_SYSCALL
    je .Lservice_launch_output
    cmp rax, CONSOLE_LAUNCH_PAIR_SYSCALL
    je .Lservice_launch_pair
.endif
    mov rax, SERVICE_BAD_CALL
    ret
.Lservice_spawn:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lservice_denied
    cmp rdi, 1
    je .Lservice_receiver
    cmp rdi, 2
    je .Lservice_sender
    cmp rdi, 3
    je .Lservice_fault
.if INVARIANT_TEST == 25 || INVARIANT_TEST == 31
    cmp rdi, 4
    je .Lservice_surface_peer
.elseif INVARIANT_TEST == 30
    cmp rdi, NET_TASK_SPAWN
    je net_task_spawn
.endif
    mov rax, SERVICE_NOT_FOUND
    ret
.if INVARIANT_TEST == 25 || INVARIANT_TEST == 31
.Lservice_surface_peer:
    cmp byte ptr [rbx + SURFACE_SCENE_ACTIVE], 1
    jne .Lservice_denied
.if INVARIANT_TEST == 25
    lea rdi, [rip + surface_fixture_peer]
    lea rsi, [rip + surface_fixture_peer_end]
    mov r8d, IMAGE_SURFACE_PEER
.else
    lea rdi, [rip + surface_input_fixture_peer]
    lea rsi, [rip + surface_input_fixture_peer_end]
    mov r8d, IMAGE_SURFACE_INPUT_PEER
.endif
    mov edx, SERVICE_VOLUME_PID
    jmp .Lservice_launch
.endif
.Lservice_receiver:
    lea rdi, [rip + receiver_start]
    lea rsi, [rip + receiver_end]
    mov edx, SERVICE_RECEIVER_PID
    mov r8d, IMAGE_RECEIVER
    jmp .Lservice_launch
.Lservice_sender:
    lea rdi, [rip + sender_start]
    lea rsi, [rip + sender_end]
    mov edx, SERVICE_SENDER_PID
    mov r8d, IMAGE_SENDER
    jmp .Lservice_launch
.Lservice_fault:
    lea rdi, [rip + fault_service_start]
    lea rsi, [rip + fault_service_end]
    mov edx, SERVICE_FAULT_PID
    mov r8d, IMAGE_FAULT_SERVICE
.Lservice_launch:
    sub rsi, rdi
    jmp tasks_spawn

.Lservice_wait:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lservice_denied
.if INVARIANT_DESKTOP
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_DESKTOP
    jne .Lservice_wait_legacy
    cmp rdi, SERVICE_VOLUME_PID
    jb .Lservice_no_child
    jmp .Lservice_wait_find
.Lservice_wait_legacy:
.endif
    cmp rdi, SERVICE_RECEIVER_PID
    jb .Lservice_no_child
    cmp rdi, SERVICE_VOLUME_PID
    ja .Lservice_no_child
.Lservice_wait_find:
    sub rsp, 8
    call tasks_find
    add rsp, 8
    test rax, rax
    jz .Lservice_no_child
.if INVARIANT_DESKTOP
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_DESKTOP
    jne .Lservice_wait_state
    cmp dword ptr [rax + TASK_DESKTOP_SLOT], 0
    je .Lservice_no_child
.Lservice_wait_state:
.endif
    cmp qword ptr [rax + TASK_STATE], TASK_TERMINATED
    jne .Lservice_wait_running
    mov rdi, rax
    jmp tasks_collect
.Lservice_wait_running:
.if INVARIANT_DESKTOP
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_DESKTOP
    jne .Lservice_wait_block
    cmp rsi, 1
    jne .Lservice_wait_block
    mov rax, IPC_WOULD_BLOCK
    ret
.Lservice_wait_block:
.endif
    mov rdi, [rax + TASK_PID]
    mov [r13 + TASK_WAIT_PID], rdi
    mov qword ptr [r13 + TASK_STATE], TASK_BLOCKED_JOIN
    xor eax, eax
    ret

.Lservice_denied:
    mov rax, SERVICE_DENIED
    ret
.Lservice_no_child:
    mov rax, SERVICE_NO_CHILD
    ret

.if INVARIANT_CONSOLE
# RDI executable, RSI source, optional RDX output and R10 second source.
.Lservice_launch_source:
    xor edx, edx
    xor r10d, r10d
    jmp .Lservice_launch_scoped
.Lservice_launch_output:
    xor r10d, r10d
    jmp .Lservice_require_output
.Lservice_launch_pair:
    test r10, r10
    jz .Lservice_denied
    cmp r10, rdi
    je .Lservice_denied
    cmp r10, rsi
    je .Lservice_denied
    cmp r10, rdx
    je .Lservice_denied
.Lservice_require_output:
    test rdx, rdx
    jz .Lservice_denied
    cmp rdx, rdi
    je .Lservice_denied
    cmp rdx, rsi
    je .Lservice_denied
.Lservice_launch_scoped:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lservice_denied
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_CONSOLE
    jne .Lservice_denied
    cmp rdi, rsi
    je .Lservice_denied

    push rbp
    push r15
    sub rsp, 24
    mov [rsp], rdi
    mov [rsp + 8], r10
    mov r15, rdx
    mov rdi, rsi
    call vfs_find
    test rdx, rdx
    jz .Lservice_scoped_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], offset VFS_RIGHT_READ
    jne .Lservice_scoped_denied
    mov rbp, rdx
    test r15, r15
    jz .Lservice_scoped_spawn
    mov rdi, r15
    call vfs_find
    test rdx, rdx
    jz .Lservice_scoped_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], offset VFS_RIGHT_TYPED_REPLACE
    jne .Lservice_scoped_denied
    mov r15, rdx
    mov rdi, [rsp + 8]
    test rdi, rdi
    jz .Lservice_scoped_spawn
    call vfs_find
    test rdx, rdx
    jz .Lservice_scoped_denied
    cmp qword ptr [rdx + VFS_HANDLE_RIGHTS], offset VFS_RIGHT_READ
    jne .Lservice_scoped_denied
    # Distinct handles can identify the same file. Preserve both inputs.
    mov rax, [r15 + VFS_HANDLE_INDEX]
    cmp rax, [rbp + VFS_HANDLE_INDEX]
    je .Lservice_scoped_denied
    cmp rax, [rdx + VFS_HANDLE_INDEX]
    je .Lservice_scoped_denied
    mov [rsp + 8], rdx
.Lservice_scoped_spawn:
    mov rdi, [rsp]
    call .Lservice_prepare_volume
    test rax, rax
    js .Lservice_scoped_done
    mov rcx, [rdx + TASK_CONTEXT]
    mov rdi, [rbp + VFS_HANDLE_ID]
    mov [rcx + TASK_SAVE_RDI], rdi
    mov [rbp + VFS_HANDLE_OWNER], rax
    test r15, r15
    jz .Lservice_scoped_publish
    mov rdi, [r15 + VFS_HANDLE_ID]
    mov [rcx + TASK_SAVE_RSI], rdi
    mov [r15 + VFS_HANDLE_OWNER], rax
    mov rsi, [rsp + 8]
    test rsi, rsi
    jz .Lservice_scoped_publish
    mov rdi, [rsi + VFS_HANDLE_ID]
    mov [rcx + TASK_SAVE_RDX], rdi
    mov [rsi + VFS_HANDLE_OWNER], rax
.Lservice_scoped_publish:
    call tasks_publish
    jmp .Lservice_scoped_done
.Lservice_scoped_denied:
    mov rax, SERVICE_DENIED
.Lservice_scoped_done:
    add rsp, 24
    pop r15
    pop rbp
    ret
.endif

.Lservice_launch_volume:
    sub rsp, 8
    call .Lservice_prepare_volume
    lea rsp, [rsp + 8]
    test rax, rax
    js .Lservice_launch_volume_return
    jmp tasks_publish
.Lservice_launch_volume_return:
    ret

# Use one CRC-verified, supervisor-owned snapshot for admission and mapping.
.Lservice_prepare_volume:
    cmp dword ptr [r13 + TASK_ROLE], TASK_ROLE_INIT
    jne .Lservice_denied
.if INVARIANT_DESKTOP
    cmp dword ptr [r13 + TASK_IMAGE_ID], IMAGE_DESKTOP
    jne .Lservice_denied
    sub rsp, 24
    mov [rsp], rdi
    call desktop_next_app
    test rax, rax
    js .Lservice_volume_done
    mov [rsp + 8], rax
    mov [rsp + 16], ecx
    mov rdi, [rsp]
.else
    sub rsp, 8
.endif
    lea rsi, [rbx + VFS_IO_BUFFER]
    mov edx, offset VFS_IO_BYTES
    call vfs_load_handle
    test rax, rax
    js .Lservice_volume_done
    lea rdi, [rbx + VFS_IO_BUFFER]
    mov rsi, rax
.if INVARIANT_DESKTOP
    mov rdx, [rsp + 8]
.else
    mov edx, SERVICE_VOLUME_PID
.endif
    call tasks_prepare_volume
.if INVARIANT_DESKTOP
    test rax, rax
    js .Lservice_check_launch_error
    mov ecx, [rsp + 16]
    mov [rdx + TASK_DESKTOP_SLOT], ecx
    mov byte ptr [rdx + TASK_DISPLAY_GRANTED], 1
    lea rcx, [rax + 1]
    mov [rbx + TASKS_DESKTOP_NEXT_PID], rcx
    jmp .Lservice_volume_done
.Lservice_check_launch_error:
.endif
    cmp rax, LAUNCH_MALFORMED
    je .Lservice_volume_bad_image
.if INVARIANT_DENY_VOLUME_EXEC
    cmp rax, LAUNCH_DENIED
    jne .Lservice_volume_done
    lea rsi, [rip + service_denied_image_message]
    jmp .Lservice_volume_report
.else
    jmp .Lservice_volume_done
.endif
.Lservice_volume_bad_image:
    lea rsi, [rip + service_bad_image_message]
.Lservice_volume_report:
    mov [rsp], rax
    call serial_string
    mov rax, [rsp]
.Lservice_volume_done:
.if INVARIANT_DESKTOP
    add rsp, 24
.else
    add rsp, 8
.endif
    ret

service_bad_image_message: .asciz "INV kernel: rejected invalid volume executable\r\n"
.if INVARIANT_DENY_VOLUME_EXEC
service_denied_image_message: .asciz "INV launch: volume executable denied by build policy\r\n"
.endif
