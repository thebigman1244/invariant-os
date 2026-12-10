.equ VM_LIMIT, 0x40000000
.equ VM_PD, 98304
.equ VM_ROOT, VM_PD + 8
.equ MMIO_PML4_SLOT, 256

# Identity mapping for the initial single-CPU kernel. Leaves have no user bit.
vm_init:
    mov eax, 0x80000000
    cpuid
    cmp eax, 0x80000001
    jb .Lvm_failure
    mov eax, 0x80000001
    cpuid
    bt edx, 20
    jnc .Lvm_failure
    mov rbx, [r12 + CTX_WORKSPACE]
    lea rax, [rbx + WORKSPACE_BYTES]
    cmp rax, VM_LIMIT
    ja .Lvm_failure
    mov rax, [r12 + CTX_KERNEL]
    add rax, KERNEL_PAGES * PAGE_SIZE
    cmp rax, VM_LIMIT
    ja .Lvm_failure

    call vm_zero_frame
    jc .Lvm_failure
    mov [rbx + VM_ROOT], rax
    mov rbp, rax
    call vm_zero_frame
    jc .Lvm_failure
    mov rsi, rax
    or rax, 3
    mov [rbp], rax
    call vm_zero_frame
    jc .Lvm_failure
    mov [rbx + VM_PD], rax
    mov rdi, rax
    or rax, 3
    mov [rsi], rax
    mov ecx, 512
    movabs rax, 0x8000000000000083
.Lvm_huge:
    stosq
    add rax, 0x200000
    loop .Lvm_huge

    xor edi, edi
    xor esi, esi
    call vm_set_page
    jc .Lvm_failure
    lea rdi, [r12 + STACK_GUARD_OFFSET]
    xor esi, esi
    call vm_set_page
    jc .Lvm_failure

    mov r13, [r12 + CTX_KERNEL]
    mov r14, [r12 + CTX_READ_SIZE]
    add r14, PAGE_SIZE - 1
    and r14, -PAGE_SIZE
    add r14, r13
.Lvm_text:
    mov rdi, r13
    mov esi, 1
    call vm_set_page
    jc .Lvm_failure
    add r13, PAGE_SIZE
    cmp r13, r14
    jb .Lvm_text

    mov ecx, 0xc0000080
    rdmsr
    bts eax, 11  # EFER.NXE
    wrmsr
    mov rax, [rbx + VM_ROOT]
    mov cr3, rax
    mov rax, cr0
    bts rax, 16  # Write protect also at CPL0.
    mov cr0, rax
    clc
    ret
.Lvm_failure:
    stc
    ret

# Return one cleared physical frame from currently mapped conventional memory.
vm_zero_frame:
    push rsi
    call frame_alloc
    pop rsi
    test rax, rax
    jz .Lvm_empty
    mov rdx, rax
    mov rdi, rax
    xor eax, eax
    mov ecx, PAGE_SIZE / 8
    rep stosq
    mov rax, rdx
    clc
    ret
.Lvm_empty:
    stc
    ret

# RDI: aligned identity address. RSI: replacement leaf flags or zero (unmap).
# Bootstrap only. Split the 2 MiB leaf on first use and keep adjacent mappings.
vm_set_page:
    push rbp
    push r13
    push r14
    mov r13, rdi
    mov r14, rsi
    mov rax, [r12 + CTX_WORKSPACE]
    mov rbp, [rax + VM_PD]
    mov rdx, rdi
    shr rdx, 21
    lea rbp, [rbp + rdx*8]
    mov rax, [rbp]
    test al, 0x80
    jz .Lvm_have_pt
    call vm_zero_frame
    jc .Lvm_set_failed
    mov rdx, rax
    mov rdi, rax
    mov rax, r13
    and rax, -0x200000
    or al, 3
    bts rax, 63
    mov ecx, 512
.Lvm_split:
    stosq
    add rax, PAGE_SIZE
    loop .Lvm_split
    mov rax, rdx
    or al, 3
    mov [rbp], rax
.Lvm_have_pt:
    and rax, -PAGE_SIZE
    mov rcx, r13
    shr rcx, 12
    and ecx, 511
    xor edx, edx
    test r14, r14
    cmovnz rdx, r13
    or rdx, r14
    mov [rax + rcx*8], rdx
    clc
    jmp .Lvm_set_done
.Lvm_set_failed:
    stc
.Lvm_set_done:
    pop r14
    pop r13
    pop rbp
    ret

.equ VM_USER_CODE, 0x40000000
.equ VM_USER_CODE_EXT, 0x40010000
.equ VM_USER_CODE_EXT_PTE, (VM_USER_CODE_EXT - VM_USER_CODE) / PAGE_SIZE
.equ VM_USER_CODE_MAX_PAGES, 4
.equ VM_USER_STACK_TOP, 0x40003000
.equ VM_USER_DATA, 0x40004000
.equ VM_VOLUME_DATA_MAX_PAGES, 9
.equ VM_USER_DATA_MAX_PAGES, 10
.equ VM_USER_DATA_PTE, (VM_USER_DATA - VM_USER_CODE) / PAGE_SIZE
.if VM_USER_DATA + VM_USER_DATA_MAX_PAGES * PAGE_SIZE >= VM_USER_CODE_EXT
.error "user data extent leaves no guard before extended code"
.endif

# Build a private CPL3 mapping at a separate 1 GiB slot. Only the shared
# supervisor subtree remains visible under the low identity addresses.
# RDI and RSI are the owned code and stack frames. RDX is an optional array
# of VM_USER_DATA_MAX_PAGES owned frames with unused slots zeroed.
# The array entry takes VM_USER_CODE_MAX_PAGES owned frames in RDI.
# Multiple pages start at VM_USER_CODE_EXT, with unused slots zeroed.
# Return new CR3 in RAX or zero on failure.
vm_create_user:
    xor ecx, ecx
    jmp .Lvm_user_create
vm_create_user_code_pages:
    mov rcx, rdi
    mov rdi, [rdi]
.Lvm_user_create:
    push rbx
    push r13
    push r14
    push r15
    sub rsp, 40
    mov r13, rdi
    mov r14, rsi
    mov r15, rdx
    mov [rsp + 32], rcx
    xor ebx, ebx
.Lvm_user_allocate:
    call vm_zero_frame
    jc .Lvm_user_rollback
    mov [rsp + rbx*8], rax
    inc ebx
    cmp ebx, 4
    jb .Lvm_user_allocate

    mov rdi, [rsp]
    mov rdx, [rsp + 8]
    mov rax, rdx
    or al, 7
    mov [rdi], rax
    mov rax, [r12 + CTX_WORKSPACE]
    mov rax, [rax + VM_ROOT]
    mov rax, [rax + MMIO_PML4_SLOT * 8]
    mov [rdi + MMIO_PML4_SLOT * 8], rax
    mov rax, [r12 + CTX_WORKSPACE]
    mov rax, [rax + VM_PD]
    or al, 3  # The entire low identity subtree remains supervisor-only.
    mov [rdx], rax

    mov rsi, [rsp + 16]
    mov rax, rsi
    or al, 7
    mov [rdx + 8], rax
    mov rcx, [rsp + 24]
    mov rax, rcx
    or al, 7
    mov [rsi], rax

    or r13, 5  # User read/execute
    mov rdx, [rsp + 32]
    test rdx, rdx
    jz .Lvm_user_map_single
    cmp qword ptr [rdx + 8], 0
    jne .Lvm_user_map_extended
.Lvm_user_map_single:
    mov [rcx], r13
    jmp .Lvm_user_map_stack
.Lvm_user_map_extended:
    xor esi, esi
.Lvm_user_map_code_page:
    mov rax, [rdx + rsi * 8]
    test rax, rax
    jz .Lvm_user_map_stack
    or rax, 5
    mov [rcx + rsi * 8 + VM_USER_CODE_EXT_PTE * 8], rax
    inc esi
    cmp esi, VM_USER_CODE_MAX_PAGES
    jb .Lvm_user_map_code_page
.Lvm_user_map_stack:
    or r14, 7
    bts r14, 63  # User read/write; no execute
    mov [rcx + 2 * 8], r14
    test r15, r15
    jz .Lvm_user_finish_mapping
    xor edx, edx
.Lvm_user_map_data:
    mov rax, [r15 + rdx * 8]
    test rax, rax
    jz .Lvm_user_next_data
    or rax, 7
    bts rax, 63
    mov [rcx + rdx * 8 + VM_USER_DATA_PTE * 8], rax
.Lvm_user_next_data:
    inc edx
    cmp edx, VM_USER_DATA_MAX_PAGES
    jb .Lvm_user_map_data
.Lvm_user_finish_mapping:
    mov rax, rdi
    jmp .Lvm_user_create_done

.Lvm_user_rollback:
    test ebx, ebx
    jz .Lvm_user_empty
    dec ebx
    mov rdi, [rsp + rbx*8]
    call frame_free
    jmp .Lvm_user_rollback
.Lvm_user_empty:
    xor eax, eax
.Lvm_user_create_done:
    add rsp, 40
    pop r15
    pop r14
    pop r13
    pop rbx
    ret

# RDI is the inactive root returned by vm_create_user. Release only the four
# private tables. The caller owns the backing code, stack and data frames.
vm_destroy_user:
    mov rax, cr3
    cmp rax, rdi
    je .Lvm_user_active
    push rbp
    push rbx
    push r13
    push r14
    sub rsp, 8
    xor ebp, ebp
    mov rbx, rdi
    mov r13, [rdi]
    and r13, -PAGE_SIZE
    mov r14, [r13 + 8]
    and r14, -PAGE_SIZE
    mov rdi, [r14]
    and rdi, -PAGE_SIZE
    call frame_free
    adc ebp, 0
    mov rdi, r14
    call frame_free
    adc ebp, 0
    mov rdi, r13
    call frame_free
    adc ebp, 0
    mov rdi, rbx
    call frame_free
    adc ebp, 0
    add rsp, 8
    neg ebp
    pop r14
    pop r13
    pop rbx
    pop rbp
    ret
.Lvm_user_active:
    stc
    ret
