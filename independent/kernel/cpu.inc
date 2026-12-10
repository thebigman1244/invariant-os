.include "kernel/cpu-layout.inc"
.include "kernel/cpu-setup.inc"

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
.set cpu_vector_timer, cpu_vector_table + 32 * CPU_VECTOR_STRIDE
.set cpu_vector_syscall, cpu_vector_table + 0x80 * CPU_VECTOR_STRIDE

.include "kernel/cpu-fault.inc"
