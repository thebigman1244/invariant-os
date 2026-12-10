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
