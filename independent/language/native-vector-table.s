.intel_syntax noprefix
.text

.equ VT_VECTOR_COUNT, 256
.equ VT_VECTOR_BYTES, 16
.equ VT_TABLE_BYTES, VT_VECTOR_COUNT * VT_VECTOR_BYTES
.equ VT_TIMER_VECTOR, 32
.equ VT_SYSCALL_VECTOR, 0x80
.equ VT_OUTPUT, 0x40004000
.equ VT_OBJECT_HEADER, 28
.equ VT_TABLE, VT_OUTPUT + VT_OBJECT_HEADER
.equ VT_BRIDGE, VT_TABLE + VT_TABLE_BYTES
.equ VT_PAGE, 4096
.equ VT_DATA_PAGES, 2
.equ VT_MANIFEST_BYTES, 16
.equ VT_RELOCATION_JMP32, 3
.equ VT_COMMIT_LIMIT, 512
.equ SYS_EXIT, 1
.equ SYS_READ, 13
.equ SYS_STREAM_BEGIN, 45
.equ SYS_STREAM_APPEND, 46
.equ SYS_STREAM_COMMIT, 47
.equ SYS_STREAM_ABORT, 48

image:
    .long 0x32585649, 2, image_end - image, entry - image, VT_DATA_PAGES

entry:
    cld
    mov r12, rdi
    mov r13, rsi
    xor r15d, r15d
    test r12, r12
    jz .Lio
    test r13, r13
    jz .Lio

    # The input carries the vector stride and low-32 hardware error mask.
    xor esi, esi
    mov edx, VT_OUTPUT
    mov r10d, VT_MANIFEST_BYTES
    call vt_read
    test rax, rax
    js .Lio
    cmp rax, VT_MANIFEST_BYTES
    jne .Linvalid
    cmp dword ptr [VT_OUTPUT], 0x56435649  # IVCV
    jne .Linvalid
    cmp dword ptr [VT_OUTPUT + 4], 1
    jne .Linvalid
    cmp dword ptr [VT_OUTPUT + 8], VT_VECTOR_BYTES
    jne .Linvalid
    mov r14d, [VT_OUTPUT + 12]
    mov esi, VT_MANIFEST_BYTES
    mov edx, VT_OUTPUT
    mov r10d, 1
    call vt_read
    test rax, rax
    js .Lio
    jnz .Linvalid

    mov edi, VT_OUTPUT
    lea rsi, [rip + object_header]
    mov ecx, VT_OBJECT_HEADER
    rep movsb
    xor ebx, ebx
.Lvector:
    lea ebp, [rdi + VT_VECTOR_BYTES]
    cmp ebx, 32
    jae .Lsynthetic_error
    bt r14d, ebx
    jc .Lpush_vector
.Lsynthetic_error:
    mov ax, 0x006a  # push imm8 0
    stosw
.Lpush_vector:
    # The immediate must remain positive when PUSH sign-extends it.
    cmp ebx, 128
    jae .Llarge_vector
    mov al, 0x6a
    stosb
    mov al, bl
    stosb
    jmp .Ljmp_bridge
.Llarge_vector:
    mov al, 0x68
    stosb
    mov eax, ebx
    stosd
.Ljmp_bridge:
    mov al, 0xe9
    stosb
    mov eax, VT_BRIDGE - 4
    sub eax, edi
    stosd
    mov ecx, ebp
    sub ecx, edi
    mov al, 0x90
    rep stosb
    inc ebx
    cmp ebx, VT_VECTOR_COUNT
    jb .Lvector

    lea rsi, [rip + bridge]
    mov ecx, offset VT_TRAILER_BYTES
    rep movsb
    mov ebp, edi
    sub ebp, VT_OUTPUT

    mov rdi, r13
    mov esi, ebp
    mov rdx, r12
    mov eax, SYS_STREAM_BEGIN
    int 0x80
    test rax, rax
    jle .Lio
    mov r15, rax
    xor ebx, ebx
.Lappend:
    mov r14d, ebp
    sub r14d, ebx
    jz .Lcommit_start
    mov eax, VT_PAGE
    cmp r14d, eax
    cmova r14d, eax
    mov rdi, r15
    lea esi, [VT_OUTPUT + rbx]
    mov edx, r14d
    mov r10d, ebx
    mov eax, SYS_STREAM_APPEND
    int 0x80
    cmp rax, r14
    jne .Lio
    add ebx, r14d
    jmp .Lappend
.Lcommit_start:
    mov ebx, VT_COMMIT_LIMIT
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

vt_read:
    mov rdi, r12
    mov eax, SYS_READ
    int 0x80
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

object_header:
    .long 0x4f4b5649, 2, VT_TABLE_BYTES + VT_BRIDGE_BYTES, -1, 3, 1, 1
bridge:
    # All local slots converge here. The linker patches this one tail jump.
    .byte 0xe9
bridge_field:
    .long 0
bridge_end:
    .long 0
    .byte export_end - export_name
export_name:
    .ascii "cpu_vector_table"
export_end:
    .long VT_TIMER_VECTOR * VT_VECTOR_BYTES
    .byte timer_end - timer_name
timer_name:
    .ascii "cpu_vector_timer"
timer_end:
    .long VT_SYSCALL_VECTOR * VT_VECTOR_BYTES
    .byte syscall_end - syscall_name
syscall_name:
    .ascii "cpu_vector_syscall"
syscall_end:
    .byte import_end - import_name
import_name:
    .ascii "cpu_unhandled_vector"
import_end:
    .short VT_TABLE_BYTES + bridge_field - bridge
    .byte VT_RELOCATION_JMP32, 0
    .short 0, 0  # import index and reserved right operand
trailer_end:
.equ VT_BRIDGE_BYTES, bridge_end - bridge
.equ VT_TRAILER_BYTES, trailer_end - bridge
.if VT_VECTOR_BYTES < 12 || VT_OBJECT_HEADER + VT_TABLE_BYTES + VT_TRAILER_BYTES > VT_DATA_PAGES * VT_PAGE
    .error "native vector table exceeds its slot or private data bounds"
.endif
image_end:
