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
