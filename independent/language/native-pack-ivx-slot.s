.intel_syntax noprefix
.text

.equ PACK_PAGE_BYTES, 4096
.equ PACK_LIMIT, 16384
.equ PACK_MEMBER_LIMIT, 32
.equ PACK_HEADER_BYTES, 16
.equ PACK_RECORD_BYTES, 8
.equ PACK_PATH_LIMIT, 256
.equ PACK_DATA_PAGES, 9
.equ PACK_COMMIT_LIMIT, 512
.equ IVX1_HEADER_BYTES, 16
.equ SOURCE_PACK, 0x40004000
.equ OUTPUT_PACK, SOURCE_PACK + PACK_LIMIT
.equ INPUT_IVX, OUTPUT_PACK + PACK_LIMIT
.equ SYS_EXIT, 1
.equ SYS_READ, 13
.equ SYS_MATCH_READ_PATH, 44
.equ SYS_STREAM_BEGIN, 45
.equ SYS_STREAM_APPEND, 46
.equ SYS_STREAM_COMMIT, 47
.equ SYS_STREAM_ABORT, 48

.equ S_SOURCE_SIZE, 0
.equ S_OUTPUT_SIZE, 4
.equ S_IVX_SIZE, 8
.equ S_DIR_END, 12
.equ S_SLOT_RECORD, 16
.equ S_SLOT_DATA, 20
.equ S_PREV_PATH, 24
.equ S_PREV_LEN, 28
.equ S_TARGET_LEN, 32
.equ S_PATH_LEN, 36
.equ S_TARGET_PATH, 40
.equ S_BYTES, 48

.if INPUT_IVX + PACK_PAGE_BYTES != SOURCE_PACK + PACK_DATA_PAGES * PACK_PAGE_BYTES
    .error "include pack buffers must fit in the private data pages"
.endif

image:
    .long 0x32585649, 2, image_end - image, entry - image, PACK_DATA_PAGES

# RDI source pack, RSI existing scoped destination, RDX owned IVX1 input.
entry:
    cld
    sub rsp, S_BYTES
    mov r12, rdi
    mov r13, rsi
    mov r14, rdx
    xor r15d, r15d
    test r12, r12
    jz .Lio
    test r13, r13
    jz .Lio
    test r14, r14
    jz .Lio

    # This bootstrap tool maps each allowed owned IVX1 path to one member.
    # The caller supplies both input handles through the scoped pair launch.
    mov rdi, r14
    lea rsi, [rip + notes_status]
    mov edx, offset NOTES_STATUS_BYTES
    mov eax, SYS_MATCH_READ_PATH
    int 0x80
    test rax, rax
    jz .Lstatus
    mov rdi, r14
    lea rsi, [rip + notes_overflow]
    mov edx, offset NOTES_OVERFLOW_BYTES
    mov eax, SYS_MATCH_READ_PATH
    int 0x80
    test rax, rax
    jnz .Linvalid
    lea rax, [rip + pack_overflow]
    mov edx, offset PACK_OVERFLOW_BYTES
    jmp .Lremember_path
.Lstatus:
    lea rax, [rip + pack_status]
    mov edx, offset PACK_STATUS_BYTES
.Lremember_path:
    mov [rsp + S_TARGET_PATH], rax
    mov [rsp + S_TARGET_LEN], edx

    xor ebp, ebp
.Lread_pack:
    mov rdi, r12
    mov esi, ebp
    lea edx, [SOURCE_PACK + rbp]
    mov r10d, PACK_PAGE_BYTES
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    js .Lio
    cmp rax, PACK_PAGE_BYTES
    ja .Linvalid
    add ebp, eax
    cmp eax, PACK_PAGE_BYTES
    jne .Lpack_loaded
    cmp ebp, PACK_LIMIT
    jb .Lread_pack
    mov rdi, r12
    mov esi, ebp
    call probe_eof
    jc .Linvalid
.Lpack_loaded:
    mov [rsp + S_SOURCE_SIZE], ebp

    mov rdi, r14
    xor esi, esi
    mov edx, INPUT_IVX
    mov r10d, PACK_PAGE_BYTES
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    js .Lio
    cmp rax, PACK_PAGE_BYTES
    ja .Linvalid
    cmp eax, IVX1_HEADER_BYTES
    jbe .Linvalid
    mov [rsp + S_IVX_SIZE], eax
    mov rdi, r14
    mov esi, eax
    call probe_eof
    jc .Linvalid
    cmp dword ptr [INPUT_IVX], 0x31585649
    jne .Linvalid
    cmp dword ptr [INPUT_IVX + 4], 1
    jne .Linvalid
    mov eax, [rsp + S_IVX_SIZE]
    cmp [INPUT_IVX + 8], eax
    jne .Linvalid
    mov edx, [INPUT_IVX + 12]
    cmp edx, IVX1_HEADER_BYTES
    jb .Linvalid
    cmp edx, eax
    jae .Linvalid
    add eax, [rsp + S_SOURCE_SIZE]
    cmp eax, PACK_LIMIT
    ja .Linvalid
    mov [rsp + S_OUTPUT_SIZE], eax

    # Validate canonical directory extents and paths before starting a write.
    cmp dword ptr [rsp + S_SOURCE_SIZE], PACK_HEADER_BYTES
    jb .Linvalid
    movabs rax, 0x3130434e49564e49  # INVINC01
    cmp [SOURCE_PACK], rax
    jne .Linvalid
    cmp word ptr [SOURCE_PACK + 10], 0
    jne .Linvalid
    mov eax, [rsp + S_SOURCE_SIZE]
    cmp [SOURCE_PACK + 12], eax
    jne .Linvalid
    movzx ecx, word ptr [SOURCE_PACK + 8]
    lea eax, [rcx - 1]
    cmp eax, PACK_MEMBER_LIMIT - 1
    ja .Linvalid
    lea r9d, [rcx * PACK_RECORD_BYTES + PACK_HEADER_BYTES]
    cmp r9d, [rsp + S_SOURCE_SIZE]
    jae .Linvalid
    mov [rsp + S_DIR_END], r9d
    mov dword ptr [rsp + S_SLOT_RECORD], -1
    mov dword ptr [rsp + S_PREV_LEN], 0
    mov r8d, PACK_HEADER_BYTES

.Lrecord:
    movzx eax, word ptr [SOURCE_PACK + r8]
    cmp eax, r9d
    jne .Linvalid
    movzx ecx, word ptr [SOURCE_PACK + r8 + 2]
    lea eax, [rcx - 2]
    cmp eax, PACK_PATH_LIMIT - 2
    ja .Linvalid
    mov [rsp + S_PATH_LEN], ecx
    lea edx, [r9 + rcx]
    movzx eax, word ptr [SOURCE_PACK + r8 + 4]
    cmp eax, edx
    jne .Linvalid
    movzx eax, word ptr [SOURCE_PACK + r8 + 6]
    lea r10d, [rdx + rax]
    cmp r10d, [rsp + S_SOURCE_SIZE]
    ja .Linvalid
    lea r11d, [SOURCE_PACK + r9]
    mov edi, r11d
    call validate_path
    jc .Linvalid

    mov eax, [rsp + S_PREV_LEN]
    test eax, eax
    jz .Lordered
    mov esi, [rsp + S_PREV_PATH]
    mov edi, r11d
    mov ecx, [rsp + S_PATH_LEN]
    cmp ecx, eax
    cmova ecx, eax
    repe cmpsb
    jb .Lordered
    ja .Linvalid
    cmp eax, [rsp + S_PATH_LEN]
    jae .Linvalid
.Lordered:
    mov eax, [rsp + S_PATH_LEN]
    mov [rsp + S_PREV_PATH], r11d
    mov [rsp + S_PREV_LEN], eax
    cmp eax, [rsp + S_TARGET_LEN]
    jne .Lrecord_next
    mov ecx, eax
    mov esi, r11d
    mov rdi, [rsp + S_TARGET_PATH]
    repe cmpsb
    jne .Lrecord_next
    cmp word ptr [SOURCE_PACK + r8 + 6], 0
    jne .Linvalid
    mov [rsp + S_SLOT_RECORD], r8d
    mov [rsp + S_SLOT_DATA], r10d
.Lrecord_next:
    mov r9d, r10d
    add r8d, PACK_RECORD_BYTES
    cmp r8d, [rsp + S_DIR_END]
    jb .Lrecord
    cmp r9d, [rsp + S_SOURCE_SIZE]
    jne .Linvalid
    cmp dword ptr [rsp + S_SLOT_RECORD], -1
    je .Linvalid

    # Keep directory order unchanged and shift only records after the slot.
    mov esi, SOURCE_PACK
    mov edi, OUTPUT_PACK
    mov ecx, [rsp + S_SLOT_DATA]
    rep movsb
    mov esi, INPUT_IVX
    mov ecx, [rsp + S_IVX_SIZE]
    rep movsb
    mov ecx, [rsp + S_SOURCE_SIZE]
    mov eax, [rsp + S_SLOT_DATA]
    sub ecx, eax
    lea esi, [SOURCE_PACK + rax]
    rep movsb
    mov eax, [rsp + S_OUTPUT_SIZE]
    mov [OUTPUT_PACK + 12], eax
    mov eax, [rsp + S_IVX_SIZE]
    mov ebx, [rsp + S_SLOT_RECORD]
    mov [OUTPUT_PACK + rbx + 6], ax
.Lshift:
    add ebx, PACK_RECORD_BYTES
    cmp ebx, [rsp + S_DIR_END]
    jae .Lpublish
    add [OUTPUT_PACK + rbx], ax
    add [OUTPUT_PACK + rbx + 4], ax
    jmp .Lshift

.Lpublish:
    mov rdi, r13
    mov esi, [rsp + S_OUTPUT_SIZE]
    mov rdx, r12
    mov eax, SYS_STREAM_BEGIN
    int 0x80
    test rax, rax
    jle .Lio
    mov r15, rax
    xor ebp, ebp
.Lappend:
    mov ebx, [rsp + S_OUTPUT_SIZE]
    sub ebx, ebp
    jz .Lcommit_start
    mov eax, PACK_PAGE_BYTES
    cmp ebx, eax
    cmova ebx, eax
    mov rdi, r15
    lea esi, [OUTPUT_PACK + rbp]
    mov edx, ebx
    mov r10d, ebp
    mov eax, SYS_STREAM_APPEND
    int 0x80
    cmp rax, rbx
    jne .Lio
    add ebp, ebx
    jmp .Lappend
.Lcommit_start:
    mov ebx, PACK_COMMIT_LIMIT
.Lcommit:
    mov rdi, r15
    mov eax, SYS_STREAM_COMMIT
    int 0x80
    test rax, rax
    jz .Lsuccess
    cmp rax, 1
    jne .Lio
    dec ebx
    jnz .Lcommit
    jmp .Lio

probe_eof:
    mov edx, OUTPUT_PACK
    mov r10d, 1
    mov eax, SYS_READ
    int 0x80
    test rax, rax
    jnz .Lbad_eof
    clc
    ret
.Lbad_eof:
    stc
    ret

# RDI path, ECX bytes; only the fixed private source buffer is read.
validate_path:
    push rbx
    cmp byte ptr [rdi], '/'
    jne .Lbad_path
    lea rdx, [rdi + rcx]
    inc rdi
    mov rbx, rdi
    mov esi, 8
.Lpath_next:
    cmp rdi, rdx
    je .Lcomponent
    mov al, [rdi]
    cmp al, '/'
    je .Lcomponent
    cmp al, '!'
    jb .Lbad_path
    cmp al, '~'
    ja .Lbad_path
    cmp al, 34
    je .Lbad_path
    cmp al, 92
    je .Lbad_path
    inc rdi
    jmp .Lpath_next
.Lcomponent:
    mov rax, rdi
    sub rax, rbx
    dec rax
    cmp rax, 30
    ja .Lbad_path
    test eax, eax
    jnz .Ldouble_dot
    cmp byte ptr [rbx], '.'
    je .Lbad_path
    jmp .Lcomponent_ok
.Ldouble_dot:
    cmp eax, 1
    jne .Lcomponent_ok
    cmp word ptr [rbx], 0x2e2e
    je .Lbad_path
.Lcomponent_ok:
    cmp rdi, rdx
    je .Lpath_done
    dec esi
    jz .Lbad_path
    inc rdi
    mov rbx, rdi
    jmp .Lpath_next
.Lpath_done:
    clc
    pop rbx
    ret
.Lbad_path:
    stc
    pop rbx
    ret

.Linvalid:
    mov edi, 1
    jmp .Lexit
.Lio:
    test r15, r15
    jz .Lio_status
    mov rdi, r15
    mov eax, SYS_STREAM_ABORT
    int 0x80
.Lio_status:
    mov edi, 2
    jmp .Lexit
.Lsuccess:
    xor edi, edi
.Lexit:
    mov eax, SYS_EXIT
    int 0x80
    ud2

notes_status: .ascii "/notes/status.ivx"
notes_status_end:
notes_overflow: .ascii "/notes/overflow.ivx"
notes_overflow_end:
pack_status: .ascii "/status.ivx"
pack_status_end:
pack_overflow: .ascii "/overflow.ivx"
pack_overflow_end:
image_end:
.equ NOTES_STATUS_BYTES, notes_status_end - notes_status
.equ NOTES_OVERFLOW_BYTES, notes_overflow_end - notes_overflow
.equ PACK_STATUS_BYTES, pack_status_end - pack_status
.equ PACK_OVERFLOW_BYTES, pack_overflow_end - pack_overflow
