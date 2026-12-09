# Copy an entire span from the current task's two mapped user pages. Neither
# mapping is adjacent to another user page, so a valid span fits one page.
# R13: task, RSI: user address, RDI: trusted output, RDX: byte count.
# Carry is set before any bytes are copied if the span is invalid.
copy_from_user:
    test rdx, rdx
    jz .Lusercopy_valid
    mov rax, rsi
    sub rax, VM_USER_CODE
    cmp rax, PAGE_SIZE
    jae .Lusercopy_stack
    mov rsi, [r13 + TASK_CODE]
    jmp .Lusercopy_bounds
.Lusercopy_stack:
    mov rax, rsi
    sub rax, VM_USER_STACK_TOP - PAGE_SIZE
    cmp rax, PAGE_SIZE
    jae .Lusercopy_invalid
    mov rsi, [r13 + TASK_USER_STACK]
.Lusercopy_bounds:
    mov ecx, PAGE_SIZE
    sub rcx, rax
    cmp rdx, rcx
    ja .Lusercopy_invalid
    add rsi, rax
    mov rcx, rdx
    rep movsb
.Lusercopy_valid:
    clc
    ret
.Lusercopy_invalid:
    stc
    ret

# Write an entire span to the writable stack page, checking all bytes first.
# R13: task, RSI: trusted source, RDI: user output, RDX: byte count.
copy_to_user:
    test rdx, rdx
    jz .Lusercopy_valid
    mov rax, rdi
    sub rax, VM_USER_STACK_TOP - PAGE_SIZE
    cmp rax, PAGE_SIZE
    jae .Lusercopy_invalid
    mov ecx, PAGE_SIZE
    sub rcx, rax
    cmp rdx, rcx
    ja .Lusercopy_invalid
    add rax, [r13 + TASK_USER_STACK]
    mov rdi, rax
    mov rcx, rdx
    rep movsb
    clc
    ret
