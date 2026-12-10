.intel_syntax noprefix
.text

.equ B_PAGE, 4096
.equ B_LIMIT, 65536
.equ B_HEADER_SIZE, 16
.equ B_RECORD_SIZE, 8
.equ B_MEMBER_LIMIT, 5
.equ B_OBJECT_HEADER, 28
.equ B_OBJECT_V1_SYMBOLS, 16
.equ B_OBJECT_V2_SYMBOLS, 28
.equ B_IVKB, 0x424b5649
.equ B_IVKO, 0x4f4b5649
.equ B_BUFFER, 0x40004000
.equ B_HEADER, 0x40005000
.equ B_LEFT, B_HEADER + 64
.equ B_RIGHT, B_HEADER + 72
.equ B_DEST, B_HEADER + 80
.equ B_TOKEN, B_HEADER + 88
.equ B_LEFT_SIZE, B_HEADER + 96
.equ B_RIGHT_SIZE, B_HEADER + 100
.equ B_LEFT_START, B_HEADER + 104
.equ B_HEADER_END, B_HEADER + 108
.equ B_JOIN, B_HEADER + 112
.equ B_TOTAL, B_HEADER + 116
.equ B_COMMIT_LIMIT, 512
.equ B_DATA_PAGES, 2
.equ SYS_EXIT, 1
.equ SYS_READ, 13
.equ SYS_STREAM_BEGIN, 45
.equ SYS_STREAM_APPEND, 46
.equ SYS_STREAM_COMMIT, 47
.equ SYS_STREAM_ABORT, 48

image:
    .long 0x32585649, 2, image_end - image, entry - image, B_DATA_PAGES

entry:
    cld
    test rdi, rdi
    jz .Lio
    test rsi, rsi
    jz .Lio
    test rdx, rdx
    jz .Lio
    mov [B_LEFT], rdi
    mov [B_DEST], rsi
    mov [B_RIGHT], rdx

    mov r12, rdi
    call bundler_measure
    mov [B_LEFT_SIZE], eax
    mov r12, [B_RIGHT]
    call bundler_measure
    mov [B_RIGHT_SIZE], eax
    mov ebx, eax
    xor esi, esi
    call bundler_object

    mov r12, [B_LEFT]
    xor esi, esi
    mov r10d, B_HEADER_SIZE
    call bundler_read_exact
    cmp dword ptr [B_BUFFER], B_IVKB
    je .Lleft_bundle
    mov ebx, [B_LEFT_SIZE]
    xor esi, esi
    call bundler_object
    mov dword ptr [B_LEFT_START], 0
    mov dword ptr [B_HEADER + 8], 2
    mov dword ptr [B_HEADER + B_HEADER_SIZE], B_HEADER_SIZE + 2 * B_RECORD_SIZE
    mov [B_HEADER + B_HEADER_SIZE + 4], ebx
    mov r13d, 1
    jmp .Lfinish_plan

.Lleft_bundle:
    cmp dword ptr [B_BUFFER + 4], 1
    jne .Linvalid
    mov eax, [B_LEFT_SIZE]
    cmp [B_BUFFER + 12], eax
    jne .Linvalid
    mov r13d, [B_BUFFER + 8]
    cmp r13d, 1
    jb .Linvalid
    cmp r13d, B_MEMBER_LIMIT
    jae .Linvalid
    lea eax, [r13 * B_RECORD_SIZE + B_HEADER_SIZE]
    cmp eax, [B_LEFT_SIZE]
    jae .Linvalid
    mov [B_LEFT_START], eax

    mov esi, B_HEADER_SIZE
    lea r10d, [r13 * B_RECORD_SIZE]
    call bundler_read_exact
    mov ecx, r10d
    mov esi, B_BUFFER
    mov edi, B_HEADER + B_HEADER_SIZE
    rep movsb

    # The old members occupy one contiguous input span. Validate every
    # extent and object header, then shift all offsets by the added record.
    mov ebp, [B_LEFT_START]
    mov r14d, B_HEADER + B_HEADER_SIZE
    mov r15d, r13d
.Lcheck_member:
    cmp [r14], ebp
    jne .Linvalid
    mov ebx, [r14 + 4]
    mov eax, [B_LEFT_SIZE]
    sub eax, ebp
    cmp ebx, eax
    ja .Linvalid
    mov esi, ebp
    call bundler_object
    add ebp, ebx
    add dword ptr [r14], B_RECORD_SIZE
    add r14d, B_RECORD_SIZE
    dec r15d
    jnz .Lcheck_member
    cmp ebp, [B_LEFT_SIZE]
    jne .Linvalid
    lea eax, [r13 + 1]
    mov [B_HEADER + 8], eax

.Lfinish_plan:
    lea edx, [r13 * B_RECORD_SIZE + B_HEADER_SIZE]
    lea ecx, [rdx + B_RECORD_SIZE]
    mov [B_HEADER_END], ecx
    mov eax, [B_LEFT_SIZE]
    sub eax, [B_LEFT_START]
    add eax, ecx
    mov [B_JOIN], eax
    mov [B_HEADER + rdx], eax
    mov ecx, [B_RIGHT_SIZE]
    mov [B_HEADER + rdx + 4], ecx
    add eax, ecx
    cmp eax, B_LIMIT
    ja .Linvalid
    mov [B_TOTAL], eax
    mov [B_HEADER + 12], eax
    mov dword ptr [B_HEADER], B_IVKB
    mov dword ptr [B_HEADER + 4], 1

    mov rdi, [B_DEST]
    mov esi, [B_TOTAL]
    mov rdx, [B_LEFT]
    mov eax, SYS_STREAM_BEGIN
    int 0x80
    test rax, rax
    jle .Lio
    mov [B_TOKEN], rax

    # Compose each output page from the new header and the two source spans
    # before appending. Only the last append can end off a sector boundary.
    xor r14d, r14d
.Lappend_page:
    mov r15d, [B_TOTAL]
    sub r15d, r14d
    mov eax, B_PAGE
    cmp r15d, eax
    cmova r15d, eax
    mov ebp, r14d
    mov r13d, B_BUFFER
.Lfill_page:
    mov eax, ebp
    sub eax, r14d
    cmp eax, r15d
    je .Lpublish_page
    mov ebx, r15d
    sub ebx, eax
    cmp ebp, [B_HEADER_END]
    jae .Lfill_left
    mov ecx, [B_HEADER_END]
    sub ecx, ebp
    cmp ebx, ecx
    cmova ebx, ecx
    mov ecx, ebx
    lea esi, [rbp + B_HEADER]
    mov edi, r13d
    rep movsb
    jmp .Ladvance
.Lfill_left:
    cmp ebp, [B_JOIN]
    jae .Lfill_right
    mov ecx, [B_JOIN]
    sub ecx, ebp
    cmp ebx, ecx
    cmova ebx, ecx
    mov esi, ebp
    sub esi, [B_HEADER_END]
    add esi, [B_LEFT_START]
    mov r12, [B_LEFT]
    jmp .Lfill_read
.Lfill_right:
    mov esi, ebp
    sub esi, [B_JOIN]
    mov r12, [B_RIGHT]
.Lfill_read:
    mov rdx, r13
    mov r10d, ebx
    call bundler_read_into
    cmp rax, rbx
    jne .Lio
.Ladvance:
    add ebp, ebx
    add r13d, ebx
    jmp .Lfill_page
.Lpublish_page:
    mov rdi, [B_TOKEN]
    mov esi, B_BUFFER
    mov edx, r15d
    mov r10d, r14d
    mov eax, SYS_STREAM_APPEND
    int 0x80
    cmp rax, r15
    jne .Lio
    add r14d, r15d
    cmp r14d, [B_TOTAL]
    jb .Lappend_page

    mov ebx, B_COMMIT_LIMIT
.Lcommit:
    mov rdi, [B_TOKEN]
    mov eax, SYS_STREAM_COMMIT
    int 0x80
    test rax, rax
    jz .Lsuccess
    cmp rax, 1
    jne .Lio
    dec ebx
    jnz .Lcommit
    jmp .Lio

# R12 input handle. Measure its exact extent without retaining its bytes.
bundler_measure:
    xor ebx, ebx
.Lmeasure:
    mov esi, ebx
    mov r10d, B_PAGE
    call bundler_read
    test rax, rax
    js .Lio
    cmp rax, B_PAGE
    ja .Linvalid
    add ebx, eax
    cmp ebx, B_LIMIT
    ja .Linvalid
    cmp eax, B_PAGE
    je .Lmeasure
    mov eax, ebx
    ret

# R12 input handle, ESI starting offset, EBX measured or bounded extent.
# Validate the envelope. Symbol names and relocations are interpreted only
# by the linker.
bundler_object:
    cmp ebx, B_OBJECT_HEADER
    jbe .Linvalid
    mov r10d, B_OBJECT_HEADER
    call bundler_read_exact
    cmp dword ptr [B_BUFFER], B_IVKO
    jne .Linvalid
    mov r11d, B_OBJECT_V1_SYMBOLS
    mov eax, [B_BUFFER + 4]
    cmp eax, 1
    je .Lobject_version_ready
    cmp eax, 2
    jne .Linvalid
    mov r11d, B_OBJECT_V2_SYMBOLS
.Lobject_version_ready:
    cmp dword ptr [B_BUFFER + 12], -1
    jne .Linvalid
    mov ecx, ebx
    sub ecx, B_OBJECT_HEADER
    mov eax, [B_BUFFER + 8]
    test eax, eax
    jz .Linvalid
    cmp eax, ecx
    ja .Linvalid
    sub ecx, eax
    mov eax, [B_BUFFER + 16]
    mov edx, [B_BUFFER + 20]
    cmp eax, r11d
    ja .Linvalid
    cmp edx, r11d
    ja .Linvalid
    lea esi, [rax + rdx]
    cmp esi, r11d
    ja .Linvalid
    imul eax, eax, 6
    lea eax, [rax + rdx * 2]
    mov edx, [B_BUFFER + 24]
    cmp edx, 256
    ja .Linvalid
    lea eax, [rax + rdx * 8]
    cmp eax, ecx
    ja .Linvalid
    ret

bundler_read_exact:
    call bundler_read
    test rax, rax
    js .Lio
    cmp rax, r10
    jne .Linvalid
    ret

bundler_read:
    mov edx, B_BUFFER
bundler_read_into:
    mov rdi, r12
    mov eax, SYS_READ
    int 0x80
    ret

.Lsuccess:
    xor edi, edi
    jmp .Lexit
.Linvalid:
    mov edi, 1
    jmp .Lexit
.Lio:
    mov rdi, [B_TOKEN]
    test rdi, rdi
    jz .Lio_status
    mov eax, SYS_STREAM_ABORT
    int 0x80
.Lio_status:
    mov edi, 2
.Lexit:
    mov eax, SYS_EXIT
    int 0x80
    ud2
image_end:
