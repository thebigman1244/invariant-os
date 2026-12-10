.intel_syntax noprefix
.text

.equ NC_PAGE_BYTES, 4096
.equ NC_DATA_PAGES, 3
.equ NC_SOURCE, 0x40004000
.equ NC_SOURCE_BYTES, NC_PAGE_BYTES
.equ NC_OUTPUT, NC_SOURCE + NC_PAGE_BYTES
.equ NC_OUTPUT_END, NC_OUTPUT + NC_PAGE_BYTES
.equ NC_HEADER_BYTES, 16
.equ NC_TRAP_BYTES, 14
.equ NC_BODY_END, NC_OUTPUT_END - NC_TRAP_BYTES

# The third private data page holds fixed compiler metadata.
.equ NC_METADATA, NC_OUTPUT_END
.equ NC_DEPTH, 0
.equ NC_LOCALS, 8
.equ NC_EXITED, 16
.equ NC_TRAP, 24
.equ NC_PROLOGUE, 32
.equ NC_INPUT_HANDLE, 40
.equ NC_OUTPUT_HANDLE, 48
.equ NC_TYPES, 64
.equ NC_TYPES_MAX, 64
.equ NC_LOCALS_TABLE, 128
.equ NC_LOCALS_MAX, 64

.equ NC_NEST_MAX, 12
.equ NC_I64, 1
.equ NC_BOOL, 2
.equ NC_STATUS, 3
.equ NC_STATE_BYTES, 8 + NC_TYPES_MAX
.equ NC_IF_WORKSPACE, 2 * NC_STATE_BYTES + 8
.equ NC_WHILE_WORKSPACE, NC_STATE_BYTES + 16
.if NC_LOCALS_TABLE + NC_LOCALS_MAX * 16 > NC_PAGE_BYTES
    .error "native compiler metadata exceeds one task page"
.endif
# Each nested branch adds a control frame and a parser frame.
.if NC_NEST_MAX * (NC_IF_WORKSPACE + 48) + 256 > NC_PAGE_BYTES
    .error "native compiler stack reservation exceeds one task page"
.endif

.macro nc_require word, on_error
    lea rdx, [rip + nc_text_\word]
    movzx ecx, byte ptr [rdx - 1]
    call nc_expect
    jc \on_error
.endm

nc_image:
    .long 0x32585649, 2, nc_image_end - nc_image  # This compiler is IVX2.
    .long nc_main - nc_image, NC_DATA_PAGES

nc_main:
    cld
    mov r12d, NC_METADATA
    test rdi, rdi
    jz .Lnc_io
    test rsi, rsi
    jz .Lnc_io
    mov [r12 + NC_INPUT_HANDLE], rdi
    mov [r12 + NC_OUTPUT_HANDLE], rsi
    xor esi, esi
    mov edx, NC_SOURCE
    mov r10d, NC_SOURCE_BYTES
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lnc_io
    cmp rax, NC_SOURCE_BYTES
    ja .Lnc_io
    lea r14, [rax + NC_SOURCE]
    jb .Lnc_compile

    # Confirm EOF without overwriting any of the source span.
    mov rdi, [r12 + NC_INPUT_HANDLE]
    mov esi, NC_SOURCE_BYTES
    mov edx, NC_OUTPUT
    mov r10d, 1
    mov eax, 13
    int 0x80
    test rax, rax
    js .Lnc_io
    jnz .Lnc_bad

.Lnc_compile:
    mov qword ptr [r12 + NC_DEPTH], 0
    mov qword ptr [r12 + NC_LOCALS], 0
    mov byte ptr [r12 + NC_EXITED], 0
    mov qword ptr [r12 + NC_TRAP], 0
    mov qword ptr [r12 + NC_PROLOGUE], 0
    mov r13d, NC_SOURCE
    mov r15d, NC_OUTPUT + NC_HEADER_BYTES
    call nc_preamble
    jc .Lnc_bad

    mov r13d, NC_SOURCE
    nc_require task, .Lnc_bad
    nc_require status, .Lnc_bad
    nc_require open, .Lnc_bad
    xor ecx, ecx
    call nc_parse_block
    jc .Lnc_bad
    cmp byte ptr [r12 + NC_EXITED], 1
    jne .Lnc_bad
    call nc_lex
    cmp rdi, rsi
    jne .Lnc_bad
    call nc_finish
    jc .Lnc_bad

    mov esi, NC_OUTPUT
    mov ebx, r15d
    sub ebx, esi
    mov dword ptr [rsi], 0x31585649
    mov dword ptr [rsi + 4], 1
    mov [rsi + 8], ebx
    mov dword ptr [rsi + 12], NC_HEADER_BYTES
    mov rdi, [r12 + NC_OUTPUT_HANDLE]
    mov edx, ebx
    mov eax, 17
    int 0x80
    cmp rax, rbx
    jne .Lnc_io
    xor edi, edi
    jmp .Lnc_exit
.Lnc_bad:
    mov edi, 1
    jmp .Lnc_exit
.Lnc_io:
    mov edi, 2
.Lnc_exit:
    mov eax, 1
    int 0x80
    ud2

# Carry denotes insufficient body space. Preserve the cursor and all GP
# registers except caller-saved R11.
nc_reserve:
    mov r11d, ecx
    add r11, r15
    cmp r11, NC_BODY_END
    ja .Lreserve_bad
    clc
    ret
.Lreserve_bad:
    stc
    ret

# Pre-scan for launch-handle use and potential local declarations. Skip
# names after named operations because words in that position are contextual.
nc_preamble:
    push rbx
    xor ebx, ebx
.Lpreamble_token:
    call nc_lex
    mov rax, rsi
    sub rax, rdi
    jz .Lpreamble_emit
    cmp eax, 3
    je .Lpreamble_named
    cmp eax, 10
    je .Lpreamble_input
    cmp eax, 12
    je .Lpreamble_output
    jmp .Lpreamble_token
.Lpreamble_named:
    movzx edx, word ptr [rdi]
    movzx eax, byte ptr [rdi + 2]
    shl eax, 16
    or edx, eax
    cmp edx, 0x74656c  # let
    je .Lpreamble_declaration
    cmp edx, 0x726176  # var
    je .Lpreamble_declaration
    cmp edx, 0x746567  # get
    je .Lpreamble_skip
    cmp edx, 0x746573  # set
    jne .Lpreamble_token
    jmp .Lpreamble_skip
.Lpreamble_declaration:
    or ebx, 1
.Lpreamble_skip:
    call nc_lex
    jmp .Lpreamble_token
.Lpreamble_input:
    mov rax, 0x65725f7475706e69  # input_re
    cmp [rdi], rax
    jne .Lpreamble_token
    cmp word ptr [rdi + 8], 0x6461  # ad
    jne .Lpreamble_token
    or ebx, 2
    jmp .Lpreamble_token
.Lpreamble_output:
    mov rax, 0x775f74757074756f  # output_w
    cmp [rdi], rax
    jne .Lpreamble_token
    cmp dword ptr [rdi + 8], 0x65746972  # rite
    jne .Lpreamble_token
    or ebx, 4
    jmp .Lpreamble_token

.Lpreamble_emit:
    test ebx, 2
    jz .Lpreamble_save_output
    mov word ptr [r15], 0x8949
    mov byte ptr [r15 + 2], 0xff  # mov r15, rdi
    add r15, 3
.Lpreamble_save_output:
    test ebx, 4
    jz .Lpreamble_frame
    mov word ptr [r15], 0x8949
    mov byte ptr [r15 + 2], 0xf6  # mov r14, rsi
    add r15, 3
.Lpreamble_frame:
    test ebx, 1
    jz .Lpreamble_done
    mov dword ptr [r15], 0x48e58948
    mov word ptr [r15 + 4], 0xec81
    mov dword ptr [r15 + 6], 0
    lea rax, [r15 + 6]
    mov [r12 + NC_PROLOGUE], rax
    add r15, 10
.Lpreamble_done:
    clc
    pop rbx
    ret

# RDX/ECX supplies an expected token and its length.
nc_expect:
    sub rsp, 8
    call nc_lex
    mov rax, rsi
    sub rax, rdi
    cmp rax, rcx
    jne .Lexpect_bad
    mov rsi, rdx
    repe cmpsb
    jne .Lexpect_bad
    clc
    jmp .Lexpect_done
.Lexpect_bad:
    stc
.Lexpect_done:
    lea rsp, [rsp + 8]
    ret

# Parse a block after its opening brace, through and including its close.
# ECX counts enclosing control constructs, zero for the task's top level.
nc_parse_block:
    push rbx
    mov ebx, ecx
.Lparse_next:
    call nc_lex
    mov rax, rsi
    sub rax, rdi
    jz .Lparse_bad
    cmp eax, 1
    jne .Lparse_not_close
    cmp byte ptr [rdi], '}'
    je .Lparse_ok
.Lparse_not_close:
    cmp byte ptr [r12 + NC_EXITED], 0
    jne .Lparse_bad
    cmp eax, 2
    jne .Lparse_check_while
    cmp word ptr [rdi], 0x6669  # if
    je .Lparse_if
.Lparse_check_while:
    cmp eax, 5
    jne .Lparse_emit
    cmp dword ptr [rdi], 0x6c696877  # whil
    jne .Lparse_emit
    cmp byte ptr [rdi + 4], 'e'
    je .Lparse_while
.Lparse_emit:
    xor ecx, ecx
    test ebx, ebx
    setz cl
    call nc_emit
    jc .Lparse_bad
    jmp .Lparse_next
.Lparse_if:
    cmp ebx, NC_NEST_MAX
    jae .Lparse_bad
    lea ecx, [rbx + 1]
    call nc_conditional
    jc .Lparse_bad
    jmp .Lparse_next
.Lparse_while:
    cmp ebx, NC_NEST_MAX
    jae .Lparse_bad
    lea ecx, [rbx + 1]
    call nc_loop
    jc .Lparse_bad
    jmp .Lparse_next
.Lparse_ok:
    clc
    jmp .Lparse_done
.Lparse_bad:
    stc
.Lparse_done:
    pop rbx
    ret

# For if, remove the condition, emit a false branch, and compile each arm
# from an identical incoming type stack. Require an exact type-stack join.
nc_conditional:
    push rbx
    push rbp
    sub rsp, NC_IF_WORKSPACE
    mov ebx, ecx
    call nc_pop_bool
    jc .Lconditional_bad
    mov rdi, rsp
    call nc_snapshot
    call nc_false_jump
    jc .Lconditional_bad
    mov rbp, rax

    nc_require open, .Lconditional_bad
    mov ecx, ebx
    call nc_parse_block
    jc .Lconditional_bad
    lea rdi, [rsp + NC_STATE_BYTES]
    call nc_snapshot
    nc_require else, .Lconditional_bad
    nc_require open, .Lconditional_bad

    call nc_unconditional_jump
    jc .Lconditional_bad
    mov [rsp + 2 * NC_STATE_BYTES], rax
    mov rax, rbp
    mov rdx, r15
    call nc_patch
    mov rsi, rsp
    call nc_restore_types
    mov ecx, ebx
    call nc_parse_block
    jc .Lconditional_bad
    lea rsi, [rsp + NC_STATE_BYTES]
    call nc_match_types
    jc .Lconditional_bad
    mov rax, [rsp + 2 * NC_STATE_BYTES]
    mov rdx, r15
    call nc_patch
    clc
    jmp .Lconditional_done
.Lconditional_bad:
    stc
.Lconditional_done:
    lea rsp, [rsp + NC_IF_WORKSPACE]
    pop rbp
    pop rbx
    ret

# A while condition adds exactly a bool to the incoming stack; the body
# restores the incoming stack types before the loop's backward branch.
nc_loop:
    push rbx
    push rbp
    sub rsp, NC_WHILE_WORKSPACE
    mov ebx, ecx
    mov rbp, r15
    mov rdi, rsp
    call nc_snapshot
    nc_require open, .Lloop_bad
    mov ecx, ebx
    call nc_parse_block
    jc .Lloop_bad
    call nc_pop_bool
    jc .Lloop_bad
    mov rsi, rsp
    call nc_match_types
    jc .Lloop_bad
    nc_require do, .Lloop_bad
    nc_require open, .Lloop_bad
    call nc_false_jump
    jc .Lloop_bad
    mov [rsp + NC_STATE_BYTES], rax

    mov ecx, ebx
    call nc_parse_block
    jc .Lloop_bad
    mov rsi, rsp
    call nc_match_types
    jc .Lloop_bad
    call nc_unconditional_jump
    jc .Lloop_bad
    mov rdx, rbp
    call nc_patch
    mov rax, [rsp + NC_STATE_BYTES]
    mov rdx, r15
    call nc_patch
    clc
    jmp .Lloop_done
.Lloop_bad:
    stc
.Lloop_done:
    lea rsp, [rsp + NC_WHILE_WORKSPACE]
    pop rbp
    pop rbx
    ret

nc_pop_bool:
    mov rax, [r12 + NC_DEPTH]
    test rax, rax
    jz .Lpop_bool_bad
    dec rax
    cmp byte ptr [r12 + NC_TYPES + rax], NC_BOOL
    jne .Lpop_bool_bad
    mov [r12 + NC_DEPTH], rax
    clc
    ret
.Lpop_bool_bad:
    stc
    ret

# Snapshot format is the count followed by that many type bytes.
nc_snapshot:
    mov rcx, [r12 + NC_DEPTH]
    mov [rdi], rcx
    add rdi, 8
    lea rsi, [r12 + NC_TYPES]
    rep movsb
    ret

nc_restore_types:
    mov rcx, [rsi]
    mov [r12 + NC_DEPTH], rcx
    add rsi, 8
    lea rdi, [r12 + NC_TYPES]
    rep movsb
    ret

nc_match_types:
    mov rcx, [rsi]
    cmp rcx, [r12 + NC_DEPTH]
    jne .Lmatch_types_bad
    jrcxz .Lmatch_types_ok
    add rsi, 8
    lea rdi, [r12 + NC_TYPES]
    repe cmpsb
    jne .Lmatch_types_bad
.Lmatch_types_ok:
    clc
    ret
.Lmatch_types_bad:
    stc
    ret

# Emit the hosted rel32 branch forms. Return the displacement address.
nc_false_jump:
    sub rsp, 8
    mov ecx, 10
    call nc_reserve
    jc .Ljump_done
    mov dword ptr [r15], 0xc0854858
    mov word ptr [r15 + 4], 0x840f
    mov dword ptr [r15 + 6], 0
    lea rax, [r15 + 6]
    add r15, 10
    clc
    jmp .Ljump_done
nc_unconditional_jump:
    sub rsp, 8
    mov ecx, 5
    call nc_reserve
    jc .Ljump_done
    mov byte ptr [r15], 0xe9
    mov dword ptr [r15 + 1], 0
    lea rax, [r15 + 1]
    add r15, 5
    clc
.Ljump_done:
    lea rsp, [rsp + 8]
    ret

# RAX displacement address, RDX absolute target in the output buffer.
nc_patch:
    sub rdx, rax
    sub edx, 4
    mov [rax], edx
    ret

.byte nc_text_task_end - nc_text_task
nc_text_task: .ascii "task"
nc_text_task_end:
.byte nc_text_status_end - nc_text_status
nc_text_status: .ascii "status"
nc_text_status_end:
.byte nc_text_open_end - nc_text_open
nc_text_open: .ascii "{"
nc_text_open_end:
.byte nc_text_else_end - nc_text_else
nc_text_else: .ascii "else"
nc_text_else_end:
.byte nc_text_do_end - nc_text_do
nc_text_do: .ascii "do"
nc_text_do_end:

.include "language/native-compile-lex.inc"
.include "language/native-compile-emit.inc"
nc_image_end:
