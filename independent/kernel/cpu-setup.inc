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
