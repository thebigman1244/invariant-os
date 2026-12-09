# Bootstrap CPU state in the low 16 KiB of the writable kernel workspace.
.equ CPU_GDT, 0x0000
.equ CPU_TSS, 0x0040
.equ CPU_GDTR, 0x00b0
.equ CPU_IDTR, 0x00c0
.equ CPU_IDT, 0x1000
.equ CPU_IST1_TOP, 0x4000
.equ CPU_TSS_SIZE, 104
.equ CPU_TSS_RSP0, 4
.equ CPU_TSS_IST1, 36
.equ CPU_TSS_IOMAP, 102
.equ CPU_CODE_SELECTOR, 0x08
.equ CPU_DATA_SELECTOR, 0x10
# GDT slots 0x18 and 0x20 are reserved for user data and code.
.equ CPU_TSS_SELECTOR, 0x28
.equ CPU_GDT_SIZE, CPU_TSS_SELECTOR + 16
.equ CPU_IDT_SIZE, 256 * 16
.equ CPU_VECTOR_STRIDE, 16
# DF, TS, NP, SS, GP, PF, AC, CP, VC, SX
.equ CPU_ERROR_CODE_MASK, 0x60227d00

# R12 is the handoff pointer. The loader zeroed the workspace and cleared IF.
cpu_init:
    mov r8, [r12 + CTX_WORKSPACE]
    movabs rax, 0x00af9b000000ffff  # Present 64-bit kernel code, accessed
    mov [r8 + CPU_GDT + CPU_CODE_SELECTOR], rax
    movabs rax, 0x00cf93000000ffff  # Present writable kernel data, accessed
    mov [r8 + CPU_GDT + CPU_DATA_SELECTOR], rax

    lea rax, [rsp + 8]
    mov [r8 + CPU_TSS + CPU_TSS_RSP0], rax
    lea rax, [r8 + CPU_IST1_TOP]
    mov [r8 + CPU_TSS + CPU_TSS_IST1], rax
    mov word ptr [r8 + CPU_TSS + CPU_TSS_IOMAP], CPU_TSS_SIZE

    lea rdi, [r8 + CPU_GDT + CPU_TSS_SELECTOR]
    lea rax, [r8 + CPU_TSS]
    mov word ptr [rdi], CPU_TSS_SIZE - 1
    mov [rdi + 2], ax
    shr rax, 16
    mov [rdi + 4], al
    mov byte ptr [rdi + 5], 0x89  # Present, available 64-bit TSS
    mov [rdi + 7], ah
    shr rax, 16
    mov [rdi + 8], eax

    lea rdi, [r8 + CPU_IDT]
    lea rsi, [rip + cpu_vector_table]
    xor ecx, ecx
    sub rsp, 8
.Lcpu_write_idt:
    xor edx, edx
    cmp ecx, 8
    sete dl  # Double fault uses IST1, backed by a dedicated 8 KiB stack.
    call cpu_write_gate
    add rdi, 16
    add rsi, CPU_VECTOR_STRIDE
    inc ecx
    cmp ecx, 256
    jb .Lcpu_write_idt

    lea rax, [r8 + CPU_GDT]
    mov word ptr [r8 + CPU_GDTR], CPU_GDT_SIZE - 1
    mov [r8 + CPU_GDTR + 2], rax
    lea rax, [r8 + CPU_IDT]
    mov word ptr [r8 + CPU_IDTR], CPU_IDT_SIZE - 1
    mov [r8 + CPU_IDTR + 2], rax

    lgdt [r8 + CPU_GDTR]
    push CPU_CODE_SELECTOR
    lea rax, [rip + .Lcpu_reload_segments]
    push rax
    retfq
.Lcpu_reload_segments:
    mov eax, CPU_DATA_SELECTOR
    mov ds, ax
    mov es, ax
    mov ss, ax
    xor eax, eax
    mov fs, ax
    mov gs, ax
    mov eax, CPU_TSS_SELECTOR
    ltr ax
    lidt [r8 + CPU_IDTR]
    add rsp, 8
    ret

# With IF clear, install a ring-0 hardware IRQ entry at EDI (32..255).
# R12 is the handoff pointer, RSI is the native interrupt entry. CF means
# the vector or pointer was rejected. The entry must acknowledge its device
# and interrupt controller before using IRETQ.
cpu_install_irq:
    cmp edi, 32
    jb .Lcpu_bad_irq
    cmp edi, 255
    ja .Lcpu_bad_irq
    test rsi, rsi
    jz .Lcpu_bad_irq
    mov edi, edi
    shl rdi, 4
    add rdi, [r12 + CTX_WORKSPACE]
    add rdi, CPU_IDT
    xor edx, edx
    sub rsp, 8
    call cpu_write_gate
    add rsp, 8
    clc
    ret
.Lcpu_bad_irq:
    stc
    ret

# RDI is the gate, RSI the entry address, DL the IST index (0 means current stack).
cpu_write_gate:
    mov rax, rsi
    mov [rdi], ax
    mov word ptr [rdi + 2], CPU_CODE_SELECTOR
    mov [rdi + 4], dl
    mov byte ptr [rdi + 5], 0x8e  # Present ring-0 interrupt gate
    shr rax, 16
    mov [rdi + 6], ax
    shr rax, 16
    mov [rdi + 8], eax
    mov dword ptr [rdi + 12], 0
    ret

# All vectors occupy one slot each and normalize the error-code field before
# going to the common handler. External sources must use vectors >= 32.
.altmacro
.macro cpu_vector_slot vector
    .if (\vector >= 32) || !(CPU_ERROR_CODE_MASK & (1 << (\vector & 31)))
        push 0
    .endif
    push \vector
    jmp cpu_unhandled_vector
    .balign CPU_VECTOR_STRIDE, 0x90
.endm

.balign CPU_VECTOR_STRIDE, 0x90
cpu_vector_table:
.set cpu_vector_number, 0
.rept 256
    cpu_vector_slot %cpu_vector_number
    .set cpu_vector_number, cpu_vector_number + 1
.endr
.noaltmacro

# RSP holds vector, error, RIP, CS, RFLAGS, interrupted RSP, and SS in
# seven consecutive 8-byte fields. The panic path never returns.
cpu_unhandled_vector:
    cli
    cld
    mov r12, rsp
    sub rsp, 8
    mov eax, [r12 + 24]
    and eax, 3
    cmp eax, 3
    jne .Lcpu_panic
    mov eax, [r12]
    cmp eax, 31
    ja .Lcpu_panic
    mov edx, 0x60c1  # #DE, #UD, #NM, #GP and #PF from user code.
    bt edx, eax
    jc process_fault
.Lcpu_panic:
    lea rsi, [rip + cpu_panic_vector]
    call serial_string
    call cpu_report_fault
    lea rsi, [rip + cpu_panic_halted]
    call serial_string
.Lcpu_halt:
    hlt
    jmp .Lcpu_halt

# R12 holds the normalized hardware frame. The caller writes the prefix.
cpu_report_fault:
    sub rsp, 8
    cmp qword ptr [r12], 14
    jne .Lcpu_fault_vector
    mov r13, cr2
.Lcpu_fault_vector:
    mov rax, [r12]
    call serial_hex64
    lea rsi, [rip + cpu_panic_error]
    call serial_string
    mov rax, [r12 + 8]
    call serial_hex64
    lea rsi, [rip + cpu_panic_rip]
    call serial_string
    mov rax, [r12 + 16]
    call serial_hex64
    cmp qword ptr [r12], 14
    jne .Lcpu_fault_end
    lea rsi, [rip + cpu_panic_cr2]
    call serial_string
    mov rax, r13
    call serial_hex64
.Lcpu_fault_end:
    add rsp, 8
    jmp print_newline

cpu_panic_vector: .asciz "INV panic: vector=0x"
cpu_panic_error:  .asciz " error=0x"
cpu_panic_rip:    .asciz " rip=0x"
cpu_panic_cr2:    .asciz " cr2=0x"
cpu_panic_halted: .asciz "INV panic: halted (CLI/HLT)\r\n"
