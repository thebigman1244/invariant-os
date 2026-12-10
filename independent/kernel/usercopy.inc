# Copy a complete span from the current task's code, stack, or data.
# R13: task, RSI: user address, RDI: trusted output, RDX: byte count.
# Set carry before copying if the span is invalid.
# Clobbers RAX, RCX, R11, RSI, and RDI.
copy_from_user:
    test rdx, rdx
    jz .Lusercopy_valid
    mov rax, rsi
    cmp qword ptr [r13 + TASK_CODE_SECOND], 0
    jne .Lusercopy_extended_code
    sub rax, VM_USER_CODE
    cmp rax, PAGE_SIZE
    jae .Lusercopy_stack
    mov rsi, [r13 + TASK_CODE]
    jmp .Lusercopy_bounds
.Lusercopy_extended_code:
    sub rax, VM_USER_CODE_EXT
    cmp rax, VM_USER_CODE_MAX_PAGES * PAGE_SIZE
    jae .Lusercopy_stack
    mov rcx, rax
    shr rcx, 12
    and eax, PAGE_SIZE - 1
    mov rsi, [r13 + TASK_CODE + rcx * 8]
    test rsi, rsi
    jz .Lusercopy_invalid
    jmp .Lusercopy_bounds
.Lusercopy_stack:
    mov rax, rsi
    sub rax, VM_USER_STACK_TOP - PAGE_SIZE
    cmp rax, PAGE_SIZE
    jae .Lusercopy_from_data
    mov rsi, [r13 + TASK_USER_STACK]
.Lusercopy_bounds:
    mov ecx, PAGE_SIZE
    sub rcx, rax
    cmp rdx, rcx
    ja .Lusercopy_invalid
    add rsi, rax
.Lusercopy_copy:
    mov rcx, rdx
    rep movsb
.Lusercopy_valid:
    clc
    ret
.Lusercopy_from_data:
    mov rax, rsi
    call user_data_span
    jc .Lusercopy_invalid
    mov rsi, rax
    jmp .Lusercopy_copy
.Lusercopy_invalid:
    stc
    ret

# Copy a complete span to the current task's writable stack or data.
# R13: task, RSI: trusted source, RDI: user output, RDX: byte count.
copy_to_user:
    test rdx, rdx
    jz .Lusercopy_valid
    mov rax, rdi
    sub rax, VM_USER_STACK_TOP - PAGE_SIZE
    cmp rax, PAGE_SIZE
    jae .Lusercopy_to_data
    mov ecx, PAGE_SIZE
    sub rcx, rax
    cmp rdx, rcx
    ja .Lusercopy_invalid
    add rax, [r13 + TASK_USER_STACK]
.Lusercopy_write:
    mov rdi, rax
    jmp .Lusercopy_copy
.Lusercopy_to_data:
    mov rax, rdi
    call user_data_span
    jc .Lusercopy_invalid
    jmp .Lusercopy_write

# Translate a span wholly within one owned data page. Adjacent user virtual
# pages can map disjoint physical frames, so a copy may not cross a page.
# RAX: user address, RDX: nonzero byte count. RAX: identity alias or carry.
# Uses RCX and R11 as scratch.
user_data_span:
    sub rax, VM_USER_DATA
    cmp rax, VM_USER_DATA_MAX_PAGES * PAGE_SIZE
    jae .Lusercopy_invalid
    mov rcx, rax
    shr rcx, 12
    and eax, PAGE_SIZE - 1
    mov rcx, [r13 + TASK_USER_DATA + rcx * 8]
    test rcx, rcx
    jz .Lusercopy_invalid
    mov r11d, PAGE_SIZE
    sub r11, rax
    cmp rdx, r11
    ja .Lusercopy_invalid
    add rax, rcx
    clc
    ret
