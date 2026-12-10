.equ CONSOLE_EXIT, 1
.equ CONSOLE_SLEEP, 8
.equ CONSOLE_WAIT, 5
.equ CONSOLE_CLOSE, 11
.equ CONSOLE_OPEN, 12
.equ CONSOLE_BULK, 13
.equ CONSOLE_DIRECTORY, 14
.equ CONSOLE_LAUNCH, 15
.equ CONSOLE_OPEN_WRITE, 16
.equ CONSOLE_REPLACE, 17
.equ CONSOLE_CREATE_STATE, 18
.equ CONSOLE_PUTCHAR, 20
.equ CONSOLE_GETCHAR, 21
.equ CONSOLE_VOLUME_INFO, 22
.equ CONSOLE_EDIT, 23
.equ CONSOLE_RENAME, 24
.equ CONSOLE_REMOVE, 25
.equ CONSOLE_LIST_PATH, 26
.equ CONSOLE_MKDIR, 27
.equ CONSOLE_TOUCH, 28
.equ CONSOLE_COPY_TYPED, 30
.equ CONSOLE_GRANT_DIRECTORY, 35
.equ CONSOLE_LAUNCH_SOURCE, 39
.equ CONSOLE_LAUNCH_OUTPUT, 40
.equ CONSOLE_LAUNCH_PAIR, 41

.equ CONSOLE_PATH_CAPACITY, 256
.equ CONSOLE_LINE_CAPACITY, 4 * CONSOLE_PATH_CAPACITY + 32
.equ CONSOLE_FILE_CAPACITY, 512
.equ CONSOLE_FILE_BUFFER, CONSOLE_LINE_CAPACITY
.equ CONSOLE_SCOPE_BUFFER, CONSOLE_FILE_BUFFER + CONSOLE_FILE_CAPACITY
.equ CONSOLE_STACK_BYTES, CONSOLE_SCOPE_BUFFER + CONSOLE_PATH_CAPACITY + 8

# Native init runs this console only in the explicit console boot profile.
# R15 is its private scratch buffer, R14 the current line length, R13 the
# pending CRLF state and RBP marks input exceeding the line capacity.
console_start:
    sub rsp, CONSOLE_STACK_BYTES
    mov r15, rsp
    mov dword ptr [r15 + CONSOLE_SCOPE_BUFFER], 0x746f6e2f  # /not
    mov dword ptr [r15 + CONSOLE_SCOPE_BUFFER + 4], 0x00007365  # es and NUL
    xor r13d, r13d

.Lconsole_prompt:
    xor r14d, r14d
    xor ebp, ebp
    lea rsi, [rip + console_prompt]
    call console_puts

.Lconsole_read:
    mov eax, CONSOLE_GETCHAR
    int 0x80
    test eax, eax
    jg .Lconsole_character
    mov eax, CONSOLE_SLEEP
    mov edi, 1
    int 0x80
    jmp .Lconsole_read

.Lconsole_character:
    test r13d, r13d
    jz .Lconsole_classify
    xor r13d, r13d
    cmp al, 10
    je .Lconsole_read
.Lconsole_classify:
    cmp al, 13
    je .Lconsole_return
    cmp al, 10
    je .Lconsole_submit
    cmp al, 8
    je .Lconsole_erase
    cmp al, 127
    je .Lconsole_erase
    cmp al, 32
    jb .Lconsole_read
    cmp al, 126
    ja .Lconsole_read
    cmp r14d, CONSOLE_LINE_CAPACITY
    jae .Lconsole_overflow
    mov [r15 + r14], al
    inc r14d
    movzx edi, al
    mov eax, CONSOLE_PUTCHAR
    int 0x80
    jmp .Lconsole_read

.Lconsole_overflow:
    mov ebp, 1
    jmp .Lconsole_read

.Lconsole_erase:
    test ebp, ebp
    jnz .Lconsole_read
    test r14d, r14d
    jz .Lconsole_read
    dec r14d
    lea rsi, [rip + console_erase]
    call console_puts
    jmp .Lconsole_read

.Lconsole_return:
    mov r13d, 1
.Lconsole_submit:
    lea rsi, [rip + console_newline]
    call console_puts
    test ebp, ebp
    jnz .Lconsole_line_too_long
    test r14d, r14d
    jz .Lconsole_prompt

    cmp r14d, 2
    jne .Lconsole_four_chars
    cmp word ptr [r15], 0x736c   # ls
    je .Lconsole_list
    jmp .Lconsole_storage_command

.Lconsole_four_chars:
    cmp r14d, 4
    jne .Lconsole_seven_chars
    cmp dword ptr [r15], 0x706c6568   # help
    je .Lconsole_help
    cmp dword ptr [r15], 0x74697865   # exit
    je .Lconsole_exit

.Lconsole_seven_chars:
    cmp r14d, 7
    jne .Lconsole_storage_command
    cmp dword ptr [r15], 0x73726576   # vers
    jne .Lconsole_storage_command
    cmp word ptr [r15 + 4], 0x6f69   # io
    jne .Lconsole_storage_command
    cmp byte ptr [r15 + 6], 'n'
    je .Lconsole_version

.Lconsole_storage_command:
    cmp r14d, 2
    jb .Lconsole_cat_prefix
    xor r12d, r12d
    cmp word ptr [r15], 0x7063   # cp
    je .Lconsole_two_names
    cmp word ptr [r15], 0x766d   # mv
    je .Lconsole_move_command
    cmp word ptr [r15], 0x6d72   # rm
    je .Lconsole_remove_command
    cmp word ptr [r15], 0x736c   # ls
    je .Lconsole_list_path_command
    cmp r14d, 4
    jb .Lconsole_cat_prefix
    cmp dword ptr [r15], 0x74696465   # edit
    jne .Lconsole_write_prefix
    mov r12d, 2
    mov ecx, 4
    jmp .Lconsole_parse_file
.Lconsole_write_prefix:
    cmp r14d, 5
    jb .Lconsole_cat_prefix
    cmp dword ptr [r15], 0x74697277   # writ
    jne .Lconsole_mkdir_prefix
    cmp byte ptr [r15 + 4], 'e'
    je .Lconsole_write_command
.Lconsole_mkdir_prefix:
    cmp dword ptr [r15], 0x63756f74   # touc
    jne .Lconsole_mkdir_match
    cmp byte ptr [r15 + 4], 'h'
    je .Lconsole_touch_command
.Lconsole_mkdir_match:
    cmp dword ptr [r15], 0x6e617267   # gran
    jne .Lconsole_mkdir_name
    cmp byte ptr [r15 + 4], 't'
    je .Lconsole_grant_command
.Lconsole_mkdir_name:
    cmp dword ptr [r15], 0x69646b6d   # mkdi
    jne .Lconsole_create_prefix
    cmp byte ptr [r15 + 4], 'r'
    je .Lconsole_mkdir_command
.Lconsole_create_prefix:
    cmp r14d, 6
    jb .Lconsole_cat_prefix
    cmp dword ptr [r15], 0x61657263   # crea
    jne .Lconsole_info_command
    cmp word ptr [r15 + 4], 0x6574   # te
    je .Lconsole_create
.Lconsole_info_command:
    cmp r14d, 6
    jne .Lconsole_cat_prefix
    cmp dword ptr [r15], 0x6e697366   # fsin
    jne .Lconsole_cat_prefix
    cmp word ptr [r15 + 4], 0x6f66   # fo
    je .Lconsole_fsinfo

.Lconsole_cat_prefix:
    cmp r14d, 3
    jb .Lconsole_unknown
    xor r12d, r12d
    cmp word ptr [r15], 0x6163   # ca
    jne .Lconsole_run_prefix
    cmp byte ptr [r15 + 2], 't'
    je .Lconsole_file_prefix
    jmp .Lconsole_unknown
.Lconsole_run_prefix:
    cmp word ptr [r15], 0x7572   # ru
    jne .Lconsole_unknown
    cmp byte ptr [r15 + 2], 'n'
    jne .Lconsole_unknown
    mov r12d, 1
.Lconsole_file_prefix:
    mov ecx, 3
.Lconsole_parse_file:
    cmp r14d, ecx
    je .Lconsole_usage
    cmp byte ptr [r15 + rcx], ' '
    jne .Lconsole_unknown

    lea rdi, [r15 + rcx + 1]
    mov rsi, r14
    sub rsi, rcx
    dec rsi
.Lconsole_cat_skip_space:
    test rsi, rsi
    jz .Lconsole_usage
    cmp byte ptr [rdi], ' '
    jne .Lconsole_cat_trim_space
    inc rdi
    dec rsi
    jmp .Lconsole_cat_skip_space
.Lconsole_cat_trim_space:
    cmp byte ptr [rdi + rsi - 1], ' '
    jne .Lconsole_file_ready
    dec rsi
    jmp .Lconsole_cat_trim_space
.Lconsole_file_ready:
    cmp r12d, 1
    je .Lconsole_run_arguments
    cmp byte ptr [rdi], '/'
    jne .Lconsole_plain_name
    cmp rsi, CONSOLE_PATH_CAPACITY
    ja .Lconsole_usage
    jmp .Lconsole_open_path
.Lconsole_plain_name:
    cmp rsi, 31
    ja .Lconsole_usage
.Lconsole_open_path:
    cmp r12d, 7
    je .Lconsole_grant_directory
    cmp r12d, 6
    je .Lconsole_touch_file
    cmp r12d, 5
    je .Lconsole_make_directory
    cmp r12d, 4
    je .Lconsole_list_path
    cmp r12d, 3
    je .Lconsole_remove_file
    cmp r12d, 2
    je .Lconsole_edit_file
    call console_cat
    jmp .Lconsole_prompt

.Lconsole_run_arguments:
    call console_run
    jmp .Lconsole_prompt

.Lconsole_edit_file:
    mov eax, CONSOLE_EDIT
    int 0x80
    lea rsi, [rip + console_write_missing]
    cmp rax, -2
    je .Lconsole_report
    lea rsi, [rip + console_edit_error]
    test rax, rax
    jle .Lconsole_report
    mov rdi, rax
    mov eax, CONSOLE_WAIT
    int 0x80
    # The editor reports its own load errors via status 1.
    cmp rax, 1
    jbe .Lconsole_prompt
    lea rsi, [rip + console_edit_stopped]
    jmp .Lconsole_report

.Lconsole_grant_command:
    mov r12d, 7
    mov ecx, 5
    jmp .Lconsole_parse_file
.Lconsole_grant_directory:
    mov eax, CONSOLE_GRANT_DIRECTORY
    int 0x80
    test rax, rax
    jnz .Lconsole_grant_error
    mov rcx, rsi
    mov rsi, rdi
    lea rdi, [r15 + CONSOLE_SCOPE_BUFFER]
    rep movsb
    mov byte ptr [rdi], 0
    jmp .Lconsole_show_scope
.Lconsole_grant_error:
    lea rsi, [rip + console_grant_not_directory]
    cmp rax, -20
    je .Lconsole_report
    jmp .Lconsole_mutation_result

.Lconsole_touch_command:
    mov r12d, 6
    mov ecx, 5
    jmp .Lconsole_parse_file
.Lconsole_touch_file:
    mov eax, CONSOLE_TOUCH
    int 0x80
    lea rsi, [rip + console_file_created]
    jmp .Lconsole_mutation_result

.Lconsole_mkdir_command:
    mov r12d, 5
    mov ecx, 5
    jmp .Lconsole_parse_file
.Lconsole_make_directory:
    mov eax, CONSOLE_MKDIR
    int 0x80
    lea rsi, [rip + console_directory_path_error]
    cmp rax, -22
    je .Lconsole_report
    lea rsi, [rip + console_parent_not_directory]
    cmp rax, -20
    je .Lconsole_report
    lea rsi, [rip + console_directory_created]
    jmp .Lconsole_mutation_result

.Lconsole_list_path_command:
    mov r12d, 4
    mov ecx, 2
    jmp .Lconsole_parse_file
.Lconsole_list_path:
    call console_list_path
    jmp .Lconsole_prompt

.Lconsole_remove_command:
    mov r12d, 3
    mov ecx, 2
    jmp .Lconsole_parse_file
.Lconsole_remove_file:
    mov eax, CONSOLE_REMOVE
    int 0x80
    lea rsi, [rip + console_removed]
    jmp .Lconsole_mutation_result

.Lconsole_move_command:
    mov r12d, 1
.Lconsole_two_names:
    cmp r14d, 2
    je .Lconsole_copy_usage
    cmp byte ptr [r15 + 2], ' '
    jne .Lconsole_unknown
    lea rdi, [r15 + 3]
    lea rdx, [r14 - 3]
.Lconsole_copy_skip_source:
    test rdx, rdx
    jz .Lconsole_copy_usage
    cmp byte ptr [rdi], ' '
    jne .Lconsole_copy_source
    inc rdi
    dec rdx
    jmp .Lconsole_copy_skip_source
.Lconsole_copy_source:
    mov r8d, 31
    cmp byte ptr [rdi], '/'
    jne .Lconsole_copy_name_start
    mov r8d, CONSOLE_PATH_CAPACITY
.Lconsole_copy_name_start:
    xor esi, esi
.Lconsole_copy_find_source_end:
    cmp rsi, rdx
    jae .Lconsole_copy_usage
    cmp byte ptr [rdi + rsi], ' '
    je .Lconsole_copy_source_ready
    inc esi
    cmp esi, r8d
    jbe .Lconsole_copy_find_source_end
    jmp .Lconsole_copy_usage
.Lconsole_copy_source_ready:
    lea rcx, [rdi + rsi]
    sub rdx, rsi
.Lconsole_copy_skip_destination:
    test rdx, rdx
    jz .Lconsole_copy_usage
    cmp byte ptr [rcx], ' '
    jne .Lconsole_copy_trim_destination
    inc rcx
    dec rdx
    jmp .Lconsole_copy_skip_destination
.Lconsole_copy_trim_destination:
    cmp byte ptr [rcx + rdx - 1], ' '
    jne .Lconsole_handle_destination
    dec rdx
    jmp .Lconsole_copy_trim_destination
.Lconsole_handle_destination:
    test r12d, r12d
    jnz .Lconsole_rename_file
    cmp byte ptr [rcx], '/'
    je .Lconsole_copy_typed
    cmp rdx, 9
    jne .Lconsole_copy_destination
    movabs r8, 0x78742e6574617473   # state.tx
    cmp [rcx], r8
    jne .Lconsole_copy_destination
    cmp byte ptr [rcx + 8], 't'
    jne .Lconsole_copy_destination
    call console_read_file
    test rax, rax
    js .Lconsole_report
    lea rdi, [r15 + CONSOLE_FILE_BUFFER]
    mov rsi, rax
    mov eax, CONSOLE_CREATE_STATE
    int 0x80
    lea rsi, [rip + console_copied]
    test rax, rax
    jg .Lconsole_report
    lea rsi, [rip + console_state_exists]
    cmp rax, -17
    je .Lconsole_report
    lea rsi, [rip + console_volume_full]
    cmp rax, -28
    je .Lconsole_report
    lea rsi, [rip + console_copy_denied]
    cmp rax, -30
    je .Lconsole_report
    cmp rax, -13
    je .Lconsole_report
    lea rsi, [rip + console_copy_error]
    jmp .Lconsole_report
.Lconsole_copy_typed:
    cmp rdx, CONSOLE_PATH_CAPACITY
    ja .Lconsole_copy_usage
    mov r8, rcx
    mov r9, rdx
    mov eax, CONSOLE_OPEN
    int 0x80
    lea rsi, [rip + console_open_error]
    test rax, rax
    js .Lconsole_report
    mov rdi, rax
    mov rsi, r8
    mov rdx, r9
    mov eax, CONSOLE_COPY_TYPED
    int 0x80
    mov r8, rax
    mov eax, CONSOLE_CLOSE
    int 0x80
    mov rax, r8
    test rax, rax
    js .Lconsole_typed_copy_result
    xor eax, eax
.Lconsole_typed_copy_result:
    lea rsi, [rip + console_copied]
    jmp .Lconsole_mutation_result

.Lconsole_rename_file:
    mov r8d, 31
    cmp byte ptr [rcx], '/'
    jne .Lconsole_rename_check_length
    mov r8d, CONSOLE_PATH_CAPACITY
.Lconsole_rename_check_length:
    cmp rdx, r8
    ja .Lconsole_copy_usage
    mov r10, rdx
    mov rdx, rcx
    mov eax, CONSOLE_RENAME
    int 0x80
    lea rsi, [rip + console_renamed]
.Lconsole_mutation_result:
    test rax, rax
    jz .Lconsole_report
    lea rsi, [rip + console_regular_file_expected]
    cmp rax, -21
    je .Lconsole_report
    lea rsi, [rip + console_invalid_path]
    cmp rax, -22
    je .Lconsole_report
    lea rsi, [rip + console_write_missing]
    cmp rax, -2
    je .Lconsole_report
    lea rsi, [rip + console_destination_exists]
    cmp rax, -17
    je .Lconsole_report
    lea rsi, [rip + console_write_denied]
    cmp rax, -13
    je .Lconsole_report
    cmp rax, -30
    je .Lconsole_report
    lea rsi, [rip + console_volume_full]
    cmp rax, -28
    je .Lconsole_report
    lea rsi, [rip + console_mutation_error]
    jmp .Lconsole_report
.Lconsole_copy_usage:
    lea rsi, [rip + console_copy_usage]
    test r12d, r12d
    jz .Lconsole_report
    lea rsi, [rip + console_rename_usage]
    jmp .Lconsole_report
.Lconsole_copy_destination:
    lea rsi, [rip + console_copy_destination]
    jmp .Lconsole_report

.Lconsole_write_command:
    cmp r14d, 5
    je .Lconsole_write_usage
    cmp byte ptr [r15 + 5], ' '
    jne .Lconsole_unknown
    lea rdi, [r15 + 6]
    lea rdx, [r14 - 6]
.Lconsole_skip_name_spaces:
    test rdx, rdx
    jz .Lconsole_write_usage
    cmp byte ptr [rdi], ' '
    jne .Lconsole_find_name_end
    inc rdi
    dec rdx
    jmp .Lconsole_skip_name_spaces
.Lconsole_find_name_end:
    mov ecx, 31
    cmp byte ptr [rdi], '/'
    jne .Lconsole_begin_write_name
    mov ecx, CONSOLE_PATH_CAPACITY
.Lconsole_begin_write_name:
    xor esi, esi
.Lconsole_read_name:
    cmp rsi, rdx
    jae .Lconsole_write_usage
    cmp byte ptr [rdi + rsi], ' '
    je .Lconsole_write_payload
    inc esi
    cmp esi, ecx
    jbe .Lconsole_read_name
    jmp .Lconsole_write_usage
.Lconsole_write_payload:
    # After the filename, keep all bytes following the first separator.
    lea rcx, [rdi + rsi + 1]
    sub rdx, rsi
    dec rdx
    jz .Lconsole_write_usage
    mov eax, CONSOLE_OPEN_WRITE
    int 0x80
    test rax, rax
    js .Lconsole_write_result
    mov rdi, rax
    mov rsi, rcx
    mov eax, CONSOLE_REPLACE
    int 0x80
    # A transaction normally revokes the handle. Close it after early errors too.
    mov r8, rax
    mov eax, CONSOLE_CLOSE
    int 0x80
    mov rax, r8
    jmp .Lconsole_write_result

.Lconsole_create:
    cmp r14d, 6
    je .Lconsole_create_usage
    cmp byte ptr [r15 + 6], ' '
    jne .Lconsole_unknown
    cmp r14d, 7
    je .Lconsole_create_usage
    lea rdi, [r15 + 7]
    lea rsi, [r14 - 7]
    mov eax, CONSOLE_CREATE_STATE
    int 0x80
    lea rsi, [rip + console_state_exists]
    cmp rax, -17
    je .Lconsole_report
    lea rsi, [rip + console_volume_full]
    cmp rax, -28
    je .Lconsole_report
.Lconsole_write_result:
    lea rsi, [rip + console_saved]
    test rax, rax
    jg .Lconsole_report
    lea rsi, [rip + console_write_denied]
    cmp rax, -13
    je .Lconsole_report
    cmp rax, -30
    je .Lconsole_report
    lea rsi, [rip + console_write_missing]
    cmp rax, -2
    je .Lconsole_report
    lea rsi, [rip + console_write_error]
    jmp .Lconsole_report

.Lconsole_write_usage:
    lea rsi, [rip + console_write_usage]
    jmp .Lconsole_report
.Lconsole_create_usage:
    lea rsi, [rip + console_create_usage]
    jmp .Lconsole_report
.Lconsole_fsinfo:
    mov eax, CONSOLE_VOLUME_INFO
    int 0x80
    lea rsi, [rip + console_volume_v1]
    cmp rax, 1
    je .Lconsole_report
    lea rsi, [rip + console_volume_generation_ro]
    cmp rax, 2
    je .Lconsole_report
    lea rsi, [rip + console_volume_generation_rw]
    cmp rax, 3
    je .Lconsole_report
    lea rsi, [rip + console_volume_typed_ro]
    cmp rax, 4
    je .Lconsole_report
    lea rsi, [rip + console_volume_typed_mkdir]
    cmp rax, 5
    je .Lconsole_show_typed_writes
    lea rsi, [rip + console_volume_v6_stream]
    cmp rax, 6
    je .Lconsole_show_typed_writes
    lea rsi, [rip + console_volume_missing]
    jmp .Lconsole_report

.Lconsole_show_typed_writes:
    call console_puts
.Lconsole_show_scope:
    lea rsi, [rip + console_scope_prefix]
    call console_puts
    lea rsi, [r15 + CONSOLE_SCOPE_BUFFER]
    call console_puts
    lea rsi, [rip + console_newline]
    jmp .Lconsole_report

.Lconsole_help:
    lea rsi, [rip + console_help_text]
    jmp .Lconsole_report
.Lconsole_version:
    lea rsi, [rip + console_version_text]
    jmp .Lconsole_report
.Lconsole_unknown:
    lea rsi, [rip + console_unknown_text]
    jmp .Lconsole_report
.Lconsole_usage:
    lea rdx, [rip + .Lconsole_usage_table]
    movsxd rsi, dword ptr [rdx + r12 * 4]
    add rsi, rdx
    jmp .Lconsole_report

.Lconsole_usage_table:
    .long console_usage_text - .Lconsole_usage_table
    .long console_run_usage_text - .Lconsole_usage_table
    .long console_edit_usage_text - .Lconsole_usage_table
    .long console_remove_usage - .Lconsole_usage_table
    .long console_list_path_usage - .Lconsole_usage_table
    .long console_mkdir_usage - .Lconsole_usage_table
    .long console_touch_usage - .Lconsole_usage_table
    .long console_grant_usage - .Lconsole_usage_table

.Lconsole_line_too_long:
    lea rsi, [rip + console_too_long_text]
.Lconsole_report:
    call console_puts
    jmp .Lconsole_prompt
.Lconsole_list:
    call console_list
    jmp .Lconsole_prompt
.Lconsole_exit:
    lea rsi, [rip + console_exit_text]
    call console_puts
    mov eax, CONSOLE_EXIT
    xor edi, edi
    int 0x80
    ud2

# Enumerate bounded root names through the existing init-only VFS operation.
console_list:
    push rbx
    xor ebx, ebx
.Lconsole_directory_next:
    mov eax, CONSOLE_DIRECTORY
    mov edi, ebx
    lea rsi, [r15 + CONSOLE_FILE_BUFFER]
    int 0x80
    test rax, rax
    js .Lconsole_directory_failed
    jz .Lconsole_directory_done
    call console_puts
    lea rsi, [rip + console_newline]
    call console_puts
    inc ebx
    jmp .Lconsole_directory_next
.Lconsole_directory_failed:
    lea rsi, [rip + console_directory_error]
    call console_puts
.Lconsole_directory_done:
    pop rbx
    ret

# Enumerate the selected typed directory. A slash suffix identifies a directory.
console_list_path:
    push rbx
    mov r8, rdi
    mov r9, rsi
    xor ebx, ebx
.Lconsole_path_entry:
    mov rdi, r8
    mov rsi, r9
    mov edx, ebx
    lea r10, [r15 + CONSOLE_FILE_BUFFER]
    mov eax, CONSOLE_LIST_PATH
    int 0x80
    test rax, rax
    js .Lconsole_path_error
    jz .Lconsole_path_done
    lea rsi, [r15 + CONSOLE_FILE_BUFFER]
    call console_puts
    cmp byte ptr [r15 + CONSOLE_FILE_BUFFER + 32], 1
    jne .Lconsole_path_newline
    mov edi, '/'
    mov eax, CONSOLE_PUTCHAR
    int 0x80
.Lconsole_path_newline:
    lea rsi, [rip + console_newline]
    call console_puts
    inc ebx
    jmp .Lconsole_path_entry
.Lconsole_path_error:
    lea rsi, [rip + console_list_path_error]
    call console_puts
.Lconsole_path_done:
    pop rbx
    ret

# Read one legacy file for flat-volume copy. Typed copy stays in the VFS.
console_read_file:
    push rbx
    call console_file_open
    js .Lconsole_read_file_done
    xor esi, esi
    call console_read_chunk
    call console_file_close
.Lconsole_read_file_done:
    pop rbx
    ret

# Emit supported console characters in bounded chunks.
console_cat:
    push rbx
    push r12
    call console_file_open
    js .Lconsole_cat_error
    xor r12d, r12d
.Lconsole_cat_next:
    mov rsi, r12
    call console_read_chunk
    test rax, rax
    jle .Lconsole_cat_close
    add r12, rax
    mov ecx, eax
    lea r9, [r15 + CONSOLE_FILE_BUFFER]
.Lconsole_file_byte:
    jecxz .Lconsole_cat_next
    movzx edi, byte ptr [r9]
    inc r9
    dec ecx
    cmp edi, 32
    jae .Lconsole_file_printable
    cmp edi, 10
    je .Lconsole_file_emit
    cmp edi, 13
    je .Lconsole_file_emit
    jmp .Lconsole_file_byte
.Lconsole_file_printable:
    cmp edi, 126
    ja .Lconsole_file_byte
.Lconsole_file_emit:
    mov eax, CONSOLE_PUTCHAR
    int 0x80
    jmp .Lconsole_file_byte
.Lconsole_cat_close:
    call console_file_close
    test rax, rax
    jns .Lconsole_cat_done
.Lconsole_cat_error:
    call console_puts
.Lconsole_cat_done:
    pop r12
    pop rbx
    ret

console_file_open:
    mov eax, CONSOLE_OPEN
    int 0x80
    lea rsi, [rip + console_open_error]
    mov rbx, rax
    test rax, rax
    ret

console_read_chunk:
    mov rdi, rbx
    lea rdx, [r15 + CONSOLE_FILE_BUFFER]
    mov r10d, CONSOLE_FILE_CAPACITY
    mov eax, CONSOLE_BULK
    int 0x80
    lea rsi, [rip + console_read_error]
    ret

console_file_close:
    mov r8, rax
    mov rdi, rbx
    mov eax, CONSOLE_CLOSE
    int 0x80
    mov rax, r8
    ret

# Consume one path from a trimmed nonempty span in RDI/RSI. Return the
# path in RDI/RSI and the remaining arguments in RDX/RCX, with CF on error.
console_run_path:
    xor ecx, ecx
    xor edx, edx
    xor eax, eax
.Lconsole_run_path_end:
    cmp rax, rsi
    je .Lconsole_run_path_length
    cmp byte ptr [rdi + rax], ' '
    je .Lconsole_run_path_split
    inc eax
    jmp .Lconsole_run_path_end
.Lconsole_run_path_split:
    lea rdx, [rdi + rax + 1]
    mov rcx, rsi
    sub rcx, rax
    dec rcx
.Lconsole_run_skip_space:
    cmp byte ptr [rdx], ' '
    jne .Lconsole_run_path_length
    inc rdx
    dec rcx
    jmp .Lconsole_run_skip_space
.Lconsole_run_path_length:
    mov rsi, rax
    mov eax, 31
    cmp byte ptr [rdi], '/'
    jne .Lconsole_run_check_path
    mov eax, CONSOLE_PATH_CAPACITY
.Lconsole_run_check_path:
    cmp rax, rsi
    ret

# Parse all paths before opening any handles. File grants transfer
# to the child only on success, and the console always closes its image handle.
console_run:
    push rbx
    push r12
    sub rsp, 32
    mov qword ptr [rsp + 24], 0
    call console_run_path
    jc .Lconsole_run_usage
    mov [rsp], rdi
    mov [rsp + 8], rsi
    xor r9d, r9d
    xor r11d, r11d
    test rcx, rcx
    jz .Lconsole_run_open
    mov rdi, rdx
    mov rsi, rcx
    call console_run_path
    jc .Lconsole_run_usage
    mov r8, rdi
    mov r9, rsi
    test rcx, rcx
    jz .Lconsole_run_open
    mov rdi, rdx
    mov rsi, rcx
    call console_run_path
    jc .Lconsole_run_usage
    cmp byte ptr [rdi], '/'
    jne .Lconsole_run_usage
    mov r10, rdi
    mov r11, rsi
    test rcx, rcx
    jz .Lconsole_run_open
    mov rdi, rdx
    mov rsi, rcx
    call console_run_path
    jc .Lconsole_run_usage
    test rcx, rcx
    jnz .Lconsole_run_usage
    mov [rsp + 16], rdi
    mov [rsp + 24], rsi
.Lconsole_run_open:
    mov rdi, [rsp]
    mov rsi, [rsp + 8]
    mov eax, CONSOLE_OPEN
    int 0x80
    test rax, rax
    js .Lconsole_run_failed
    mov rbx, rax
    test r9, r9
    jz .Lconsole_run_plain
    mov rdi, r8
    mov rsi, r9
    mov eax, CONSOLE_OPEN
    int 0x80
    mov r8, rax
    test rax, rax
    js .Lconsole_run_close_image
    mov r9, rax
    test r11, r11
    jz .Lconsole_run_with_source
    mov rdi, r10
    mov rsi, r11
    mov eax, CONSOLE_OPEN_WRITE
    int 0x80
    mov r8, rax
    test rax, rax
    js .Lconsole_run_close_source
    mov r12, rax
    mov rsi, [rsp + 24]
    test rsi, rsi
    jz .Lconsole_run_with_output
    mov rdi, [rsp + 16]
    mov eax, CONSOLE_OPEN
    int 0x80
    mov r8, rax
    test rax, rax
    js .Lconsole_run_close_output
    mov r10, rax
    mov rdi, rbx
    mov rsi, r9
    mov rdx, r12
    mov eax, CONSOLE_LAUNCH_PAIR
    int 0x80
    mov r8, rax
    test rax, rax
    jns .Lconsole_run_close_image
    mov rdi, r10
    mov eax, CONSOLE_CLOSE
    int 0x80
    jmp .Lconsole_run_close_output
.Lconsole_run_with_output:
    mov rdi, rbx
    mov rsi, r9
    mov rdx, r12
    mov eax, CONSOLE_LAUNCH_OUTPUT
    int 0x80
    mov r8, rax
    test rax, rax
    jns .Lconsole_run_close_image
.Lconsole_run_close_output:
    mov rdi, r12
    mov eax, CONSOLE_CLOSE
    int 0x80
    jmp .Lconsole_run_close_source
.Lconsole_run_with_source:
    mov rdi, rbx
    mov rsi, r9
    mov eax, CONSOLE_LAUNCH_SOURCE
    int 0x80
    mov r8, rax
    test rax, rax
    jns .Lconsole_run_close_image
.Lconsole_run_close_source:
    mov rdi, r9
    mov eax, CONSOLE_CLOSE
    int 0x80
    jmp .Lconsole_run_close_image
.Lconsole_run_plain:
    mov rdi, rbx
    mov eax, CONSOLE_LAUNCH
    int 0x80
    mov r8, rax
.Lconsole_run_close_image:
    mov rdi, rbx
    mov eax, CONSOLE_CLOSE
    int 0x80
    test r8, r8
    js .Lconsole_run_failed
    mov rdi, r8
    mov eax, CONSOLE_WAIT
    int 0x80
    test rax, rax
    js .Lconsole_run_failed
    mov rbx, rax
    lea rsi, [rip + console_run_status]
    call console_puts
    mov ecx, 12
.Lconsole_status_digit:
    mov rax, rbx
    shr rax, cl
    and eax, 15
    lea edi, [rax + '0']
    cmp edi, '9'
    jbe .Lconsole_status_emit
    add edi, 'a' - '9' - 1
.Lconsole_status_emit:
    mov eax, CONSOLE_PUTCHAR
    int 0x80
    sub ecx, 4
    jns .Lconsole_status_digit
    lea rsi, [rip + console_newline]
    jmp .Lconsole_finish_run
.Lconsole_run_usage:
    lea rsi, [rip + console_run_usage_text]
    jmp .Lconsole_finish_run
.Lconsole_run_failed:
    lea rsi, [rip + console_run_error]
.Lconsole_finish_run:
    call console_puts
    add rsp, 32
    pop r12
    pop rbx
    ret

# RSI points to a trusted in-image string or a validated directory name.
console_puts:
    movzx edi, byte ptr [rsi]
    test edi, edi
    jz .Lconsole_puts_done
    mov eax, CONSOLE_PUTCHAR
    int 0x80
    inc rsi
    jmp console_puts
.Lconsole_puts_done:
    ret

console_prompt: .asciz "invariant> "
console_newline: .asciz "\r\n"
console_erase: .asciz "\b \b"
console_help_text: .asciz "help version fsinfo exit  ls [/dir] cat run edit\r\ngrant /dir  mkdir touch create write cp mv rm\r\n"
console_version_text: .asciz "Invariant OS 0.2.0\r\n"
console_unknown_text: .asciz "Unknown command\r\n"
console_usage_text: .asciz "Usage: cat <name>\r\n"
console_too_long_text: .asciz "Input too long\r\n"
console_directory_error: .asciz "Cannot list volume\r\n"
console_open_error: .asciz "Cannot open file\r\n"
console_read_error: .asciz "Cannot read file\r\n"
console_edit_usage_text: .asciz "Usage: edit <name>\r\n"
console_edit_error: .asciz "Cannot open editor\r\n"
console_edit_stopped: .asciz "Editor stopped\r\n"
console_run_usage_text: .asciz "Usage: run <program> [<source> [<output> [<aux-source>]]]\r\n"
console_run_error: .asciz "Cannot run file\r\n"
console_run_status: .asciz "Exit status 0x"
console_exit_text: .asciz "Bye\r\n"
console_write_usage: .asciz "Usage: write <name> <text>\r\n"
console_create_usage: .asciz "Usage: create <text> (state.txt)\r\n"
console_saved: .asciz "Saved\r\n"
console_write_denied: .asciz "Write denied\r\n"
console_write_missing: .asciz "File not found\r\n"
console_write_error: .asciz "Cannot save file\r\n"
console_state_exists: .asciz "state.txt already exists\r\n"
console_volume_full: .asciz "Volume is full\r\n"
console_volume_typed_ro: .asciz "Typed volume (read-only)\r\n"
console_volume_v6_stream: .asciz "V6 typed volume (scoped streamed replacement)\r\n"
console_scope_prefix: .asciz "Write scope: "
console_grant_not_directory: .asciz "Expected a directory\r\n"
console_grant_usage: .asciz "Usage: grant /directory\r\n"
console_volume_typed_mkdir: .asciz "Typed volume (directory creation and scoped file writes enabled)\r\n"
console_volume_missing: .asciz "No mounted volume\r\n"
console_volume_v1: .asciz "V1 volume (read-only)\r\n"
console_volume_generation_ro: .asciz "Generation volume (read-only)\r\n"
console_volume_generation_rw: .asciz "Generation volume (writable)\r\n"
console_list_path_usage: .asciz "Usage: ls /directory\r\n"
console_list_path_error: .asciz "Cannot list directory\r\n"
console_touch_usage: .asciz "Usage: touch /path\r\n"
console_file_created: .asciz "File created\r\n"
console_mkdir_usage: .asciz "Usage: mkdir /path\r\n"
console_parent_not_directory: .asciz "Parent path is not a directory\r\n"
console_directory_created: .asciz "Directory created\r\n"
console_directory_path_error: .asciz "Invalid directory path\r\n"
console_remove_usage: .asciz "Usage: rm <path>\r\n"
console_rename_usage: .asciz "Usage: mv <source> <destination>\r\n"
console_removed: .asciz "Removed\r\n"
console_renamed: .asciz "Renamed\r\n"
console_destination_exists: .asciz "Destination already exists\r\n"
console_regular_file_expected: .asciz "Expected a regular file\r\n"
console_invalid_path: .asciz "Invalid path\r\n"
console_mutation_error: .asciz "File change could not be confirmed\r\n"
console_copy_usage: .asciz "Usage: cp <source> <destination>\r\n"
console_copy_destination: .asciz "Copy destination must be state.txt\r\n"
console_copied: .asciz "Copied\r\n"
console_copy_denied: .asciz "Copy denied\r\n"
console_copy_error: .asciz "Cannot copy file\r\n"
console_end:
