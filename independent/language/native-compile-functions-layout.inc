# Routine zero is the task. Remaining records follow declaration order.
.equ NC_FN_CURRENT, 56                 # Current record, qword
.equ NC_FN_TABLE, NC_LOCALS_TABLE + NC_LOCALS_MAX * 16
.equ NC_FN_STRIDE, 40
.equ NC_FN_MAX, 64                     # Including the task
.equ NC_FN_NAME, 0                     # Source address, dword
.equ NC_FN_NAME_LEN, 4                 # Word
.equ NC_FN_ARGC, 6                     # Word
.equ NC_FN_TYPES, 8                    # Parameter type bytes address, dword
.equ NC_FN_RESULT, 12                  # Byte
.equ NC_FN_FLAGS, 13                   # Byte, 1 locals, 2 input, 4 output
.equ NC_FN_BODY, 16                    # First token after '{', dword
.equ NC_FN_CODE, 20                    # Generated entry address, dword
.equ NC_FN_FIXED, 24                   # Local slots and frame slots, word
.equ NC_FN_PEAK, 26                    # Peak operand depth, word
.equ NC_FN_COST, 28                    # Total stack slots, word, zero unresolved
.equ NC_FN_CALL_FIRST, 30              # First call record index, word
.equ NC_FN_CALL_COUNT, 32              # Number of call records, word
.equ NC_FN_TOTAL, NC_FN_TABLE + NC_FN_MAX * NC_FN_STRIDE   # Dword
.equ NC_FN_IO_FLAGS, NC_FN_TOTAL + 4     # Dword, aggregate bits 2 and 4
.equ NC_FN_CALL_TOTAL, NC_FN_TOTAL + 8   # Dword
.equ NC_FN_PARAMETER_POOL, NC_METADATA + NC_PAGE_BYTES
.equ NC_FN_PARAMETER_MAX, 1024
.equ NC_FN_CALLS, NC_FN_PARAMETER_POOL + NC_FN_PARAMETER_MAX
.equ NC_FN_CALL_MAX, 677
.equ NC_FN_CALL_STRIDE, 8
.equ NC_FN_CALL_PATCH, 0                # Rel32 field address, dword
.equ NC_FN_CALL_DEPTH, 4                # Caller operand depth before call, word
.equ NC_FN_CALL_CALLEE, 6               # Routine ID, word

.if NC_FN_CALL_TOTAL + 4 > NC_PAGE_BYTES
    .error "routine records exceed the compiler metadata page"
.endif
.if NC_FN_CALLS + NC_FN_CALL_MAX * NC_FN_CALL_STRIDE > NC_METADATA + 3 * NC_PAGE_BYTES
    .error "call records exceed the compiler scratch pages"
.endif
