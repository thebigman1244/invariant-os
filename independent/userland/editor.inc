.equ EDITOR_EXIT, 1
.equ EDITOR_SLEEP, 8
.equ EDITOR_READ, 13
.equ EDITOR_REPLACE, 17
.equ EDITOR_PUTCHAR, 20
.equ EDITOR_GETCHAR, 21
.equ EDITOR_REPLACE_SLICES, 43

.equ EDITOR_DOCUMENT_PAGES, 4
.equ EDITOR_DOCUMENT_BYTES, EDITOR_DOCUMENT_PAGES * PAGE_SIZE
.equ EDITOR_COMMAND_OVERHEAD, 8
.equ EDITOR_COMMAND_BYTES, PAGE_SIZE + EDITOR_COMMAND_OVERHEAD
.equ EDITOR_UNDO_OFFSET, EDITOR_DOCUMENT_BYTES
.equ EDITOR_COMMAND_OFFSET, EDITOR_UNDO_OFFSET + EDITOR_DOCUMENT_BYTES
.equ EDITOR_UNDO_LENGTH_OFFSET, EDITOR_COMMAND_OFFSET + EDITOR_COMMAND_BYTES
.equ EDITOR_SLICES_OFFSET, EDITOR_UNDO_LENGTH_OFFSET + 8
.equ EDITOR_SLICES_END, EDITOR_SLICES_OFFSET + EDITOR_DOCUMENT_PAGES * 16
.if EDITOR_SLICES_OFFSET / PAGE_SIZE != (EDITOR_SLICES_END - 1) / PAGE_SIZE
.error "editor replacement descriptors cross a page"
.endif
.if EDITOR_SLICES_END > TASK_EDITOR_DATA_PAGES * PAGE_SIZE
.error "editor buffers exceed the private data mapping"
.endif

# RDI and RSI are owned read and optional replace handles. RDX is the
# mounted format's maximum editable size. Four document and four undo pages
# precede the two command pages. R14 holds the current length, R12 the write
# handle, R11 the limit, and R15 the private base.
editor_start:
    cld
    mov r15d, VM_USER_DATA
    mov r11, rdx
    cmp r11, VOLUME_SECTOR_BYTES
    je .Leditor_read
    cmp r11, PAGE_SIZE
    je .Leditor_read
    cmp r11, EDITOR_DOCUMENT_BYTES
    jne .Leditor_read_error
.Leditor_read:
    mov qword ptr [r15 + EDITOR_UNDO_LENGTH_OFFSET], -1
    mov r12, rsi
    mov r13, rdi
    mov ebx, 1  # Ignore the LF if the shell entered on CR.
    xor r14d, r14d
.Leditor_read_page:
    mov r10, r11
    sub r10, r14
    mov eax, PAGE_SIZE
    cmp r10, rax
    cmova r10, rax
    mov rdi, r13
    mov rsi, r14
    lea rdx, [r15 + r14]
    mov eax, EDITOR_READ
    int 0x80
    cmp rax, r10
    ja .Leditor_read_error
    add r14, rax
    cmp rax, r10
    jb .Leditor_read_complete
    cmp r14, r11
    jb .Leditor_read_page

    # A full buffer alone does not prove EOF.
    mov eax, EDITOR_READ
    mov rdi, r13
    mov rsi, r14
    lea rdx, [r15 + EDITOR_SLICES_OFFSET]
    mov r10d, 1
    int 0x80
    test rax, rax
    js .Leditor_read_error
    jnz .Leditor_read_too_large
.Leditor_read_complete:
    xor ecx, ecx
.Leditor_validate:
    cmp rcx, r14
    jae .Leditor_start_prompt
    mov al, [r15 + rcx]
    inc rcx
    cmp al, 10
    je .Leditor_validate
    cmp al, 13
    jne .Leditor_validate_printable
    cmp rcx, r14
    jae .Leditor_binary
    cmp byte ptr [r15 + rcx], 10
    je .Leditor_validate
    jmp .Leditor_binary
.Leditor_validate_printable:
    cmp al, 9
    je .Leditor_validate
    cmp al, 32
    jb .Leditor_binary
    cmp al, 126
    jbe .Leditor_validate
    jmp .Leditor_binary
.Leditor_start_prompt:
    lea rsi, [rip + editor_banner]
    test r12, r12
    jnz .Leditor_show_banner
    lea rsi, [rip + editor_banner_readonly]
.Leditor_show_banner:
    call editor_puts
    lea rsi, [rip + editor_help]
    call editor_puts
.Leditor_prompt:
    xor r13d, r13d
    xor ebp, ebp
    lea rsi, [rip + editor_prompt]
    call editor_puts
.Leditor_input:
    mov eax, EDITOR_GETCHAR
    int 0x80
    test eax, eax
    js .Leditor_terminal_error
    jnz .Leditor_character
    mov eax, EDITOR_SLEEP
    mov edi, 1
    int 0x80
    jmp .Leditor_input
.Leditor_character:
    test ebx, ebx
    jz .Leditor_classify
    xor ebx, ebx
    cmp al, 10
    je .Leditor_input
.Leditor_classify:
    cmp al, 13
    je .Leditor_return
    cmp al, 10
    je .Leditor_submit
    cmp al, 8
    je .Leditor_backspace
    cmp al, 127
    je .Leditor_backspace
    cmp al, 9
    je .Leditor_store_character
    cmp al, 32
    jb .Leditor_input
    cmp al, 126
    ja .Leditor_input
.Leditor_store_character:
    mov ecx, EDITOR_COMMAND_BYTES
    mov edx, VOLUME_SECTOR_BYTES + EDITOR_COMMAND_OVERHEAD
    cmp r11, VOLUME_SECTOR_BYTES
    cmove ecx, edx
    cmp r13d, ecx
    jae .Leditor_overflow
    mov [r15 + r13 + EDITOR_COMMAND_OFFSET], al
    inc r13d
    movzx edi, al
    call editor_put_text_byte
    jmp .Leditor_input
.Leditor_overflow:
    mov ebp, 1
    jmp .Leditor_input
.Leditor_backspace:
    test ebp, ebp
    jnz .Leditor_input
    test r13d, r13d
    jz .Leditor_input
    dec r13d
    lea rsi, [rip + editor_erase]
    cmp byte ptr [r15 + r13 + EDITOR_COMMAND_OFFSET], 9
    jne .Leditor_echo_erase
    lea rsi, [rip + editor_erase_tab]
.Leditor_echo_erase:
    call editor_puts
    jmp .Leditor_input
.Leditor_return:
    mov ebx, 1
.Leditor_submit:
    lea rsi, [rip + editor_newline]
    call editor_puts
    test ebp, ebp
    jnz .Leditor_too_long
    test r13d, r13d
    jz .Leditor_prompt
    movzx ebp, byte ptr [r15 + EDITOR_COMMAND_OFFSET]
    cmp bpl, 'a'
    je .Leditor_append
    cmp bpl, 'r'
    je .Leditor_numbered
    cmp bpl, 'd'
    je .Leditor_numbered
    cmp r13d, 1
    jne .Leditor_bad_command
    cmp bpl, 'p'
    je .Leditor_print
    cmp bpl, 'w'
    je .Leditor_save
    cmp bpl, 'u'
    je .Leditor_undo
    cmp bpl, 'q'
    je .Leditor_cancel
    cmp bpl, '?'
    je .Leditor_show_help
    jmp .Leditor_bad_command

# A terminated line is appended, inserting a separator if the old final
# line was unterminated. Existing bytes and whitespace are kept verbatim.
.Leditor_append:
    xor ecx, ecx
    cmp r13d, 1
    je .Leditor_append_size
    cmp byte ptr [r15 + EDITOR_COMMAND_OFFSET + 1], ' '
    jne .Leditor_bad_command
    lea rcx, [r13 - 2]
.Leditor_append_size:
    test r12, r12
    jz .Leditor_readonly
    lea r10, [r14 + rcx + 1]
    lea rdi, [r15 + r14]
    test r14, r14
    jz .Leditor_append_capacity
    cmp byte ptr [rdi - 1], 10
    je .Leditor_append_capacity
    inc r10
.Leditor_append_capacity:
    cmp r10, r11
    ja .Leditor_file_full
    call editor_remember
    lea rax, [r14 + rcx + 1]
    cmp rax, r10
    je .Leditor_append_copy
    mov byte ptr [rdi], 10
    inc rdi
.Leditor_append_copy:
    lea rsi, [r15 + EDITOR_COMMAND_OFFSET + 2]
    rep movsb
    mov byte ptr [rdi], 10
    mov r14, r10
    jmp .Leditor_prompt

# Parse a one-based line number. Replacement consumes one separator and
# preserves all remaining bytes as text. A bare replacement clears its line.
.Leditor_numbered:
    cmp r13d, 3
    jb .Leditor_bad_command
    cmp byte ptr [r15 + EDITOR_COMMAND_OFFSET + 1], ' '
    jne .Leditor_bad_command
    lea r8, [r15 + EDITOR_COMMAND_OFFSET + 2]
    lea r9, [r13 - 2]
    xor ecx, ecx
.Leditor_skip_number_spaces:
    cmp byte ptr [r8], ' '
    jne .Leditor_parse_number
    inc r8
    dec r9
    jnz .Leditor_skip_number_spaces
    jmp .Leditor_bad_command
.Leditor_parse_number:
    movzx eax, byte ptr [r8]
    cmp al, ' '
    je .Leditor_number_end
    sub eax, '0'
    cmp eax, 9
    ja .Leditor_bad_command
    imul ecx, ecx, 10
    add ecx, eax
    cmp ecx, r11d
    ja .Leditor_missing_line
    inc r8
    dec r9
    jnz .Leditor_parse_number
.Leditor_number_end:
    test ecx, ecx
    jz .Leditor_bad_command
    test r9, r9
    jz .Leditor_find_line
    cmp bpl, 'd'
    je .Leditor_bad_command
    inc r8
    dec r9
.Leditor_find_line:
    test r12, r12
    jz .Leditor_readonly
    xor edi, edi
.Leditor_find_start:
    cmp rdi, r14
    jae .Leditor_missing_line
    dec ecx
    jz .Leditor_find_end
.Leditor_next_line:
    inc rdi
    cmp byte ptr [r15 + rdi - 1], 10
    je .Leditor_find_start
    cmp rdi, r14
    jb .Leditor_next_line
    jmp .Leditor_missing_line
.Leditor_find_end:
    mov rdx, rdi
.Leditor_scan_end:
    cmp rdx, r14
    jae .Leditor_apply_line
    cmp byte ptr [r15 + rdx], 10
    je .Leditor_line_terminator
    inc rdx
    jmp .Leditor_scan_end
.Leditor_line_terminator:
    cmp bpl, 'd'
    jne .Leditor_keep_terminator
    inc rdx
    jmp .Leditor_apply_line
.Leditor_keep_terminator:
    cmp rdx, rdi
    je .Leditor_apply_line
    cmp byte ptr [r15 + rdx - 1], 13
    jne .Leditor_apply_line
    dec rdx
.Leditor_apply_line:
    # RDI is the replaced range's start, RDX its exclusive end.
    lea r10, [rdi + r9]
    add r10, r14
    sub r10, rdx
    cmp r10, r11
    ja .Leditor_file_full
    call editor_remember

    # Move the suffix away from the edit before copying replacement text.
    # Expansion copies backward; deletion and contraction copy forward.
    lea rbp, [r15 + rdi]
    lea rdi, [rbp + r9]
    lea rsi, [r15 + rdx]
    mov rcx, r14
    sub rcx, rdx
    jz .Leditor_copy_replacement
    cmp rdi, rsi
    je .Leditor_copy_replacement
    jb .Leditor_move_forward
.Leditor_move_backward:
    mov al, [rsi + rcx - 1]
    mov [rdi + rcx - 1], al
    dec rcx
    jnz .Leditor_move_backward
    jmp .Leditor_copy_replacement
.Leditor_move_forward:
    rep movsb
.Leditor_copy_replacement:
    mov rdi, rbp
    mov rsi, r8
    mov rcx, r9
    rep movsb
    mov r14, r10
    jmp .Leditor_prompt

.Leditor_undo:
    test r12, r12
    jz .Leditor_readonly
    mov rcx, [r15 + EDITOR_UNDO_LENGTH_OFFSET]
    lea rsi, [rip + editor_no_undo]
    test rcx, rcx
    js .Leditor_report
    mov qword ptr [r15 + EDITOR_UNDO_LENGTH_OFFSET], -1
    mov r14, rcx
    mov rdi, r15
    lea rsi, [r15 + EDITOR_UNDO_OFFSET]
    rep movsb
    lea rsi, [rip + editor_undone]
    jmp .Leditor_report

.Leditor_print:
    test r14, r14
    jz .Leditor_empty_buffer
    xor r8d, r8d
    mov r9d, 1
.Leditor_print_line:
    mov eax, r9d
    call editor_print_number
    lea rsi, [rip + editor_number_space]
    call editor_puts
.Leditor_print_byte:
    cmp r8, r14
    jae .Leditor_print_newline
    movzx edi, byte ptr [r15 + r8]
    inc r8
    cmp edi, 13
    je .Leditor_print_byte
    cmp edi, 10
    je .Leditor_print_newline
    call editor_put_text_byte
    jmp .Leditor_print_byte
.Leditor_print_newline:
    lea rsi, [rip + editor_newline]
    call editor_puts
    inc r9d
    cmp r8, r14
    jb .Leditor_print_line
    jmp .Leditor_prompt

.Leditor_save:
    test r12, r12
    jz .Leditor_readonly
    mov rdi, r12
    mov rsi, r15
    mov rdx, r14
    mov eax, EDITOR_REPLACE
    cmp rdx, PAGE_SIZE
    jbe .Leditor_save_commit

    # The document starts on a page boundary, and this array occupies
    # one command page. Each slice may include at most one document page.
    lea rsi, [r15 + EDITOR_SLICES_OFFSET]
    mov r9, rsi
    mov r10, r15
    mov r8, r14
    xor edx, edx
.Leditor_save_slice:
    mov ecx, PAGE_SIZE
    cmp r8, rcx
    cmovb rcx, r8
    mov [r9], r10
    mov [r9 + 8], rcx
    add r9, 16
    inc edx
    add r10, PAGE_SIZE
    sub r8, rcx
    jnz .Leditor_save_slice
    mov eax, EDITOR_REPLACE_SLICES
.Leditor_save_commit:
    int 0x80
    cmp rax, r14
    je .Leditor_save_confirmed
    test r14, r14
    jnz .Leditor_save_error
    cmp rax, -22
    je .Leditor_empty_save
    jmp .Leditor_save_error
.Leditor_save_confirmed:
    lea rsi, [rip + editor_saved]
    jmp .Leditor_finish
.Leditor_cancel:
    lea rsi, [rip + editor_canceled]
.Leditor_finish:
    call editor_puts
    xor edi, edi
    jmp .Leditor_exit
.Leditor_read_error:
    lea rsi, [rip + editor_read_error]
    jmp .Leditor_start_error
.Leditor_read_too_large:
    call editor_size_message
    jmp .Leditor_start_error
.Leditor_binary:
    lea rsi, [rip + editor_binary]
.Leditor_start_error:
    call editor_puts
.Leditor_terminal_error:
    mov edi, 1
.Leditor_exit:
    mov eax, EDITOR_EXIT
    int 0x80
    ud2

.Leditor_too_long:
    lea rsi, [rip + editor_too_long]
    jmp .Leditor_report
.Leditor_bad_command:
    lea rsi, [rip + editor_bad_command]
    jmp .Leditor_report
.Leditor_missing_line:
    lea rsi, [rip + editor_missing_line]
    jmp .Leditor_report
.Leditor_file_full:
    call editor_size_message
    jmp .Leditor_report
.Leditor_empty_buffer:
    lea rsi, [rip + editor_empty_buffer]
    jmp .Leditor_report
.Leditor_empty_save:
    lea rsi, [rip + editor_empty_save]
    jmp .Leditor_report
.Leditor_save_error:
    lea rsi, [rip + editor_save_error]
    jmp .Leditor_report
.Leditor_readonly:
    lea rsi, [rip + editor_readonly]
    jmp .Leditor_report
.Leditor_show_help:
    lea rsi, [rip + editor_help]
.Leditor_report:
    call editor_puts
    jmp .Leditor_prompt

editor_size_message:
    lea rsi, [rip + editor_large_file_full]
    cmp r11, EDITOR_DOCUMENT_BYTES
    je .Leditor_size_message_ready
    lea rsi, [rip + editor_file_full]
    cmp r11, PAGE_SIZE
    je .Leditor_size_message_ready
    lea rsi, [rip + editor_flat_file_full]
.Leditor_size_message_ready:
    ret

# Tabs remain literal bytes in the document and command buffers. Display
# them as four spaces on both the serial terminal and the framebuffer.
editor_put_text_byte:
    cmp edi, 9
    jne .Leditor_put_text_single
    lea rsi, [rip + editor_tab]
    jmp editor_puts
.Leditor_put_text_single:
    mov eax, EDITOR_PUTCHAR
    int 0x80
    ret

# Record the preceding document only once a valid edit is ready to apply.
editor_remember:
    push rdi
    push rsi
    push rcx
    mov [r15 + EDITOR_UNDO_LENGTH_OFFSET], r14
    lea rdi, [r15 + EDITOR_UNDO_OFFSET]
    mov rsi, r15
    mov rcx, r14
    rep movsb
    pop rcx
    pop rsi
    pop rdi
    ret

# EAX is a positive line number, at most one per file byte.
editor_print_number:
    mov esi, 10
    xor ecx, ecx
.Leditor_push_digit:
    xor edx, edx
    div esi
    add edx, '0'
    push rdx
    inc ecx
    test eax, eax
    jnz .Leditor_push_digit
.Leditor_emit_digit:
    pop rdi
    mov eax, EDITOR_PUTCHAR
    int 0x80
    dec ecx
    jnz .Leditor_emit_digit
    ret

editor_puts:
    movzx edi, byte ptr [rsi]
    test edi, edi
    jz .Leditor_puts_end
    mov eax, EDITOR_PUTCHAR
    int 0x80
    inc rsi
    jmp editor_puts
.Leditor_puts_end:
    ret

editor_banner: .asciz "Text editor\r\n"
editor_banner_readonly: .asciz "Text editor (read-only)\r\n"
editor_prompt: .asciz "edit> "
editor_help: .asciz "p  a [text]  r <line> [text]  d <line>\r\nu undo   w save and close   q cancel   ? help\r\n"
editor_number_space: .asciz "  "
editor_newline: .asciz "\r\n"
editor_erase: .asciz "\b \b"
editor_erase_tab: .asciz "\b \b\b \b\b \b\b \b"
editor_tab: .asciz "    "
editor_no_undo: .asciz "Nothing to undo\r\n"
editor_undone: .asciz "Undone\r\n"
editor_saved: .asciz "Saved\r\n"
editor_canceled: .asciz "Canceled\r\n"
editor_read_error: .asciz "Cannot read file\r\n"
editor_binary: .asciz "Not an ASCII text file\r\n"
editor_too_long: .asciz "Input too long\r\n"
editor_bad_command: .asciz "Invalid command. Enter ? for help.\r\n"
editor_missing_line: .asciz "No such line\r\n"
editor_file_full: .asciz "File exceeds 4096 bytes\r\n"
editor_large_file_full: .asciz "File exceeds 16384 bytes\r\n"
editor_flat_file_full: .asciz "File exceeds 512 bytes\r\n"
editor_empty_buffer: .asciz "Empty buffer\r\n"
editor_empty_save: .asciz "Cannot save an empty file\r\n"
editor_save_error: .asciz "Save failed. Buffer kept.\r\n"
editor_readonly: .asciz "Read-only file\r\n"
editor_end:
