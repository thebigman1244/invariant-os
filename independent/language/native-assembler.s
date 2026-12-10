.intel_syntax noprefix
.text

.equ NAS_PAGE_BYTES, 4096
.equ NAS_SOURCE_PAGES, 4
.equ NAS_OUTPUT_PAGES, 4
.equ NAS_DATA_PAGES, NAS_SOURCE_PAGES + NAS_OUTPUT_PAGES + 1
.equ NAS_LEGACY_BYTES, 2048
.equ NAS_SOURCE, 0x40004000
.equ NAS_SOURCE_BYTES, NAS_SOURCE_PAGES * NAS_PAGE_BYTES
.equ NAS_OUTPUT, NAS_SOURCE + NAS_SOURCE_BYTES
.equ NAS_LEGACY_END, NAS_OUTPUT + NAS_LEGACY_BYTES
.equ NAS_OUTPUT_END, NAS_OUTPUT + NAS_OUTPUT_PAGES * NAS_PAGE_BYTES
.equ NAS_EXEC_CODE, NAS_OUTPUT + 16
.equ NAS_EXT_CODE, NAS_OUTPUT + 20
.equ NAS_OBJECT_CODE, NAS_OUTPUT + 28
.equ NAS_INSTRUCTION_BYTES, 12  # REX, opcode, ModRM, SIB, disp32, imm32
.equ NAS_MEM_HAS_INDEX, 1 << 10
.equ NAS_MEM_RIP, 1 << 11
.equ NAS_LABEL_LIMIT, 64
.equ NAS_LABEL_STRIDE, 16
.equ NAS_SYMBOL_BYTES, 63
.equ NAS_ESCAPE_COUNT, 7
.equ NAS_DECL_LIMIT, 256
.equ NAS_DECL_STRIDE, 8
.equ NAS_DECL_NAME, 0
.equ NAS_DECL_LENGTH, 4
.equ NAS_DECL_KIND, 5
.equ NAS_DECL_INDEX, 6
.equ NAS_EXPORT, 0
.equ NAS_IMPORT, 1

# Dedicated metadata follows the source and output pages.
.equ NAS_INPUT_HANDLE, 0
.equ NAS_OUTPUT_HANDLE, 8
.equ NAS_SOURCE_END, 16
.equ NAS_ENTRY_START, 24
.equ NAS_ENTRY_END, 32
.equ NAS_LABEL_END, 40
.equ NAS_PASS, 48
.equ NAS_CODE_START, 52
.equ NAS_SOURCE_START, 56
.equ NAS_DECL_END, 60
.equ NAS_EXPORT_COUNT, 64
.equ NAS_IMPORT_COUNT, 68
.equ NAS_RELOC_CURSOR, 72
.equ NAS_RELOC_COUNT, 76
.equ NAS_OUTPUT_LIMIT, 80
.equ NAS_TARGET_PAGES, 84
.equ NAS_CONST_END, 88
.equ NAS_LABELS, 96
.equ NAS_DECLARATIONS, NAS_LABELS + NAS_LABEL_LIMIT * NAS_LABEL_STRIDE
.equ NAS_CONSTANTS, NAS_DECLARATIONS + NAS_DECL_LIMIT * NAS_DECL_STRIDE
.equ NAS_CONST_LIMIT, 56
.equ NAS_CONST_STRIDE, 16
.equ NAS_CONST_NAME_LEN, 4
.equ NAS_CONST_VALUE, 8
.equ NAS_METADATA_BYTES, NAS_CONSTANTS + NAS_CONST_LIMIT * NAS_CONST_STRIDE
.equ NAS_METADATA, NAS_OUTPUT_END
.if NAS_METADATA_BYTES > NAS_PAGE_BYTES
    .error "native assembler metadata exceeds its data page"
.endif
.ifdef INVARIANT_NATIVE_INCLUDE
.equ NAS_CONST_BASE, 92
.equ NAS_RAW_END, NAS_TARGET_PAGES  # Raw mode has no IVX2 header.
.equ NAS_KERNEL_MODE, NAS_TARGET_PAGES
.equ NAS_KERNEL_OBJECT, -1
.equ NAS_KERNEL_OBJECT_V2, -2
.equ NAS_KERNEL_DECL_LIMIT, 16
.equ NAS_KERNEL_V2_DECL_LIMIT, 28
.equ NAS_KERNEL_RELOC_LIMIT, 256
.equ NAS_KERNEL_RELOC_DIFF, 1 << 16
.equ NAS_KERNEL_RELOC_LEA, 2 << 16
.equ NAS_KERNEL_RELOC_JMP, 3 << 16
.equ NAS_KERNEL_RELOC_JCC, 4 << 16
.equ NAS_KERNEL_END, NAS_ENTRY_START  # The entry is resolved before pass two.
.equ NAS_STREAM_BEGIN, 45
.equ NAS_STREAM_APPEND, 46
.equ NAS_STREAM_COMMIT, 47
.equ NAS_STREAM_ABORT, 48
.equ NAS_STREAM_COMMIT_LIMIT, 512
.equ NAS_RAW_CONSTANTS, 2160
.equ NAS_RAW_CONST_LIMIT, 119
.equ NAS_RAW_CONSTANTS_END, NAS_RAW_CONSTANTS + NAS_RAW_CONST_LIMIT * NAS_CONST_STRIDE
.equ NAS_AUX_HANDLE, NAS_METADATA_BYTES
.equ NAS_AUX_PROBE, NAS_AUX_HANDLE + 8
.equ NAS_CONDITION_DEPTH, NAS_AUX_PROBE + 4
.equ NAS_CONDITION_FRAMES, NAS_CONDITION_DEPTH + 4
.equ NAS_CONDITION_LIMIT, 16
.equ NAS_CONDITION_ACTIVE, 1
.equ NAS_CONDITION_TAKEN, 2
.equ NAS_CONDITION_ELSE, 4
.equ NAS_INCLUDE_PATH_BYTES, 256
.equ NAS_INCLUDE_PACK_MAGIC, 0x3130434e49564e49  # INVINC01
.equ NAS_INCLUDE_PACK_HEADER, 16
.equ NAS_INCLUDE_PACK_ENTRY, 8
.equ NAS_INCLUDE_PACK_LIMIT, 32
.equ NAS_INCLUDE_DEPTH_LIMIT, 8
.equ NAS_INCLUDE_EXPANSION_LIMIT, 128
# The label-table area is free until both source files have been expanded.
.equ NAS_INCLUDE_PACK_COUNT, NAS_LABELS
.equ NAS_INCLUDE_DEPTH, NAS_INCLUDE_PACK_COUNT + 4
.equ NAS_INCLUDE_EXPANSIONS, NAS_INCLUDE_DEPTH + 4
.equ NAS_INCLUDE_PATH_START, NAS_INCLUDE_EXPANSIONS + 4
.equ NAS_INCLUDE_PATH_LENGTH, NAS_INCLUDE_PATH_START + 4
.equ NAS_INCLUDE_TEXT, NAS_INCLUDE_PATH_LENGTH + 4
.equ NAS_INCLUDE_SELECTED, NAS_INCLUDE_TEXT + 4
.equ NAS_INCLUDE_FRAMES, NAS_INCLUDE_SELECTED + 4  # end and record, each dword
.equ NAS_INCLUDE_SCRATCH, NAS_INCLUDE_FRAMES + (NAS_INCLUDE_DEPTH_LIMIT + 1) * 8
.equ NAS_INCBIN_PREPASS, NAS_INCLUDE_SCRATCH + NAS_INCLUDE_PATH_BYTES
.equ NAS_INCBIN_STRIDE, 16
.equ NAS_INCBIN_BYTES, NAS_INCLUDE_PACK_LIMIT * NAS_INCBIN_STRIDE
# Macro expansion and declaration collection use the table at different times.
.equ NAS_MACRO_COUNT, NAS_DECLARATIONS
.equ NAS_MACRO_EXPANSIONS, NAS_MACRO_COUNT + 4
.equ NAS_MACRO_TABLE, NAS_MACRO_EXPANSIONS + 4
.equ NAS_MACRO_STRIDE, 64
.equ NAS_MACRO_LIMIT, 8
.equ NAS_MACRO_EXPANSION_LIMIT, 128
.equ NAS_MACRO_TEXT, NAS_MACRO_TABLE + NAS_MACRO_LIMIT * NAS_MACRO_STRIDE
.equ NAS_MACRO_TEXT_BYTES, 512
.equ NAS_INCBIN_CACHE, NAS_MACRO_TEXT
.equ NAS_INCBIN_USED, NAS_MACRO_TEXT + NAS_MACRO_TEXT_BYTES
.if NAS_INCBIN_BYTES > NAS_MACRO_TEXT_BYTES || NAS_INCBIN_PREPASS + NAS_INCBIN_BYTES > NAS_DECLARATIONS
    .error "binary include cache exceeds its phase-specific workspace"
.endif
.if NAS_INCBIN_USED + 4 > NAS_RAW_CONSTANTS || NAS_DECLARATIONS + NAS_KERNEL_V2_DECL_LIMIT * NAS_DECL_STRIDE > NAS_MACRO_TEXT
    .error "kernel object declarations or binary include state exceed their workspace"
.endif
.if NAS_MACRO_TEXT + NAS_MACRO_TEXT_BYTES > NAS_RAW_CONSTANTS || NAS_RAW_CONSTANTS_END > NAS_AUX_HANDLE
    .error "raw constants overlap transient macro or capability metadata"
.endif
.if NAS_MACRO_TEXT + NAS_MACRO_TEXT_BYTES > NAS_CONSTANTS
    .error "native macro workspace exceeds the unused declaration table"
.endif
.if NAS_INCLUDE_SCRATCH + NAS_INCLUDE_PATH_BYTES > NAS_DECLARATIONS
    .error "native include workspace exceeds the unused label table"
.endif
.if NAS_CONDITION_FRAMES + NAS_CONDITION_LIMIT > NAS_PAGE_BYTES
    .error "native include and conditional state exceeds the metadata page"
.endif
.endif

native_image:
    .long 0x32585649, 2, native_image_end - native_image  # IVX2 tool
    .long native_main - native_image, NAS_DATA_PAGES

native_main:
    cld
    mov r12d, NAS_METADATA
    test rdi, rdi
    jz .Lio_error
    test rsi, rsi
    jz .Lio_error
    mov [r12 + NAS_INPUT_HANDLE], rdi
    mov [r12 + NAS_OUTPUT_HANDLE], rsi
.ifdef INVARIANT_NATIVE_INCLUDE
    mov [r12 + NAS_AUX_HANDLE], rdx
.endif
    xor r13d, r13d
.Lsource_page:
    mov esi, r13d
    lea edx, [r13 + NAS_SOURCE]
    mov r10d, NAS_PAGE_BYTES
    call native_read
    jc .Lio_error
    add r13d, eax
    cmp eax, NAS_PAGE_BYTES
    jb .Lsource_ready
    cmp r13d, NAS_SOURCE_BYTES
    jb .Lsource_page

    # Probe EOF after a full buffer without overwriting any source bytes.
    mov esi, r13d
    mov edx, NAS_OUTPUT
    mov r10d, 1
    call native_read
    jc .Lio_error
    test eax, eax
    jnz .Lassembly_error

.Lsource_ready:
    add r13d, NAS_SOURCE
    mov [r12 + NAS_SOURCE_END], r13
    call native_select_mode
    jc .Lassembly_error
    cmp dword ptr [r12 + NAS_CODE_START], NAS_EXT_CODE
    je .Lfirst_pass
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Lfirst_pass
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    js .Lfirst_pass
.endif
    cmp qword ptr [r12 + NAS_SOURCE_END], NAS_SOURCE + NAS_LEGACY_BYTES
    ja .Lassembly_error
.Lfirst_pass:
.ifdef INVARIANT_NATIVE_INCLUDE
    call native_expand_include
    jc .Lassembly_error
.endif
    mov qword ptr [r12 + NAS_ENTRY_START], 0
    mov dword ptr [r12 + NAS_PASS], 1
    lea rax, [r12 + NAS_LABELS]
    mov [r12 + NAS_LABEL_END], rax
    lea eax, [r12 + NAS_DECLARATIONS]
    mov [r12 + NAS_DECL_END], eax
    mov qword ptr [r12 + NAS_EXPORT_COUNT], 0
    mov dword ptr [r12 + NAS_RELOC_COUNT], 0
    call native_pass
    jc .Lassembly_error
    mov r13, rax
    cmp r13d, [r12 + NAS_CODE_START]
    je .Lassembly_error
    mov r14d, -1
    mov rdi, [r12 + NAS_ENTRY_START]
    test rdi, rdi
    jz .Lvalidate_labels
    mov rsi, [r12 + NAS_ENTRY_END]
    call native_resolve_label
    jc .Lassembly_error
    mov r14d, eax
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp r14d, r13d
    jae .Lassembly_error
.endif

.Lvalidate_labels:
    # Label addresses are monotonic. Raw size expressions may use a label
    # at the end of the payload. Instruction references still require bytes.
    mov rdx, [r12 + NAS_LABEL_END]
    lea rax, [r12 + NAS_LABELS]
    cmp rdx, rax
    je .Lprepare_output
    cmp [rdx - NAS_LABEL_STRIDE + 12], r13d
.ifdef INVARIANT_NATIVE_INCLUDE
    jb .Lprepare_output
    ja .Lassembly_error
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Lprepare_output
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lassembly_error
.else
    jae .Lassembly_error
.endif

.Lprepare_output:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    jne .Lprepare_executable
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lobject_symbols
    mov [r12 + NAS_KERNEL_END], r13d
.Lobject_symbols:
.endif
    call native_object_symbols
    jc .Lassembly_error
    jmp .Lsecond_pass
.Lprepare_executable:
    cmp r14d, -1
    je .Lassembly_error
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    jne .Lsecond_pass
    mov [r12 + NAS_RAW_END], r13d
    cmp r14d, NAS_OUTPUT
    jne .Lassembly_error
    mov rdi, [r12 + NAS_ENTRY_START]
    lea rax, [rdi + 10]
    cmp rax, [r12 + NAS_ENTRY_END]
    jne .Lassembly_error
    movabs rax, 0x746e655f69666575  # uefi_ent
    cmp [rdi], rax
    jne .Lassembly_error
    cmp word ptr [rdi + 8], 0x7972  # ry
    jne .Lassembly_error
.endif

.Lsecond_pass:
    mov dword ptr [r12 + NAS_PASS], 2
    call native_pass
    jc .Lassembly_error
    cmp rax, r13
    jne .Lassembly_error

    mov esi, NAS_OUTPUT
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    jne .Lwrite_header
    sub r13d, NAS_OUTPUT
    jmp .Lwrite_output
.Lwrite_header:
.endif
    mov dword ptr [rsi + 4], 1
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    je .Lobject_header
    cmp dword ptr [r12 + NAS_CODE_START], NAS_EXT_CODE
    je .Lextended_header
    mov dword ptr [rsi], 0x31585649  # IVX1
    jmp .Lexecutable_header
.Lextended_header:
    mov dword ptr [rsi], 0x32585649  # IVX2
    mov dword ptr [rsi + 4], 2
    mov eax, [r12 + NAS_TARGET_PAGES]
    mov [rsi + 16], eax
.Lexecutable_header:
    sub r13d, NAS_OUTPUT
    sub r14d, NAS_OUTPUT
    mov [rsi + 8], r13d
    mov [rsi + 12], r14d
    jmp .Lwrite_output
.Lobject_header:
    mov dword ptr [rsi], 0x4f585649  # IVXO
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Lobject_header_body
    mov dword ptr [rsi], 0x4f4b5649  # IVKO kernel object
    mov eax, [r12 + NAS_KERNEL_MODE]
    neg eax
    mov [rsi + 4], eax
.Lobject_header_body:
.endif
    sub r13d, NAS_OBJECT_CODE
    cmp r14d, -1
    je .Lobject_entry_ready
    sub r14d, NAS_OBJECT_CODE
.Lobject_entry_ready:
    mov [rsi + 8], r13d
    mov [rsi + 12], r14d
    mov rax, [r12 + NAS_EXPORT_COUNT]
    mov [rsi + 16], rax
    mov eax, [r12 + NAS_RELOC_COUNT]
    mov [rsi + 24], eax
    mov r13d, [r12 + NAS_RELOC_CURSOR]
    sub r13d, NAS_OUTPUT
.Lwrite_output:
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Lwrite_legacy

    # Stream through page-contained source spans on V6. Legacy volumes
    # use the original replacement services.
    mov rdi, [r12 + NAS_OUTPUT_HANDLE]
    mov esi, r13d
    mov rdx, [r12 + NAS_INPUT_HANDLE]
    mov eax, NAS_STREAM_BEGIN
    int 0x80
    cmp rax, -38
    je .Lwrite_legacy
    cmp rax, -30
    je .Lwrite_legacy
    test rax, rax
    jle .Lio_error
    mov r14, rax
.ifdef INVARIANT_NATIVE_KERNEL
    xor ebx, ebx
.Lstream_slice:
    mov rdi, r14
    lea esi, [rbx + NAS_OUTPUT]
    mov edx, r13d
    sub edx, ebx
    mov eax, NAS_PAGE_BYTES
    cmp edx, eax
    cmova edx, eax
    mov r15d, edx
    mov r10d, ebx
    mov eax, NAS_STREAM_APPEND
    int 0x80
    cmp rax, r15
    jne .Lstream_abort
    add ebx, r15d
    cmp ebx, r13d
    jb .Lstream_slice

.else
    mov rdi, r14
    mov esi, NAS_OUTPUT
    mov edx, r13d
    xor r10d, r10d
    mov eax, NAS_STREAM_APPEND
    int 0x80
    cmp rax, r13
    jne .Lstream_abort

.endif
    mov r15d, NAS_STREAM_COMMIT_LIMIT
.Lstream_commit:
    mov rdi, r14
    mov eax, NAS_STREAM_COMMIT
    int 0x80
    test rax, rax
    jz .Lwrite_success
    cmp rax, 1
    jne .Lstream_abort
    dec r15d
    jnz .Lstream_commit
.Lstream_abort:
    mov rdi, r14
    mov eax, NAS_STREAM_ABORT
    int 0x80
    jmp .Lio_error
.Lwrite_legacy:
    mov esi, NAS_OUTPUT
.endif
    mov rdi, [r12 + NAS_OUTPUT_HANDLE]
    mov edx, r13d
    mov eax, 17
    cmp edx, NAS_PAGE_BYTES
    jbe .Lcommit
    cmp edx, 2 * NAS_PAGE_BYTES
    ja .Lcommit_vector
    lea r8d, [rdx - NAS_PAGE_BYTES]
    mov edx, NAS_PAGE_BYTES
    mov r10d, NAS_OUTPUT + NAS_PAGE_BYTES
    mov eax, 42
    jmp .Lcommit

.Lcommit_vector:
    # Both passes have finished. Reuse the start of the source as
    # the page-contained array of qword address/length descriptors.
    mov r8d, r13d
    mov r10d, NAS_OUTPUT
    mov esi, NAS_SOURCE
    mov r9, rsi
    xor edx, edx
.Lcommit_slice:
    mov ecx, NAS_PAGE_BYTES
    cmp r8d, ecx
    cmovb ecx, r8d
    mov [r9], r10
    mov [r9 + 8], rcx
    add r9, 16
    inc edx
    add r10d, NAS_PAGE_BYTES
    sub r8d, ecx
    jnz .Lcommit_slice
    mov eax, 43
.Lcommit:
    int 0x80
    cmp rax, r13
    jne .Lio_error
.ifdef INVARIANT_NATIVE_INCLUDE
.Lwrite_success:
.endif
    xor edi, edi
    jmp .Lexit
.Lassembly_error:
    mov edi, 1
    jmp .Lexit
.Lio_error:
    mov edi, 2
.Lexit:
    mov eax, 1
    int 0x80
    ud2

# Read one chunk from the source handle. A negative result or a count
# greater than requested sets carry.
native_read:
    mov rdi, [r12 + NAS_INPUT_HANDLE]
native_read_owned:
    mov eax, 13
    int 0x80
    cmp rax, r10
    ja .Lread_bad
    clc
    ret
.Lread_bad:
    stc
    ret

.ifdef INVARIANT_NATIVE_INCLUDE
# Expand after selecting the main file's mode. Each active frame records
# its adjusted source end and its pack entry. R13/R14 walk the active file.
native_expand_include:
    sub rsp, 8
    mov eax, [r12 + NAS_CONST_BASE]
    mov [r12 + NAS_CONST_END], eax
    mov dword ptr [r12 + NAS_CONDITION_DEPTH], 0
    mov r13d, [r12 + NAS_SOURCE_START]
    mov r14d, [r12 + NAS_SOURCE_END]
    mov r15d, [r12 + NAS_OUTPUT_LIMIT]
    sub r15d, NAS_OUTPUT
    mov eax, NAS_SOURCE_BYTES
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    cmovs r15d, eax
    mov dword ptr [r12 + NAS_INCLUDE_PACK_COUNT], 0
    mov dword ptr [r12 + NAS_INCLUDE_DEPTH], 0
    mov dword ptr [r12 + NAS_INCLUDE_EXPANSIONS], 0
    mov dword ptr [r12 + NAS_MACRO_COUNT], 0
    mov dword ptr [r12 + NAS_MACRO_EXPANSIONS], 0
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Linclude_init_binary
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Linclude_start
.Linclude_init_binary:
    mov dword ptr [r12 + NAS_INCBIN_USED], 0
    lea rdi, [r12 + NAS_INCBIN_PREPASS]
    mov ecx, NAS_INCBIN_BYTES / 4
    xor eax, eax
    rep stosd
.Linclude_start:
    mov [r12 + NAS_INCLUDE_FRAMES], r14d
.Linclude_find_line:
    cmp r13, r14
    jb .Linclude_read_line
    mov eax, [r12 + NAS_INCLUDE_DEPTH]
    test eax, eax
    jz .Linclude_prepass_end
    dec eax
    mov [r12 + NAS_INCLUDE_DEPTH], eax
    mov r14d, [r12 + NAS_INCLUDE_FRAMES + rax * 8]
    jmp .Linclude_find_line
.Linclude_read_line:
    mov rbp, r13
    call native_read_line
    cmp rdi, rsi
    je .Linclude_find_line
.ifndef INVARIANT_NATIVE_KERNEL
    mov r8d, 1
    call native_macro_block
    jc .Linclude_prepass_invalid
    test eax, eax
    jnz .Linclude_find_line
.endif
    call native_condition_line
    jc .Linclude_prepass_invalid
    test eax, eax
    jnz .Linclude_find_line

.ifndef INVARIANT_NATIVE_KERNEL
    mov [rsp], rsi
    call native_macro_token
    mov rsi, rdx
    call native_macro_find
    mov rsi, [rsp]
    jc .Linclude_directive
    cmp dword ptr [r12 + NAS_MACRO_EXPANSIONS], NAS_MACRO_EXPANSION_LIMIT
    jae .Linclude_prepass_invalid
    inc dword ptr [r12 + NAS_MACRO_EXPANSIONS]
    mov esi, [r10 + 4]
    sub esi, [r10]
    add rdi, rsi
    mov rsi, [rsp]
    call native_macro_expand
    jc .Linclude_prepass_invalid
    mov dword ptr [r12 + NAS_INCLUDE_SELECTED], -1
    cmp r13, r14
    jae .Linclude_splice
    cmp byte ptr [r13 - 1], 13
    jne .Linclude_splice
    cmp byte ptr [r13], 10
    jne .Linclude_splice
    inc r13
    jmp .Linclude_splice
.endif
.Linclude_directive:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Linclude_find_binary
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Linclude_text_directive
.Linclude_find_binary:
    call native_incbin_line
    jnc .Linclude_binary
.Linclude_text_directive:
    lea rax, [rdi + 8]
    cmp rax, rsi
    jae .Linclude_consider_equ
    cmp byte ptr [rdi], '.'
    jne .Linclude_consider_equ
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x6c636e69  # incl
    jne .Linclude_consider_equ
    mov eax, [rdi + 4]
    or eax, 0x20202020
    cmp eax, 0x6564756c  # lude
    jne .Linclude_consider_equ
    add rdi, 8
    cmp byte ptr [rdi], ' '
    je .Linclude_path
    cmp byte ptr [rdi], 9
    jne .Linclude_prepass_invalid
.Linclude_path:
    call native_pack_operand
    jc .Linclude_prepass_invalid
    mov [r12 + NAS_INCLUDE_PATH_START], edi
    mov [r12 + NAS_INCLUDE_PATH_LENGTH], edx

    # Native lines stop on CR and LF individually. Consume both bytes
    # of a CRLF only when they belong to the active source file.
    cmp r13, r14
    jae .Linclude_load
    cmp byte ptr [r13 - 1], 13
    jne .Linclude_load
    cmp byte ptr [r13], 10
    jne .Linclude_load
    inc r13
.Linclude_load:
    cmp dword ptr [r12 + NAS_INCLUDE_PACK_COUNT], -1
    je .Linclude_prepass_invalid
    cmp dword ptr [r12 + NAS_INCLUDE_PACK_COUNT], 0
    jne .Linclude_pack_entry
    call native_load_include_aux
    jc .Linclude_prepass_invalid
    test eax, eax
    jz .Linclude_direct
.Linclude_pack_entry:
    call native_find_include_entry
    jc .Linclude_prepass_invalid
    cmp dword ptr [r12 + NAS_INCLUDE_EXPANSIONS], NAS_INCLUDE_EXPANSION_LIMIT
    jae .Linclude_prepass_invalid
    inc dword ptr [r12 + NAS_INCLUDE_EXPANSIONS]

    # A path may repeat after return, but not while its frame is active.
    mov eax, [r12 + NAS_INCLUDE_DEPTH]
    cmp eax, NAS_INCLUDE_DEPTH_LIMIT
    jae .Linclude_prepass_invalid
.Linclude_cycle_check:
    test eax, eax
    jz .Linclude_pack_text
    cmp [r12 + NAS_INCLUDE_FRAMES + rax * 8 + 4], r10d
    je .Linclude_prepass_invalid
    dec eax
    jmp .Linclude_cycle_check
.Linclude_pack_text:
    mov [r12 + NAS_INCLUDE_SELECTED], r10d
    movzx edx, word ptr [r10 + 4]
    add edx, NAS_OUTPUT
    movzx ebx, word ptr [r10 + 6]
    jmp .Linclude_splice

.Linclude_direct:
    cmp ebx, r15d
    ja .Linclude_prepass_invalid
    # The path may cross a source-page seam. Keep the auxiliary bytes
    # intact in output scratch while matching a page-contained copy.
    mov esi, [r12 + NAS_INCLUDE_PATH_START]
    mov edx, [r12 + NAS_INCLUDE_PATH_LENGTH]
    lea rdi, [r12 + NAS_INCLUDE_SCRATCH]
    mov rcx, rdx
    rep movsb
    lea rsi, [r12 + NAS_INCLUDE_SCRATCH]
    mov rdi, [r12 + NAS_AUX_HANDLE]
    mov eax, 44
    int 0x80
    test rax, rax
    jnz .Linclude_prepass_invalid
    mov dword ptr [r12 + NAS_INCLUDE_PACK_COUNT], -1
    mov dword ptr [r12 + NAS_INCLUDE_SELECTED], 0
    mov edx, NAS_OUTPUT

.Linclude_splice:
    mov [r12 + NAS_INCLUDE_TEXT], edx
    mov rcx, [r12 + NAS_SOURCE_END]
    sub rcx, r13
    xor r9d, r9d
    test rcx, rcx
    jz .Linclude_new_end
    test ebx, ebx
    jz .Linclude_new_end
    mov al, [rdx + rbx - 1]
    cmp al, 10
    je .Linclude_new_end
    cmp al, 13
    je .Linclude_new_end
    inc r9d
.Linclude_new_end:
    lea rdi, [rbp + rbx]
    add rdi, r9
    lea rax, [rdi + rcx]
    lea r8, [r15 + NAS_SOURCE]
    cmp rax, r8
    ja .Linclude_prepass_invalid
    mov [r12 + NAS_SOURCE_END], rax

    # Every ancestor includes the spliced span. Shift all active ends
    # by the growth or contraction before starting the new frame.
    mov r8, rdi
    sub r8, r13
    mov eax, [r12 + NAS_INCLUDE_DEPTH]
    mov edx, eax
.Linclude_update_frames:
    add [r12 + NAS_INCLUDE_FRAMES + rax * 8], r8d
    dec eax
    jns .Linclude_update_frames
    cmp dword ptr [r12 + NAS_INCLUDE_SELECTED], -1
    je .Linclude_macro_splice
    inc edx
    mov [r12 + NAS_INCLUDE_DEPTH], edx
    mov [r12 + NAS_INCLUDE_FRAMES + rdx * 8], edi
    mov eax, [r12 + NAS_INCLUDE_SELECTED]
    mov [r12 + NAS_INCLUDE_FRAMES + rdx * 8 + 4], eax
    mov r14, rdi
    jmp .Linclude_move_suffix
.Linclude_macro_splice:
    mov r14d, [r12 + NAS_INCLUDE_FRAMES + rdx * 8]
.Linclude_move_suffix:
    mov rsi, r13
    cmp rdi, rsi
    jbe .Linclude_move_forward
.Linclude_move_backward:
    test rcx, rcx
    jz .Linclude_copy_aux
    mov al, [rsi + rcx - 1]
    mov [rdi + rcx - 1], al
    dec rcx
    jmp .Linclude_move_backward
.Linclude_move_forward:
    rep movsb
.Linclude_copy_aux:
    mov rdi, rbp
    mov esi, [r12 + NAS_INCLUDE_TEXT]
    mov ecx, ebx
    rep movsb
    test r9d, r9d
    jz .Linclude_resume
    mov byte ptr [rdi], 10
.Linclude_resume:
    mov r13, rbp
    cmp dword ptr [r12 + NAS_INCLUDE_SELECTED], -1
    cmove r13, rdi
    jmp .Linclude_find_line
.Linclude_consider_equ:
    call native_include_definition
    jc .Linclude_prepass_invalid
    jmp .Linclude_find_line
.Linclude_binary:
    mov rdi, rax
    call native_pack_operand
    jc .Linclude_prepass_invalid
    mov [r12 + NAS_INCLUDE_PATH_START], edi
    mov [r12 + NAS_INCLUDE_PATH_LENGTH], edx
    mov eax, [r12 + NAS_INCLUDE_PACK_COUNT]
    test eax, eax
    jnz .Linclude_binary_find
    call native_load_include_aux
    jc .Linclude_prepass_invalid
.Linclude_binary_find:
    test eax, eax
    jle .Linclude_prepass_invalid
    call native_find_include_entry
    jc .Linclude_prepass_invalid
    # Previously scanned source lies before every subsequent splice.
    mov eax, r10d
    sub eax, NAS_OUTPUT + NAS_INCLUDE_PACK_HEADER
    lea r8, [r12 + NAS_INCBIN_PREPASS + rax * 2]
    mov edi, [r12 + NAS_INCLUDE_PATH_START]
    mov edx, [r12 + NAS_INCLUDE_PATH_LENGTH]
    call native_incbin_normalize
    mov [r8], edi
    mov [r8 + 4], edx
    mov eax, [r10 + 4]
    mov [r8 + 8], eax
    mov dword ptr [r12 + NAS_INCBIN_USED], 1
    jmp .Linclude_find_line
.Linclude_prepass_end:
    cmp dword ptr [r12 + NAS_CONDITION_DEPTH], 0
    jne .Linclude_prepass_invalid
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Linclude_cache_binary
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Linclude_prepass_done
.Linclude_cache_binary:
    cmp dword ptr [r12 + NAS_INCBIN_USED], 0
    je .Linclude_prepass_done
    # Move the cache before pass one reuses the label region.
    lea rsi, [r12 + NAS_INCBIN_PREPASS]
    lea rdi, [r12 + NAS_INCBIN_CACHE]
    mov ecx, NAS_INCBIN_BYTES / 4
    rep movsd
.Linclude_prepass_done:
    lea rsp, [rsp + 8]
    jmp .Linclude_success
.Linclude_prepass_invalid:
    lea rsp, [rsp + 8]
    jmp .Linclude_invalid
.Linclude_success:
    clc
    ret
.Linclude_invalid:
    stc
    ret

# Detect the token after an optional label without consuming the line.
native_incbin_line:
    push rdi
    push rsi
    sub rsp, 8
    call native_line_label
    jc .Lincbin_line_token
    mov rdi, rax
    call native_trim
.Lincbin_line_token:
    call native_incbin_token
    lea rsp, [rsp + 8]
    pop rsi
    pop rdi
    ret

native_incbin_token:
    lea rax, [rdi + 7]
    cmp rax, rsi
    ja .Linclude_invalid
    cmp byte ptr [rdi], '.'
    jne .Linclude_invalid
    mov r8d, [rdi + 1]
    or r8d, 0x20202020
    cmp r8d, 0x62636e69  # incb
    jne .Linclude_invalid
    movzx r8d, word ptr [rdi + 5]
    or r8w, 0x2020
    cmp r8w, 0x6e69  # in
    jne .Linclude_invalid
    cmp rax, rsi
    je .Linclude_success
    cmp byte ptr [rax], ' '
    je .Linclude_success
    cmp byte ptr [rax], 9
    je .Linclude_success
    jmp .Linclude_invalid

# Return the unquoted path start in RDI and its nonzero count in EDX.
native_pack_operand:
    sub rsp, 8
    call native_trim
    lea rsp, [rsp + 8]
    lea rax, [rdi + 2]
    cmp rax, rsi
    jae .Linclude_invalid
    cmp byte ptr [rdi], '"'
    jne .Linclude_invalid
    cmp byte ptr [rsi - 1], '"'
    jne .Linclude_invalid
    inc rdi
    dec rsi
    mov rdx, rsi
    sub rdx, rdi
    cmp rdx, NAS_INCLUDE_PATH_BYTES
    ja .Linclude_invalid
    mov rcx, rdx
    mov al, '"'
    push rdi
    repne scasb
    pop rdi
    je .Linclude_invalid
    jmp .Linclude_success

# Both leading-slash spellings denote the same validated pack member.
native_incbin_normalize:
    cmp byte ptr [rdi], '/'
    jne .Lincbin_normalized
    inc edi
    dec edx
.Lincbin_normalized:
    ret

.ifndef INVARIANT_NATIVE_KERNEL
# Split a horizontal token at whitespace or comma. RDX is its end.
native_macro_token:
    mov rdx, rdi
.Lmacro_token_next:
    cmp rdx, rsi
    jae .Lmacro_token_done
    mov al, [rdx]
    cmp al, ' '
    je .Lmacro_token_done
    cmp al, 9
    je .Lmacro_token_done
    cmp al, ','
    je .Lmacro_token_done
    inc rdx
    jmp .Lmacro_token_next
.Lmacro_token_done:
    ret

# Find .macro/.endm even in a dormant conditional arm. RAX is the
# operand start, EDX is 1 for .macro, 2 for .endm, or zero otherwise.
native_macro_control:
    xor edx, edx
    cmp byte ptr [rdi], '.'
    jne .Lmacro_control_return
    push rdi
    push rsi
    sub rsp, 8
    inc rdi
    call native_macro_token
    mov [rsp], rdx
    cmp rdx, rsi
    jae .Lmacro_control_key
    cmp byte ptr [rdx], ','
    je .Lmacro_control_unknown
.Lmacro_control_key:
    mov rsi, rdx
    call native_mnemonic_key
    jc .Lmacro_control_unknown
    mov edx, 1
    movabs rcx, 0x6f7263616d  # macro
    cmp rax, rcx
    je .Lmacro_control_known
    inc edx
    cmp eax, 0x6d646e65  # endm
    jne .Lmacro_control_unknown
.Lmacro_control_known:
    # Key packing zero-pads. An embedded NUL cannot end a directive.
    mov rax, [rsp]
    sub rax, [rsp + 16]
    mov ecx, 7
    sub ecx, edx
    cmp eax, ecx
    je .Lmacro_control_restore
.Lmacro_control_unknown:
    xor edx, edx
.Lmacro_control_restore:
    pop rax
    pop rsi
    pop rdi
.Lmacro_control_return:
    ret

# Exact case-sensitive match. R10 points to the selected record.
native_macro_find:
    push rdi
    push rsi
    mov edx, esi
    sub edx, edi
    lea r10, [r12 + NAS_MACRO_TABLE]
    mov r11d, [r12 + NAS_MACRO_COUNT]
.Lmacro_find_next:
    test r11d, r11d
    jz .Lmacro_find_missing
    mov esi, [r10]
    mov ecx, [r10 + 4]
    sub ecx, esi
    cmp ecx, edx
    jne .Lmacro_find_advance
    mov rdi, [rsp + 8]
    repe cmpsb
    je .Lmacro_find_found
.Lmacro_find_advance:
    add r10, NAS_MACRO_STRIDE
    dec r11d
    jmp .Lmacro_find_next
.Lmacro_find_missing:
    stc
    jmp .Lmacro_find_return
.Lmacro_find_found:
    clc
.Lmacro_find_return:
    pop rsi
    pop rdi
    ret

# Read up to four comma-separated arguments or parameter names. R8
# points to pairs of counted spans. R9D is nonzero for parameter names.
native_macro_list:
    push rbx
    push rbp
    push r14
    push r15
    sub rsp, 8
    mov rbx, r8
    mov ebp, r9d
    mov r14, rsi
    xor r15d, r15d
    call native_trim
    cmp rdi, rsi
    je .Lmacro_list_done
.Lmacro_list_item:
    cmp r15d, 4
    jae .Lmacro_list_bad
    call native_macro_token
    mov rsi, rdx
    call native_identifier
    jc .Lmacro_list_numeric
    cmp rax, rsi
    jne .Lmacro_list_bad
    sub rax, rdi
    cmp rax, NAS_SYMBOL_BYTES
    ja .Lmacro_list_bad
    test ebp, ebp
    jz .Lmacro_list_record
    # Names in the same parameter list must be distinct.
    xor r10d, r10d
.Lmacro_list_duplicate:
    cmp r10d, r15d
    jae .Lmacro_list_record
    mov eax, [rbx + r10 * 8 + 4]
    sub eax, [rbx + r10 * 8]
    mov edx, esi
    sub edx, edi
    cmp eax, edx
    jne .Lmacro_list_next_name
    mov r8, rdi
    mov r9, rsi
    mov edi, [rbx + r10 * 8]
    mov rsi, r8
    mov ecx, eax
    repe cmpsb
    mov rdi, r8
    mov rsi, r9
    je .Lmacro_list_bad
.Lmacro_list_next_name:
    inc r10d
    jmp .Lmacro_list_duplicate
.Lmacro_list_numeric:
    test ebp, ebp
    jnz .Lmacro_list_bad
    call native_macro_integer
    jc .Lmacro_list_bad
.Lmacro_list_record:
    mov [rbx + r15 * 8], edi
    mov [rbx + r15 * 8 + 4], esi
    inc r15d
    mov rdi, rsi
    mov rsi, r14
    call native_trim
    cmp rdi, rsi
    je .Lmacro_list_done
    cmp byte ptr [rdi], ','
    jne .Lmacro_list_bad
    inc rdi
    call native_trim
    cmp rdi, rsi
    jb .Lmacro_list_item
.Lmacro_list_bad:
    stc
    jmp .Lmacro_list_return
.Lmacro_list_done:
    mov eax, r15d
    clc
.Lmacro_list_return:
    lea rsp, [rsp + 8]
    pop r15
    pop r14
    pop rbp
    pop rbx
    ret

# Validate an attached integer token without assigning an operand width.
native_macro_integer:
    mov rax, rdi
    cmp rax, rsi
    jae .Lmacro_integer_bad
    cmp byte ptr [rax], '+'
    je .Lmacro_integer_sign
    cmp byte ptr [rax], '-'
    jne .Lmacro_integer_base
.Lmacro_integer_sign:
    inc rax
.Lmacro_integer_base:
    xor edx, edx
    lea rcx, [rax + 2]
    cmp rcx, rsi
    ja .Lmacro_integer_digits
    mov cx, [rax]
    or ch, 32
    cmp cx, 0x7830
    jne .Lmacro_integer_digits
    add rax, 2
    inc edx
.Lmacro_integer_digits:
    cmp rax, rsi
    jae .Lmacro_integer_bad
.Lmacro_integer_next:
    mov cl, [rax]
    sub cl, '0'
    cmp cl, 9
    jbe .Lmacro_integer_advance
    test edx, edx
    jz .Lmacro_integer_bad
    or cl, 32
    sub cl, 'a' - '0'
    cmp cl, 5
    ja .Lmacro_integer_bad
.Lmacro_integer_advance:
    inc rax
    cmp rax, rsi
    jb .Lmacro_integer_next
    clc
    ret
.Lmacro_integer_bad:
    stc
    ret

# Find the formal immediately after a backslash in RDI..RSI. RAX is
# its exclusive end; R10D is its index. RBP points to the definition.
native_macro_parameter:
    sub rsp, 8
    call native_identifier
    lea rsp, [rsp + 8]
    jc .Lmacro_parameter_missing
    mov edx, eax
    sub edx, edi
    mov r11, rdi
    mov r8, rsi
    xor r10d, r10d
.Lmacro_parameter_match:
    cmp r10d, [rbp + 48]
    jae .Lmacro_parameter_missing
    mov esi, [rbp + r10 * 8 + 16]
    mov ecx, [rbp + r10 * 8 + 20]
    sub ecx, esi
    cmp ecx, edx
    jne .Lmacro_parameter_next
    mov rdi, r11
    repe cmpsb
    je .Lmacro_parameter_found
.Lmacro_parameter_next:
    inc r10d
    jmp .Lmacro_parameter_match
.Lmacro_parameter_missing:
    stc
    ret
.Lmacro_parameter_found:
    mov rsi, r8
    clc
    ret

# Process a complete definition as one unit. R8D requests registration
# in the include prepass; both assembly passes just skip its raw lines.
# Preserve ordinary RDI..RSI lines, and advance R13 over consumed bodies.
native_macro_block:
    push rbp
    push r15
    sub rsp, 24
    mov [rsp + 8], rsi
    mov r15d, r8d
    call native_macro_control
    test edx, edx
    jz .Lmacro_block_ordinary
    cmp edx, 1
    jne .Lmacro_block_bad
    xor ebp, ebp
    test r15d, r15d
    jz .Lmacro_body_line
    mov edx, [r12 + NAS_CONDITION_DEPTH]
    test edx, edx
    jz .Lmacro_declare
    test byte ptr [r12 + NAS_CONDITION_FRAMES + rdx - 1], NAS_CONDITION_ACTIVE
    jz .Lmacro_body_line
.Lmacro_declare:
    mov rdi, rax
    call native_trim
    call native_identifier
    jc .Lmacro_block_bad
    mov [rsp], rax
    mov rsi, rax
    sub rax, rdi
    cmp rax, NAS_SYMBOL_BYTES
    ja .Lmacro_block_bad
    call native_macro_find
    jnc .Lmacro_block_bad
    mov ecx, [r12 + NAS_MACRO_COUNT]
    cmp ecx, NAS_MACRO_LIMIT
    jae .Lmacro_block_bad
    shl ecx, 6
    lea rbp, [r12 + NAS_MACRO_TABLE + rcx]
    mov [rbp], edi
    mov [rbp + 4], esi
    mov [rbp + 8], r13d
    mov rdi, [rsp]
    mov rsi, [rsp + 8]
    cmp rdi, rsi
    jae .Lmacro_formals
    cmp byte ptr [rdi], ' '
    je .Lmacro_formals
    cmp byte ptr [rdi], 9
    jne .Lmacro_block_bad
.Lmacro_formals:
    lea r8, [rbp + 16]
    mov r9d, 1
    call native_macro_list
    jc .Lmacro_block_bad
    mov [rbp + 48], eax
.Lmacro_body_line:
    cmp r13, r14
    jae .Lmacro_block_bad
    mov [rsp], r13
    call native_read_line
    cmp rdi, rsi
    je .Lmacro_body_line
    call native_macro_control
    cmp edx, 2
    je .Lmacro_body_end
    test edx, edx
    jnz .Lmacro_block_bad
    test rbp, rbp
    jz .Lmacro_body_line
    # A body may contain instructions and unique local label definitions.
    call native_line_label
    jnc .Lmacro_block_bad
    cmp byte ptr [rdi], '.'
    jne .Lmacro_body_opcode
    call native_label
    jc .Lmacro_block_bad
    lea rdx, [rax + 3]
    cmp rdx, rsi
    jne .Lmacro_block_bad
    cmp word ptr [rax], 0x405c  # \@
    jne .Lmacro_block_bad
    cmp byte ptr [rax + 2], ':'
    je .Lmacro_body_line
    jmp .Lmacro_block_bad
.Lmacro_body_opcode:
    call native_macro_token
    mov [rsp + 8], rsi
    mov [rsp + 16], rdx
    cmp rdx, rsi
    jae .Lmacro_body_identifier
    cmp byte ptr [rdx], ','
    je .Lmacro_block_bad
.Lmacro_body_identifier:
    mov rsi, rdx
    call native_identifier
    jc .Lmacro_block_bad
    cmp rax, rsi
    jne .Lmacro_block_bad
    call native_mnemonic_key
    jc .Lmacro_block_bad
    lea rdx, [rip + native_mnemonics]
.Lmacro_body_mnemonic:
    cmp qword ptr [rdx], 0
    je .Lmacro_block_bad
    cmp rax, [rdx]
    je .Lmacro_body_operands
    add rdx, 12
    jmp .Lmacro_body_mnemonic
.Lmacro_body_operands:
    cmp byte ptr [rdx + 8], 10
    jb .Lmacro_body_operand_span
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Lmacro_body_operand_span
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lmacro_block_bad
.Lmacro_body_operand_span:
    mov rdi, [rsp + 16]
    mov rsi, [rsp + 8]
.Lmacro_body_scan:
    cmp rdi, rsi
    jae .Lmacro_body_line
    mov al, [rdi]
    inc rdi
    cmp al, 92
    jne .Lmacro_body_scan
    cmp rdi, rsi
    jae .Lmacro_block_bad
    cmp byte ptr [rdi], '@'
    jne .Lmacro_body_formal
    inc rdi
    jmp .Lmacro_body_scan
.Lmacro_body_formal:
    call native_macro_parameter
    jc .Lmacro_block_bad
    mov rdi, rax
    jmp .Lmacro_body_scan
.Lmacro_body_end:
    mov rdi, rax
    call native_trim
    cmp rdi, rsi
    jne .Lmacro_block_bad
    test rbp, rbp
    jz .Lmacro_body_done
    mov eax, [rsp]
    mov [rbp + 12], eax
    inc dword ptr [r12 + NAS_MACRO_COUNT]
.Lmacro_body_done:
    mov eax, 1
    jmp .Lmacro_block_return
.Lmacro_block_ordinary:
    xor eax, eax
.Lmacro_block_return:
    clc
    jmp .Lmacro_block_pop
.Lmacro_block_bad:
    stc
.Lmacro_block_pop:
    lea rsp, [rsp + 24]
    pop r15
    pop rbp
    ret

# Expand one registered macro into fixed scratch. Inputs are R10 record
# and RDI..RSI operand span. Returns EBX count, EDX scratch start, or CF.
native_macro_expand:
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 56
    mov rbp, r10
    lea r8, [rsp]
    xor r9d, r9d
    call native_macro_list
    jc .Lmacro_expand_bad
    cmp eax, [rbp + 48]
    jne .Lmacro_expand_bad
    mov r13d, [rbp + 8]
    mov r14d, [rbp + 12]
    lea r15, [r12 + NAS_MACRO_TEXT]
.Lmacro_expand_line:
    cmp r13, r14
    jae .Lmacro_expand_done
    call native_read_line
    cmp rdi, rsi
    je .Lmacro_expand_line
    mov [rsp + 32], rsi
.Lmacro_expand_byte:
    lea rax, [r12 + NAS_MACRO_TEXT + NAS_MACRO_TEXT_BYTES]
    cmp r15, rax
    jae .Lmacro_expand_bad
    cmp rdi, rsi
    je .Lmacro_expand_newline
    mov al, [rdi]
    inc rdi
    cmp al, 92
    je .Lmacro_expand_parameter
    mov [r15], al
    inc r15
    jmp .Lmacro_expand_byte
.Lmacro_expand_newline:
    mov byte ptr [r15], 10
    inc r15
    jmp .Lmacro_expand_line
.Lmacro_expand_parameter:
    cmp rdi, rsi
    jae .Lmacro_expand_bad
    cmp byte ptr [rdi], '@'
    je .Lmacro_expand_unique
    call native_macro_parameter
    jc .Lmacro_expand_bad
    mov [rsp + 40], rax
    mov esi, [rsp + r10 * 8]
    mov ecx, [rsp + r10 * 8 + 4]
    sub ecx, esi
    lea rax, [r15 + rcx]
    lea rdx, [r12 + NAS_MACRO_TEXT + NAS_MACRO_TEXT_BYTES]
    cmp rax, rdx
    ja .Lmacro_expand_bad
    mov rdi, r15
    rep movsb
    mov r15, rdi
    mov rdi, [rsp + 40]
    mov rsi, [rsp + 32]
    jmp .Lmacro_expand_byte
.Lmacro_expand_unique:
    # Expand the zero-based invocation number within the 128-expansion cap.
    inc rdi
    mov eax, [r12 + NAS_MACRO_EXPANSIONS]
    dec eax
    mov ecx, 1
    cmp eax, 10
    jb .Lmacro_expand_counted
    inc ecx
    cmp eax, 100
    jb .Lmacro_expand_counted
    inc ecx
.Lmacro_expand_counted:
    lea r9, [r15 + rcx]
    lea rdx, [r12 + NAS_MACRO_TEXT + NAS_MACRO_TEXT_BYTES]
    cmp r9, rdx
    ja .Lmacro_expand_bad
    mov r15, r9
    mov r8d, 10
.Lmacro_expand_digit:
    xor edx, edx
    div r8d
    add dl, '0'
    dec r9
    mov [r9], dl
    dec ecx
    jnz .Lmacro_expand_digit
    jmp .Lmacro_expand_byte
.Lmacro_expand_done:
    lea edx, [r12 + NAS_MACRO_TEXT]
    mov ebx, r15d
    sub ebx, edx
    clc
    jmp .Lmacro_expand_return
.Lmacro_expand_bad:
    stc
.Lmacro_expand_return:
    lea rsp, [rsp + 56]
    pop r15
    pop r14
    pop r13
    pop rbp
    ret

.endif
# Record active constants in source order using the same implementation
# as the assembly passes. Earlier scanned bytes never move during splicing.
native_include_definition:
    sub rsp, 8
    call native_line_label
    jc .Linclude_definition_token
    mov rdi, rax
    call native_trim
.Linclude_definition_token:
    lea rax, [rdi + 4]
    cmp rax, rsi
    ja .Linclude_definition_skip
    mov edx, [rdi]
    or edx, 0x20202020
    cmp edx, 0x7571652e  # .equ
    jne .Linclude_definition_skip
    mov rdi, rax
    cmp rdi, rsi
    je .Linclude_definition_record
    cmp byte ptr [rdi], ' '
    je .Linclude_definition_record
    cmp byte ptr [rdi], 9
    jne .Linclude_definition_skip
.Linclude_definition_record:
    lea rsp, [rsp + 8]
    jmp native_record_constant
.Linclude_definition_skip:
    lea rsp, [rsp + 8]
    clc
    ret

# Load the auxiliary once. EAX is the validated member count or zero
# for an ordinary file, whose byte count remains in EBX.
native_load_include_aux:
    sub rsp, 8
    call native_read_auxiliary
    jc .Lload_include_aux_return
    cmp ebx, 8
    jb .Lload_include_direct
    movabs rax, NAS_INCLUDE_PACK_MAGIC
    cmp [NAS_OUTPUT], rax
    jne .Lload_include_direct
    call native_validate_include_pack
    jc .Lload_include_aux_return
    mov [r12 + NAS_INCLUDE_PACK_COUNT], eax
    jmp .Lload_include_aux_return
.Lload_include_direct:
    xor eax, eax
.Lload_include_aux_return:
    lea rsp, [rsp + 8]
    ret

# Read only the one explicitly granted auxiliary handle. A complete
# source pack may use all four staging pages even for legacy output.
native_read_auxiliary:
    sub rsp, 8
    mov rdi, [r12 + NAS_AUX_HANDLE]
    test rdi, rdi
    jz .Linclude_read_invalid
    xor ebx, ebx
.Linclude_read_page:
    mov esi, ebx
    lea edx, [rbx + NAS_OUTPUT]
    mov r10d, NAS_SOURCE_BYTES
    sub r10d, ebx
    mov eax, NAS_PAGE_BYTES
    cmp r10d, eax
    cmova r10d, eax
    call native_read_owned
    jc .Linclude_read_invalid
    add ebx, eax
    cmp eax, r10d
    jb .Linclude_read_success
    cmp ebx, NAS_SOURCE_BYTES
    jb .Linclude_read_page
    mov esi, ebx
    lea edx, [r12 + NAS_AUX_PROBE]
    mov r10d, 1
    call native_read_owned
    jc .Linclude_read_invalid
    test eax, eax
    jnz .Linclude_read_invalid
.Linclude_read_success:
    clc
    jmp .Linclude_read_return
.Linclude_read_invalid:
    stc
.Linclude_read_return:
    lea rsp, [rsp + 8]
    ret

# Once the pack is validated, matching the complete normalized spelling
# against a stored path also verifies the canonical path syntax.
native_find_include_entry:
    mov r11d, [r12 + NAS_INCLUDE_PATH_START]
    mov edx, [r12 + NAS_INCLUDE_PATH_LENGTH]
    xor r8d, r8d
    cmp byte ptr [r11], '/'
    je .Linclude_lookup
    inc edx
    inc r8d
.Linclude_lookup:
    mov r9d, [r12 + NAS_INCLUDE_PACK_COUNT]
    mov r10d, NAS_OUTPUT + NAS_INCLUDE_PACK_HEADER
.Linclude_lookup_entry:
    movzx ecx, word ptr [r10 + 2]
    cmp ecx, edx
    jne .Linclude_lookup_next
    sub ecx, r8d
    movzx edi, word ptr [r10]
    lea edi, [rdi + r8 + NAS_OUTPUT]
    mov esi, r11d
    repe cmpsb
    je .Linclude_success
.Linclude_lookup_next:
    add r10d, NAS_INCLUDE_PACK_ENTRY
    dec r9d
    jnz .Linclude_lookup_entry
    jmp .Linclude_invalid

# Reject noncanonical packs before any entry can supply source. EBX is
# the actual size. R14D advances over the only permitted payload layout.
native_validate_include_pack:
    push rbp
    push r13
    push r14
    push r15
    sub rsp, 8
    cmp ebx, NAS_INCLUDE_PACK_HEADER
    jb .Linclude_pack_bad
    cmp [NAS_OUTPUT + 12], ebx
    jne .Linclude_pack_bad
    cmp word ptr [NAS_OUTPUT + 10], 0
    jne .Linclude_pack_bad
    movzx ebp, word ptr [NAS_OUTPUT + 8]
    lea eax, [rbp - 1]
    cmp eax, NAS_INCLUDE_PACK_LIMIT - 1
    ja .Linclude_pack_bad
    lea r14d, [rbp * NAS_INCLUDE_PACK_ENTRY + NAS_INCLUDE_PACK_HEADER]
    cmp r14d, ebx
    ja .Linclude_pack_bad
    mov r13d, NAS_OUTPUT + NAS_INCLUDE_PACK_HEADER
    lea r15d, [r14 + NAS_OUTPUT]
.Linclude_pack_record:
    movzx edx, word ptr [r13]
    cmp edx, r14d
    jne .Linclude_pack_bad
    movzx esi, word ptr [r13 + 2]
    lea eax, [rsi - 1]
    cmp eax, NAS_INCLUDE_PATH_BYTES - 1
    ja .Linclude_pack_bad
    add r14d, esi
    movzx eax, word ptr [r13 + 4]
    cmp eax, r14d
    jne .Linclude_pack_bad
    movzx eax, word ptr [r13 + 6]
    add r14d, eax
    cmp r14d, ebx
    ja .Linclude_pack_bad
    lea edi, [rdx + NAS_OUTPUT]
    call native_validate_include_path
    jc .Linclude_pack_bad

    cmp r13d, NAS_OUTPUT + NAS_INCLUDE_PACK_HEADER
    je .Linclude_pack_next
    movzx edi, word ptr [r13]
    add edi, NAS_OUTPUT
    movzx esi, word ptr [r13 - NAS_INCLUDE_PACK_ENTRY]
    add esi, NAS_OUTPUT
    movzx r8d, word ptr [r13 + 2]
    movzx r9d, word ptr [r13 - NAS_INCLUDE_PACK_ENTRY + 2]
    mov ecx, r9d
    cmp ecx, r8d
    cmova ecx, r8d
    repe cmpsb
    jb .Linclude_pack_next
    jne .Linclude_pack_bad
    cmp r9d, r8d
    jae .Linclude_pack_bad
.Linclude_pack_next:
    add r13d, NAS_INCLUDE_PACK_ENTRY
    cmp r13d, r15d
    jb .Linclude_pack_record
    cmp r14d, ebx
    jne .Linclude_pack_bad
    mov eax, ebp
    clc
    jmp .Linclude_pack_return
.Linclude_pack_bad:
    stc
.Linclude_pack_return:
    lea rsp, [rsp + 8]
    pop r15
    pop r14
    pop r13
    pop rbp
    ret

# Validate one bounded absolute volume path without reading past it.
native_validate_include_path:
    cmp byte ptr [rdi], '/'
    jne .Linclude_invalid
    lea rdx, [rdi + rsi]
    inc rdi
    xor r8d, r8d
.Linclude_path_component:
    inc r8d
    cmp r8d, 8
    ja .Linclude_invalid
    mov rsi, rdi
.Linclude_path_character:
    cmp rdi, rdx
    jae .Linclude_path_component_end
    mov al, [rdi]
    cmp al, '/'
    je .Linclude_path_component_end
    cmp al, 0x21
    jb .Linclude_invalid
    cmp al, 0x7e
    ja .Linclude_invalid
    cmp al, 92
    je .Linclude_invalid
    cmp al, '"'
    je .Linclude_invalid
    inc rdi
    jmp .Linclude_path_character
.Linclude_path_component_end:
    mov rcx, rdi
    sub rcx, rsi
    lea eax, [rcx - 1]
    cmp eax, 30
    ja .Linclude_invalid
    cmp byte ptr [rsi], '.'
    jne .Linclude_path_next
    cmp ecx, 1
    je .Linclude_invalid
    cmp ecx, 2
    jne .Linclude_path_next
    cmp byte ptr [rsi + 1], '.'
    je .Linclude_invalid
.Linclude_path_next:
    cmp rdi, rdx
    je .Linclude_success
    inc rdi
    jmp .Linclude_path_component
.endif

# Use R13 for the source cursor, R14 for its end, and R15 for the output
# cursor. The first pass records labels and sizes. Only the second emits.
native_pass:
    push rbx
    push r13
    push r14
    push r15
    sub rsp, 8
.ifdef INVARIANT_NATIVE_INCLUDE
    mov eax, [r12 + NAS_CONST_BASE]
    mov [r12 + NAS_CONST_END], eax
    mov dword ptr [r12 + NAS_CONDITION_DEPTH], 0
.else
    mov dword ptr [r12 + NAS_CONST_END], NAS_METADATA + NAS_CONSTANTS
.endif
    mov r13d, [r12 + NAS_SOURCE_START]
    mov r14, [r12 + NAS_SOURCE_END]
    mov r15d, [r12 + NAS_CODE_START]
.Lnext_line:
    cmp r13, r14
    jae .Lpass_success
    call native_read_line
    cmp rdi, rsi
    je .Lnext_line
.ifdef INVARIANT_NATIVE_INCLUDE
.ifndef INVARIANT_NATIVE_KERNEL
    xor r8d, r8d
    call native_macro_block
    jc .Lpass_error
    test eax, eax
    jnz .Lnext_line
.endif
    call native_condition_line
    jc .Lpass_error
    test eax, eax
    jnz .Lnext_line
.endif

.ifdef INVARIANT_NATIVE_INCLUDE
    call native_line_label
    jc .Lparse_instruction
.else
    # A label may be followed by horizontal whitespace before its colon.
    call native_label
    jc .Lparse_instruction
    mov rdx, rax
.Llabel_space:
    cmp rax, rsi
    jae .Lparse_instruction
    mov cl, [rax]
    cmp cl, ' '
    je .Llabel_space_next
    cmp cl, 9
    jne .Lcheck_colon
.Llabel_space_next:
    inc rax
    jmp .Llabel_space
.Lcheck_colon:
    cmp cl, ':'
    jne .Lparse_instruction
    inc rax
.endif
    mov [rsp], rax
    mov rbx, rsi
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Llabel_recorded

    mov rsi, rdx
    call native_register
    jnc .Lpass_error
    call native_resolve_label
    jnc .Lpass_error
    mov r10, [r12 + NAS_LABEL_END]
    cmp r10, NAS_METADATA + NAS_DECLARATIONS
    jae .Lpass_error
    mov [r10], rdi
    sub rsi, rdi
    mov [r10 + 8], esi
    mov [r10 + 12], r15d
    add r10, NAS_LABEL_STRIDE
    mov [r12 + NAS_LABEL_END], r10
.Llabel_recorded:
    mov rdi, [rsp]
    mov rsi, rbx
    call native_trim
    cmp rdi, rsi
    je .Lnext_line

.Lparse_instruction:
    mov rcx, rsi
    mov rdx, rdi
.Lscan_mnemonic:
    cmp rdx, rcx
    jae .Lmnemonic_end
    mov al, [rdx]
    cmp al, ' '
    je .Lmnemonic_end
    cmp al, 9
    je .Lmnemonic_end
    inc rdx
    jmp .Lscan_mnemonic
.Lmnemonic_end:
    mov rsi, rdx
.Lskip_operand_space:
    cmp rdx, rcx
    jae .Lmnemonic_ready
    mov al, [rdx]
    cmp al, ' '
    je .Loperand_space_next
    cmp al, 9
    jne .Lmnemonic_ready
.Loperand_space_next:
    inc rdx
    jmp .Lskip_operand_space
.Lmnemonic_ready:
    cmp byte ptr [rdi], '.'
    je .Lparse_directive
    xor r8d, r8d
    cmp dword ptr [r12 + NAS_PASS], 1
    cmovne r8, r15
    call native_encode
    jc .Lpass_error
    dec rax
    cmp rax, NAS_INSTRUCTION_BYTES - 1
    ja .Lpass_error
    lea r15, [r15 + rax + 1]
    cmp r15d, [r12 + NAS_OUTPUT_LIMIT]
    ja .Lpass_error
    jmp .Lnext_line

.Lparse_directive:
    mov rax, rsi
    sub rax, rdi
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp eax, 13
    je .Lraw_intel
    cmp eax, 8
    je .Lcheck_p2align
    cmp eax, 7
    jne .Ldirective_size
    mov r8d, [rdi + 1]
    or r8d, 0x20202020
    cmp r8d, 0x696c6162  # bali
    jne .Lmaybe_incbin
    movzx r8d, word ptr [rdi + 5]
    or r8w, 0x2020
    cmp r8w, 0x6e67  # gn
    jne .Lpass_error
    xor r8d, r8d
    jmp .Lalignment_directive
.Lmaybe_incbin:
    mov rsi, rcx
    call native_incbin_token
    jc .Ldirective_size_seven
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Lpass_binary_allowed
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Lpass_error
.Lpass_binary_allowed:
    mov rdi, rdx
    call native_emit_incbin
    jc .Lpass_error
    jmp .Lnext_line
.Ldirective_size_seven:
    mov eax, 7
    jmp .Ldirective_size
.Lcheck_p2align:
    mov r8d, [rdi + 1]
    or r8d, 0x20202020
    cmp r8d, 0x6c613270  # p2al
    jne .Lpass_error
    mov r8d, [rdi + 4]
    or r8d, 0x20202020
    cmp r8d, 0x6e67696c  # lign
    jne .Lpass_error
    mov r8d, 1
.Lalignment_directive:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    jne .Lalignment_allowed
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lpass_error
.Lalignment_allowed:
    mov rdi, rdx
    mov rsi, rcx
    call native_alignment
    jc .Lpass_error
    jmp .Lnext_line
.Lraw_intel:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    jne .Lpass_error
    cmp dword ptr [rdi + 1], 0x65746e69  # inte
    jne .Lpass_error
    cmp dword ptr [rdi + 5], 0x79735f6c  # l_sy
    jne .Lpass_error
    cmp dword ptr [rdi + 9], 0x7861746e  # ntax
    jne .Lpass_error
    lea rax, [rdx + 8]
    cmp rax, rcx
    jne .Lpass_error
    movabs rax, 0x7869666572706f6e  # noprefix
    cmp [rdx], rax
    jne .Lpass_error
    jmp .Lnext_line
.Ldirective_size:
.endif
    cmp eax, 4
    je .Lconstant_directive
    cmp eax, 5
    je .Ldata_directive
    cmp eax, 6
    je .Ldata_or_entry
    cmp eax, 7
    jne .Lpass_error
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    jne .Lpass_error
    mov eax, [rdi + 1]
    or eax, 0x20202020
    movzx r9d, word ptr [rdi + 5]
    or r9w, 0x2020
    xor r8d, r8d
    cmp eax, 0x626f6c67  # glob
    jne .Lcheck_extern
    cmp r9w, 0x6c61     # al
    jne .Lpass_error
    jmp .Lsymbol_directive
.Lcheck_extern:
    cmp eax, 0x65747865  # exte
    jne .Lpass_error
    cmp r9w, 0x6e72     # rn
    jne .Lpass_error
    mov r8d, NAS_IMPORT
.Lsymbol_directive:
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Lnext_line
    mov rdi, rdx
    mov rsi, rcx
    call native_record_declaration
    jc .Lpass_error
    jmp .Lnext_line

.Lconstant_directive:
    movzx eax, word ptr [rdi + 1]
    or ax, 0x2020
.ifdef INVARIANT_NATIVE_KERNEL
    cmp ax, 0x6573  # se
    je .Llayout_constant_directive
.endif
    cmp ax, 0x7165  # eq
    jne .Lpass_error
    mov al, [rdi + 3]
    or al, 0x20
    cmp al, 'u'
    jne .Lpass_error
    mov rdi, rdx
    mov rsi, rcx
    call native_record_constant
    jc .Lpass_error
    jmp .Lnext_line
.ifdef INVARIANT_NATIVE_KERNEL
.Llayout_constant_directive:
    mov al, [rdi + 3]
    or al, 0x20
    cmp al, 't'
    jne .Lpass_error
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lpass_error
    mov rdi, rdx
    mov rsi, rcx
    call native_record_layout_constant
    jc .Lpass_error
    jmp .Lnext_line
.endif

.Ldata_or_entry:
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x69637361  # asci
    je .Lstring_directive
    cmp eax, 0x726f6873  # shor
    jne .Lentry_directive
    mov al, [rdi + 5]
    or al, 0x20
    cmp al, 't'
    jne .Lpass_error
    jmp .Ldata_word

.Lstring_directive:
    mov al, [rdi + 5]
    or al, 0x20
    xor r8d, r8d
    cmp al, 'i'
    je .Lstring_fields
    cmp al, 'z'
    jne .Lpass_error
    inc r8d
.Lstring_fields:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
.ifdef INVARIANT_NATIVE_INCLUDE
    jne .Lstring_allowed
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lpass_error
.Lstring_allowed:
.else
    je .Lpass_error
.endif
    mov rdi, rdx
    mov rsi, rcx
    call native_string_fields
    jc .Lpass_error
    jmp .Lnext_line

.Ldata_directive:
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x6f72657a  # zero
    je .Lzero_directive
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp eax, 0x74786574  # text
    jne .Lordinary_data
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    jne .Lpass_error
    cmp rcx, rdx
    jne .Lpass_error
    jmp .Lnext_line
.Lordinary_data:
.endif
    mov r8d, 1
    cmp eax, 0x65747962  # byte
    je .Ldata_fields
    cmp eax, 0x64726f77  # word
    je .Ldata_word
    mov r8d, 4
    cmp eax, 0x676e6f6c  # long
    je .Ldata_fields
    mov r8d, 8
    cmp eax, 0x64617571  # quad
    jne .Lpass_error
    jmp .Ldata_fields
.Ldata_word:
    mov r8d, 2
.Ldata_fields:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
.ifdef INVARIANT_NATIVE_INCLUDE
    jne .Ldata_fields_allowed
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Lpass_error
.Ldata_fields_allowed:
.else
    je .Lpass_error
.endif
    mov rdi, rdx
    mov rsi, rcx
    call native_data_fields
    jc .Lpass_error
    jmp .Lnext_line

.Lzero_directive:
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
.ifdef INVARIANT_NATIVE_INCLUDE
    jne .Lzero_allowed
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lpass_error
.Lzero_allowed:
.else
    je .Lpass_error
.endif
    mov rdi, rdx
    mov rsi, rcx
    call native_eval_constant
    jc .Lpass_error
    mov ecx, [r12 + NAS_OUTPUT_LIMIT]
    sub rcx, r15
    cmp rax, rcx
    ja .Lpass_error
    lea r8, [r15 + rax]
    cmp dword ptr [r12 + NAS_PASS], 1
    je .Lzero_advance
    mov rdi, r15
    mov rcx, rax
    xor eax, eax
    rep stosb
.Lzero_advance:
    mov r15, r8
    jmp .Lnext_line

.Lentry_directive:
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x72746e65  # entr
    jne .Lpass_error
    mov al, [rdi + 5]
    or al, 0x20
    cmp al, 'y'
    jne .Lpass_error
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Lnext_line
    cmp qword ptr [r12 + NAS_ENTRY_START], 0
    jne .Lpass_error
    mov rdi, rdx
    mov rsi, rcx
    call native_label
    jc .Lpass_error
    cmp rax, rsi
    jne .Lpass_error
    mov [r12 + NAS_ENTRY_START], rdi
    mov [r12 + NAS_ENTRY_END], rsi
    jmp .Lnext_line

.Lpass_success:
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_CONDITION_DEPTH], 0
    jne .Lpass_error
.endif
    mov rax, r15
    clc
    jmp .Lpass_leave
.Lpass_error:
    stc
.Lpass_leave:
    lea rsp, [rsp + 8]
    pop r15
    pop r14
    pop r13
    pop rbx
    ret

.ifdef INVARIANT_NATIVE_INCLUDE
# The prepass resolved the path against the granted pack. Pass two
# rechecks the same owned handle and streams just the recorded bytes.
native_emit_incbin:
    sub rsp, 8
    cmp dword ptr [r12 + NAS_INCBIN_USED], 0
    je .Lincbin_emit_bad
    call native_pack_operand
    jc .Lincbin_emit_bad
    call native_incbin_normalize
    mov r11d, edi
    lea r9, [r12 + NAS_INCBIN_CACHE]
    mov r8d, NAS_INCLUDE_PACK_LIMIT
.Lincbin_find_cached:
    cmp edx, [r9 + 4]
    jne .Lincbin_next_cached
    mov edi, [r9]
    mov esi, r11d
    mov ecx, edx
    repe cmpsb
    je .Lincbin_emit_found
.Lincbin_next_cached:
    add r9, NAS_INCBIN_STRIDE
    dec r8d
    jnz .Lincbin_find_cached
    jmp .Lincbin_emit_bad
.Lincbin_emit_found:
    movzx esi, word ptr [r9 + 8]
    movzx ecx, word ptr [r9 + 10]
    lea r8, [r15 + rcx]
    cmp r8d, [r12 + NAS_OUTPUT_LIMIT]
    ja .Lincbin_emit_bad
    cmp dword ptr [r12 + NAS_PASS], 1
    jne .Lincbin_read_next
    mov r15, r8
.Lincbin_read_next:
    cmp r15, r8
    je .Lincbin_emit_done
    mov r10d, r15d
    and r10d, NAS_PAGE_BYTES - 1
    neg r10d
    add r10d, NAS_PAGE_BYTES
    mov eax, r8d
    sub eax, r15d
    cmp r10d, eax
    cmova r10d, eax
    mov rdi, [r12 + NAS_AUX_HANDLE]
    mov edx, r15d
    call native_read_owned
    jc .Lincbin_emit_bad
    cmp eax, r10d
    jne .Lincbin_emit_bad
    add r15, rax
    add esi, eax
    jmp .Lincbin_read_next
.Lincbin_emit_bad:
    stc
    jmp .Lincbin_emit_return
.Lincbin_emit_done:
    clc
.Lincbin_emit_return:
    lea rsp, [rsp + 8]
    ret

# Inspect one unlabelled line before the ordinary parser. Keep its span
# intact. Return 1 for a consumed or inactive line, 0 for an active
# ordinary line, and carry for invalid structure or an active error.
native_condition_line:
    push rdi
    push rsi
    push rbx
    push rbp
    sub rsp, 8
    mov ebx, [r12 + NAS_CONDITION_DEPTH]
    cmp byte ptr [rdi], '.'
    jne .Lcondition_ordinary
    inc rdi
    mov rbp, rdi
.Lcondition_token:
    cmp rbp, rsi
    jae .Lcondition_key
    cmp byte ptr [rbp], ' '
    je .Lcondition_key
    cmp byte ptr [rbp], 9
    je .Lcondition_key
    cmp byte ptr [rbp], 0
    je .Lcondition_ordinary
    inc rbp
    jmp .Lcondition_token
.Lcondition_key:
    mov rsi, rbp
    call native_mnemonic_key
    jc .Lcondition_ordinary
    lea rdx, [rip + native_condition_names]
    xor ecx, ecx
.Lcondition_lookup:
    cmp rax, [rdx + rcx * 8]
    je .Lcondition_recognized
    inc ecx
    cmp ecx, 7
    jb .Lcondition_lookup
.Lcondition_ordinary:
    test ebx, ebx
    jz .Lcondition_keep
    test byte ptr [r12 + NAS_CONDITION_FRAMES + rbx - 1], NAS_CONDITION_ACTIVE
    jz .Lcondition_consume
.Lcondition_keep:
    xor eax, eax
    jmp .Lcondition_exit

.Lcondition_recognized:
    mov rdi, rbp
    mov rsi, [rsp + 24]
    mov ebp, ecx
    call native_trim
    cmp ebp, 2
    jbe .Lcondition_open
    cmp ebp, 6
    je .Lcondition_error
    test ebx, ebx
    jz .Lcondition_bad
    dec ebx
    cmp ebp, 5
    je .Lcondition_close
    test byte ptr [r12 + NAS_CONDITION_FRAMES + rbx], NAS_CONDITION_ELSE
    jnz .Lcondition_bad
    cmp ebp, 4
    jne .Lcondition_branch
    cmp rdi, rsi
    jne .Lcondition_bad
    or byte ptr [r12 + NAS_CONDITION_FRAMES + rbx], NAS_CONDITION_ELSE
    jmp .Lcondition_branch

.Lcondition_close:
    cmp rdi, rsi
    jne .Lcondition_bad
    mov [r12 + NAS_CONDITION_DEPTH], ebx
    jmp .Lcondition_consume
.Lcondition_error:
    test ebx, ebx
    jz .Lcondition_bad
    test byte ptr [r12 + NAS_CONDITION_FRAMES + rbx - 1], NAS_CONDITION_ACTIVE
    jnz .Lcondition_bad
    jmp .Lcondition_consume
.Lcondition_open:
    cmp ebx, NAS_CONDITION_LIMIT
    jae .Lcondition_bad
    mov byte ptr [r12 + NAS_CONDITION_FRAMES + rbx], 0
    inc dword ptr [r12 + NAS_CONDITION_DEPTH]
.Lcondition_branch:
    and byte ptr [r12 + NAS_CONDITION_FRAMES + rbx], ~NAS_CONDITION_ACTIVE
    test byte ptr [r12 + NAS_CONDITION_FRAMES + rbx], NAS_CONDITION_TAKEN
    jnz .Lcondition_consume
    test ebx, ebx
    jz .Lcondition_evaluate
    test byte ptr [r12 + NAS_CONDITION_FRAMES + rbx - 1], NAS_CONDITION_ACTIVE
    jz .Lcondition_consume
.Lcondition_evaluate:
    cmp ebp, 4
    je .Lcondition_take
    cmp ebp, 1
    je .Lcondition_defined
    cmp ebp, 2
    je .Lcondition_defined
    call native_eval_extended_constant
    jc .Lcondition_bad
    jmp .Lcondition_use_value
.Lcondition_defined:
    call native_identifier
    jc .Lcondition_bad
    cmp rax, rsi
    jne .Lcondition_bad
    sub rax, rdi
    cmp rax, NAS_SYMBOL_BYTES
    ja .Lcondition_bad
    call native_find_constant
    setnc al
    movzx eax, al
    cmp ebp, 2
    jne .Lcondition_use_value
    xor eax, 1
.Lcondition_use_value:
    test rax, rax
    jz .Lcondition_consume
.Lcondition_take:
    or byte ptr [r12 + NAS_CONDITION_FRAMES + rbx], NAS_CONDITION_ACTIVE | NAS_CONDITION_TAKEN
.Lcondition_consume:
    mov eax, 1
    clc
    jmp .Lcondition_exit
.Lcondition_bad:
    stc
.Lcondition_exit:
    lea rsp, [rsp + 8]
    pop rbp
    pop rbx
    pop rsi
    pop rdi
    ret

native_condition_names:
    .ascii "if\0\0\0\0\0\0"
    .ascii "ifdef\0\0\0"
    .ascii "ifndef\0\0"
    .ascii "elseif\0\0"
    .ascii "else\0\0\0\0"
    .ascii "endif\0\0\0"
    .ascii "error\0\0\0"

.endif

# RDI..RSI holds a list of quoted strings. R8D requests one NUL after
# each string. The same parser measures and emits through R15.
native_string_fields:
.Lstring_open:
    call native_trim
    cmp rdi, rsi
    jae .Lstring_bad
    cmp byte ptr [rdi], '"'
    jne .Lstring_bad
    inc rdi
.Lstring_character:
    cmp rdi, rsi
    jae .Lstring_bad
    mov al, [rdi]
    inc rdi
    cmp al, '"'
    je .Lstring_close
    cmp al, 92
    je .Lstring_escape
    cmp al, 0x20
    jb .Lstring_bad
    cmp al, 0x7e
    ja .Lstring_bad
.Lstring_emit:
    call native_string_byte
    jc .Lstring_bad
    jmp .Lstring_character
.Lstring_escape:
    cmp rdi, rsi
    jae .Lstring_bad
    mov al, [rdi]
    inc rdi
    lea rdx, [rip + native_escape_input]
    mov ecx, NAS_ESCAPE_COUNT - 1
.Lstring_find_escape:
    cmp al, [rdx + rcx]
    je .Lstring_decode
    dec ecx
    jns .Lstring_find_escape
    jmp .Lstring_bad
.Lstring_decode:
    mov al, [rdx + rcx + NAS_ESCAPE_COUNT]
    jmp .Lstring_emit
.Lstring_close:
    test r8d, r8d
    jz .Lstring_separator
    xor eax, eax
    call native_string_byte
    jc .Lstring_bad
.Lstring_separator:
    call native_trim
    cmp rdi, rsi
    je .Lstring_success
    cmp byte ptr [rdi], ','
    jne .Lstring_bad
    inc rdi
    jmp .Lstring_open

native_string_byte:
    cmp r15d, [r12 + NAS_OUTPUT_LIMIT]
    jae .Lstring_bad
    cmp dword ptr [r12 + NAS_PASS], 1
    je .Lstring_advance
    mov [r15], al
.Lstring_advance:
    inc r15
.Lstring_success:
    clc
    ret
.Lstring_bad:
    stc
    ret

native_escape_input:
    .ascii "bfnrt"
    .byte 92, 34
.if (. - native_escape_input) != NAS_ESCAPE_COUNT
    .error "native escape table has an incorrect size"
.endif
native_escape_output:
    .byte 8, 12, 10, 13, 9, 92, 34
.if (. - native_escape_output) != NAS_ESCAPE_COUNT
    .error "native escape value table has an incorrect size"
.endif

# RDI..RSI holds a comma-separated list and R8D the element width.
# Validate each field before advancing the output cursor in either pass.
native_data_fields:
    push rbx
    push rbp
    push r13
    push r14
.ifdef INVARIANT_NATIVE_INCLUDE
    sub rsp, 8
.endif
    mov rbp, rdi
    mov rbx, rsi
    mov r14d, r8d
.Ldata_next_field:
    mov r13, rbp
.Ldata_scan_field:
    cmp r13, rbx
    jae .Ldata_read_field
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp byte ptr [r13], 39
    jne .Ldata_field_delimiter
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Ldata_field_character
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Ldata_field_delimiter
.Ldata_field_character:
    lea rax, [r13 + 3]
    cmp rax, rbx
    ja .Ldata_field_delimiter
    cmp byte ptr [r13 + 2], 39
    jne .Ldata_field_delimiter
    add r13, 2
.Ldata_field_delimiter:
.endif
    cmp byte ptr [r13], ','
    je .Ldata_read_field
    inc r13
    jmp .Ldata_scan_field
.Ldata_read_field:
    mov rdi, rbp
    mov rsi, r13
    call native_eval_constant
    jnc .Ldata_field_range
    cmp r14d, 4
    jne .Ldata_field_bad
    mov rdi, rbp
    mov rsi, r13
.ifdef INVARIANT_NATIVE_KERNEL
    xor r9d, r9d
.endif
    call native_data_difference
    jc .Ldata_field_bad
.Ldata_field_range:
    cmp r14d, 8
    je .Ldata_field_limit
    mov ecx, r14d
    shl ecx, 3
    mov edx, 1
    shl rdx, cl
    cmp rax, rdx
    jge .Ldata_field_bad
    shr rdx, 1
    neg rdx
    cmp rax, rdx
    jl .Ldata_field_bad
.Ldata_field_limit:
    lea ecx, [r15 + r14]
    cmp ecx, [r12 + NAS_OUTPUT_LIMIT]
    ja .Ldata_field_bad
    cmp dword ptr [r12 + NAS_PASS], 1
    je .Ldata_field_advance
    push rax
    mov rsi, rsp
    mov rdi, r15
    mov ecx, r14d
    rep movsb
    pop rax
.Ldata_field_advance:
    add r15, r14
    cmp r13, rbx
    je .Ldata_fields_done
    lea rbp, [r13 + 1]
    jmp .Ldata_next_field
.Ldata_fields_done:
    clc
    jmp .Ldata_fields_return
.Ldata_field_bad:
    stc
.Ldata_fields_return:
.ifdef INVARIANT_NATIVE_INCLUDE
    lea rsp, [rsp + 8]
.endif
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

.ifdef INVARIANT_NATIVE_INCLUDE
# RDI..RSI is the operand span. R8D selects exponent (1) or byte (0)
# alignment. Advance R15 by the complete padding only after validation.
native_alignment:
    push rbx
    push rbp
    push r13
    push r14
    sub rsp, 8
    mov rbx, rsi
    mov r14d, r8d
    call native_alignment_field
    call native_eval_constant
    jc .Lalignment_bad
    test r14d, r14d
    jz .Lalignment_bytes
    cmp rax, 12
    ja .Lalignment_bad
    mov ecx, eax
    mov eax, 1
    shl eax, cl
.Lalignment_bytes:
    mov ecx, 1
    test rax, rax
    cmove rax, rcx
    dec rax
    cmp rax, 4095
    ja .Lalignment_bad
    lea ecx, [rax + 1]
    test eax, ecx
    jnz .Lalignment_bad
    mov ecx, NAS_OUTPUT
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    cmove ecx, [r12 + NAS_CODE_START]
    sub ecx, r15d
    and ecx, eax
    mov ebp, ecx
    mov r14d, 0x90
    cmp r13, rbx
    je .Lalignment_size

    lea rdi, [r13 + 1]
    call native_alignment_field
    cmp rdi, rsi
    jne .Lalignment_fill
    cmp r13, rbx
    je .Lalignment_bad
    jmp .Lalignment_max
.Lalignment_fill:
    call native_eval_constant
    jc .Lalignment_bad
    cmp rax, 255
    ja .Lalignment_bad
    mov r14d, eax
    cmp r13, rbx
    je .Lalignment_size
.Lalignment_max:
    lea rdi, [r13 + 1]
    call native_alignment_field
    cmp r13, rbx
    jne .Lalignment_bad
    call native_eval_constant
    jc .Lalignment_bad
    test rax, rax
    jle .Lalignment_bad
    cmp rax, rbp
    jb .Lalignment_ok
.Lalignment_size:
    lea eax, [r15 + rbp]
    cmp eax, [r12 + NAS_OUTPUT_LIMIT]
    ja .Lalignment_bad
    cmp dword ptr [r12 + NAS_PASS], 1
    je .Lalignment_advance
    mov rdi, r15
    cmp r14d, 0x90
    je .Lalignment_nops
    mov eax, r14d
    mov ecx, ebp
    rep stosb
    jmp .Lalignment_advance

.Lalignment_nops:
    mov r8d, ebp
    lea r9, [rip + native_alignment_nops]
.Lalignment_nop_next:
    test r8d, r8d
    jz .Lalignment_advance
    mov ecx, 10
    cmp ecx, r8d
    cmova ecx, r8d
    sub r8d, ecx
    # Entries 1..10 are packed at triangular offsets.
    lea eax, [rcx - 1]
    imul eax, ecx
    shr eax, 1
    lea rsi, [r9 + rax]
    rep movsb
    jmp .Lalignment_nop_next
.Lalignment_advance:
    add r15, rbp
.Lalignment_ok:
    clc
    jmp .Lalignment_return
.Lalignment_bad:
    stc
.Lalignment_return:
    lea rsp, [rsp + 8]
    pop r14
    pop r13
    pop rbp
    pop rbx
    ret

# Trim the next comma-delimited field and retain its raw end in R13.
native_alignment_field:
    mov r13, rdi
.Lalignment_scan:
    cmp r13, rbx
    jae .Lalignment_scanned
    cmp byte ptr [r13], 39
    jne .Lalignment_field_delimiter
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Lalignment_field_character
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    jne .Lalignment_field_delimiter
.Lalignment_field_character:
    lea rax, [r13 + 3]
    cmp rax, rbx
    ja .Lalignment_field_delimiter
    cmp byte ptr [r13 + 2], 39
    jne .Lalignment_field_delimiter
    add r13, 2
.Lalignment_field_delimiter:
    cmp byte ptr [r13], ','
    je .Lalignment_scanned
    inc r13
    jmp .Lalignment_scan
.Lalignment_scanned:
    mov rsi, r13
    jmp native_trim

native_alignment_nops:
    .byte 0x90
    .byte 0x66, 0x90
    .byte 0x0f, 0x1f, 0x00
    .byte 0x0f, 0x1f, 0x40, 0x00
    .byte 0x0f, 0x1f, 0x44, 0x00, 0x00
    .byte 0x66, 0x0f, 0x1f, 0x44, 0x00, 0x00
    .byte 0x0f, 0x1f, 0x80, 0x00, 0x00, 0x00, 0x00
    .byte 0x0f, 0x1f, 0x84, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x66, 0x0f, 0x1f, 0x84, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x66, 0x2e, 0x0f, 0x1f, 0x84, 0x00, 0x00, 0x00, 0x00, 0x00
.if (. - native_alignment_nops) != 55
    .error "native alignment NOP table must include widths 1 through 10"
.endif
.endif

# Accept precisely two bare labels and a minus. Keep constant overflow
# errors distinct when both names denote preceding constants.
# The kernel layout form (R9D = 1) requires two local labels even in pass one.
native_data_difference:
    call native_trim
    call native_label
    jc .Ldata_bad_difference
    push rdi
    push rax
    mov rdi, rax
    call native_trim
    cmp rdi, rsi
    jae .Ldata_bad_right
    cmp byte ptr [rdi], '-'
    jne .Ldata_bad_right
    inc rdi
    call native_trim
    call native_label
    jc .Ldata_bad_right
    cmp rax, rsi
    jne .Ldata_bad_right
    push rdi
    push rsi
.ifdef INVARIANT_NATIVE_KERNEL
    test r9d, r9d
    jnz .Ldata_local_pair
.endif
    call native_find_constant
    jc .Ldata_resolve_pair
    mov rdi, [rsp + 24]
    mov rsi, [rsp + 16]
    call native_find_constant
    jnc .Ldata_unresolved_pair
.Ldata_resolve_pair:
    xor eax, eax
    cmp dword ptr [r12 + NAS_PASS], 1
    je .Ldata_difference_ready
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    je .Ldata_v2_pair
.endif
.ifdef INVARIANT_NATIVE_KERNEL
.Ldata_local_pair:
.endif
    mov rdi, [rsp + 8]
    mov rsi, [rsp]
    call native_resolve_label
    jc .Ldata_unresolved_pair
    mov r8, rax
    mov rdi, [rsp + 24]
    mov rsi, [rsp + 16]
    call native_resolve_label
    jc .Ldata_unresolved_pair
    sub rax, r8
    movsxd rdx, eax
    cmp rax, rdx
    jne .Ldata_unresolved_pair
.Ldata_difference_ready:
    add rsp, 32
    clc
    ret
.Ldata_unresolved_pair:
    add rsp, 16
.Ldata_bad_right:
    add rsp, 16
.Ldata_bad_difference:
    stc
    ret

.ifdef INVARIANT_NATIVE_INCLUDE
.Ldata_v2_pair:
    mov rdi, [rsp + 8]
    mov rsi, [rsp]
    call native_kernel_reference
    jc .Ldata_unresolved_pair
    mov r8d, eax
    mov rdi, [rsp + 24]
    mov rsi, [rsp + 16]
    call native_kernel_reference
    jc .Ldata_unresolved_pair
    mov edx, eax
    or edx, r8d
    js .Ldata_v2_relocate
    sub rax, r8
    jmp .Ldata_difference_ready

.Ldata_v2_relocate:
    mov r9d, r8d
    shl r9d, 16
    movzx edx, ax
    or r9d, edx
    shr eax, 31
    shr r8d, 30
    and r8d, 2
    or eax, r8d
    shl eax, 24
    or eax, NAS_KERNEL_RELOC_DIFF
    lea edx, [r15 - NAS_OBJECT_CODE]
    or eax, edx
    call native_emit_kernel_reloc
    jc .Ldata_unresolved_pair
    jmp .Ldata_difference_ready

# Return the payload offset, or an import index marked by bit 31.
native_kernel_reference:
    call native_resolve_label
    jc .Lkernel_reference_import
    sub eax, NAS_OBJECT_CODE
    clc
    ret
.Lkernel_reference_import:
    call native_find_declaration
    jc .Lkernel_reference_bad
    cmp byte ptr [r10 + NAS_DECL_KIND], NAS_IMPORT
    jne .Lkernel_reference_bad
    movzx eax, word ptr [r10 + NAS_DECL_INDEX]
    bts eax, 31
    clc
    ret
.Lkernel_reference_bad:
    stc
    ret

# EAX is the offset, kind and flags dword. R9D contains both u16 terms.
# Return the zero placeholder, or carry when metadata will not fit.
native_emit_kernel_reloc:
    cmp dword ptr [NAS_METADATA + NAS_RELOC_COUNT], NAS_KERNEL_RELOC_LIMIT
    jae .Lkernel_reloc_full
    mov edx, [NAS_METADATA + NAS_RELOC_CURSOR]
    lea ecx, [rdx + 8]
.ifdef INVARIANT_NATIVE_KERNEL
    cmp ecx, [NAS_METADATA + NAS_OUTPUT_LIMIT]
.else
    cmp ecx, NAS_LEGACY_END
.endif
    ja .Lkernel_reloc_full
    mov [rdx], eax
    mov [rdx + 4], r9d
    mov [NAS_METADATA + NAS_RELOC_CURSOR], ecx
    inc dword ptr [NAS_METADATA + NAS_RELOC_COUNT]
    xor eax, eax
    ret
.Lkernel_reloc_full:
    stc
    ret
.endif

# Consume an optional first-line mode directive before expansion and both passes.
native_select_mode:
.ifdef INVARIANT_NATIVE_INCLUDE
    mov dword ptr [r12 + NAS_CONST_BASE], NAS_METADATA + NAS_CONSTANTS
.endif
    mov dword ptr [r12 + NAS_CODE_START], NAS_EXEC_CODE
    mov dword ptr [r12 + NAS_SOURCE_START], NAS_SOURCE
    mov dword ptr [r12 + NAS_OUTPUT_LIMIT], NAS_LEGACY_END
    mov r13d, NAS_SOURCE
    mov r14, [r12 + NAS_SOURCE_END]
.Lselect_mode_line:
    cmp r13, r14
    jae .Lselect_mode_done
    call native_read_line
    cmp rdi, rsi
    je .Lselect_mode_line
    mov rdx, rsi
    sub rdx, rdi
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp edx, 4
    jne .Lselect_standard
    mov eax, [rdi]
    or eax, 0x20202000
    cmp eax, 0x7761722e  # .raw
    jne .Lselect_mode_done
    mov dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    mov dword ptr [r12 + NAS_OUTPUT_LIMIT], NAS_OUTPUT_END
    mov dword ptr [r12 + NAS_CONST_BASE], NAS_METADATA + NAS_RAW_CONSTANTS
    jmp .Lselect_source_start
.Lselect_standard:
    cmp edx, 8
    je .Lselect_kernel_v1
    cmp edx, 9
    jne .Lselect_legacy_modes
    cmp byte ptr [rdi + 8], '2'
    jne .Lselect_legacy_modes
    mov ecx, NAS_KERNEL_OBJECT_V2
    jmp .Lselect_kernel
.Lselect_kernel_v1:
    mov ecx, NAS_KERNEL_OBJECT
.Lselect_kernel:
    mov rax, [rdi]
    movabs r8, 0x2020202020202000
    or rax, r8
    movabs r8, 0x7463656a626f6b2e  # .kobject
    cmp rax, r8
    jne .Lselect_legacy_modes
    mov dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    mov [r12 + NAS_KERNEL_MODE], ecx
.ifdef INVARIANT_NATIVE_KERNEL
    cmp ecx, NAS_KERNEL_OBJECT_V2
    jne .Lselect_source_start
    mov dword ptr [r12 + NAS_OUTPUT_LIMIT], NAS_OUTPUT_END
    mov dword ptr [r12 + NAS_CONST_BASE], NAS_METADATA + NAS_RAW_CONSTANTS
.endif
    jmp .Lselect_source_start
.Lselect_legacy_modes:
.endif
    cmp edx, 7
    jb .Lselect_mode_done
    cmp byte ptr [rdi], '.'
    jne .Lselect_mode_done
    mov eax, [rdi + 1]
    or eax, 0x20202020
    cmp eax, 0x32787669  # ivx2
    je .Lselect_extended
    cmp edx, 7
    jne .Lselect_mode_done
    cmp eax, 0x656a626f  # obje
    jne .Lselect_mode_done
    mov ax, [rdi + 5]
    or ax, 0x2020
    cmp ax, 0x7463      # ct
    jne .Lselect_mode_done
    mov dword ptr [r12 + NAS_CODE_START], NAS_OBJECT_CODE
    jmp .Lselect_source_start
.Lselect_extended:
    cmp byte ptr [rdi + 5], ' '
    je .Lselect_page_count
    cmp byte ptr [rdi + 5], 9
    jne .Lselect_mode_bad
.Lselect_page_count:
    add rdi, 6
    call native_trim
    sub rsi, rdi
    cmp rsi, 1
    jne .Lselect_mode_bad
    movzx eax, byte ptr [rdi]
    sub eax, '1'
    cmp eax, NAS_DATA_PAGES - 1
    ja .Lselect_mode_bad
    inc eax
    mov [r12 + NAS_TARGET_PAGES], eax
    mov dword ptr [r12 + NAS_CODE_START], NAS_EXT_CODE
    mov dword ptr [r12 + NAS_OUTPUT_LIMIT], NAS_OUTPUT_END
.Lselect_source_start:
    mov [r12 + NAS_SOURCE_START], r13d
.Lselect_mode_done:
    clc
    ret
.Lselect_mode_bad:
    stc
    ret

# Consume one physical line. Outside quoted strings, skip any comment.
native_read_line:
    mov rdi, r13
    mov rsi, r13
    xor ebx, ebx
    xor edx, edx
.Lscan_line:
    cmp rsi, r14
    jae .Lline_scanned
    mov al, [rsi]
    cmp al, 10
    je .Lline_scanned
    cmp al, 13
    je .Lline_scanned
    test rbx, rbx
    jnz .Lscan_next
    test dl, dl
    jnz .Lscan_escaped
    cmp al, '"'
    je .Lscan_quote
    test dh, dh
    jnz .Lscan_string
.ifdef INVARIANT_NATIVE_INCLUDE
    cmp al, 39  # apostrophe
    jne .Lscan_comment_delimiter
    cmp dword ptr [r12 + NAS_CODE_START], NAS_OUTPUT
    je .Lscan_character
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    jns .Lscan_comment_delimiter
.Lscan_character:
    lea rcx, [rsi + 3]
    cmp rcx, r14
    ja .Lscan_comment_delimiter
    cmp byte ptr [rsi + 2], 39
    jne .Lscan_comment_delimiter
    mov cl, [rsi + 1]
    sub cl, 0x20
    cmp cl, 0x5e
    ja .Lscan_comment_delimiter
    add rsi, 2
    jmp .Lscan_next
.Lscan_comment_delimiter:
.endif
    cmp al, '#'
    je .Lcomment
    cmp al, ';'
    jne .Lscan_next
.Lcomment:
    mov rbx, rsi
    jmp .Lscan_next
.Lscan_escaped:
    xor dl, dl
    jmp .Lscan_next
.Lscan_quote:
    xor dh, 1
    jmp .Lscan_next
.Lscan_string:
    cmp al, 92
    sete dl
.Lscan_next:
    inc rsi
    jmp .Lscan_line
.Lline_scanned:
    lea r13, [rsi + 1]
    cmp rsi, r14
    cmovae r13, r14
    test rbx, rbx
    cmovnz rsi, rbx
    jmp native_trim

# RDI..RSI is the complete symbol name, R8D selects export or import.
native_record_declaration:
    push r8
    call native_identifier
    jc .Ldeclaration_bad
    cmp rax, rsi
    jne .Ldeclaration_bad
    sub rax, rdi
    cmp eax, NAS_SYMBOL_BYTES
    ja .Ldeclaration_bad
    call native_register
    jnc .Ldeclaration_bad
    call native_find_declaration
    jnc .Ldeclaration_bad
    mov r10d, [r12 + NAS_DECL_END]
.ifdef INVARIANT_NATIVE_INCLUDE
    mov eax, NAS_METADATA + NAS_CONSTANTS
    mov ecx, NAS_METADATA + NAS_DECLARATIONS + NAS_KERNEL_DECL_LIMIT * NAS_DECL_STRIDE
    cmp dword ptr [r12 + NAS_KERNEL_MODE], 0
    cmovs eax, ecx
    mov ecx, NAS_METADATA + NAS_DECLARATIONS + NAS_KERNEL_V2_DECL_LIMIT * NAS_DECL_STRIDE
    cmp dword ptr [r12 + NAS_KERNEL_MODE], NAS_KERNEL_OBJECT_V2
    cmove eax, ecx
    cmp r10d, eax
.else
    cmp r10d, NAS_METADATA + NAS_CONSTANTS
.endif
    jae .Ldeclaration_bad
    mov r8d, [rsp]
    mov [r10 + NAS_DECL_NAME], edi
    mov [r10 + NAS_DECL_LENGTH], dl
    mov [r10 + NAS_DECL_KIND], r8b
    lea rax, [r12 + NAS_EXPORT_COUNT + r8 * 4]
    mov ecx, [rax]
    mov [r10 + NAS_DECL_INDEX], cx
    inc dword ptr [rax]
    add r10d, NAS_DECL_STRIDE
    mov [r12 + NAS_DECL_END], r10d
    clc
    jmp .Ldeclaration_done
.Ldeclaration_bad:
    stc
.Ldeclaration_done:
    pop r8
    ret

# Find a case-sensitive declaration. Preserve the input span and return its
# length in EDX and the record address in R10 when there is a match.
native_find_declaration:
    push rdi
    push rsi
    mov edx, esi
    sub edx, edi
    mov r10d, NAS_METADATA + NAS_DECLARATIONS
    mov r11d, [NAS_METADATA + NAS_DECL_END]
.Ldecl_find_next:
    cmp r10d, r11d
    jae .Ldecl_find_missing
    movzx eax, byte ptr [r10 + NAS_DECL_LENGTH]
    cmp edx, eax
    jne .Ldecl_find_advance
    mov rdi, [rsp + 8]
    mov esi, [r10 + NAS_DECL_NAME]
    mov ecx, edx
    repe cmpsb
    jne .Ldecl_find_advance
    clc
    jmp .Ldecl_find_done
.Ldecl_find_advance:
    add r10d, NAS_DECL_STRIDE
    jmp .Ldecl_find_next
.Ldecl_find_missing:
    stc
.Ldecl_find_done:
    pop rsi
    pop rdi
    ret

# Read a complete NAME, expression directive. Publish a definition only
# after validating the name and evaluating against preceding definitions.
native_record_constant:
.ifdef INVARIANT_NATIVE_KERNEL
    xor r9d, r9d
    jmp .Lconst_record
# Layout constants are unavailable during source expansion. Both labels
# must have been measured before the directive in the first pass.
native_record_layout_constant:
    mov r9d, 1
.Lconst_record:
.endif
    push rbx
    push rbp
    push r12
    push r13
.ifdef INVARIANT_NATIVE_INCLUDE
    sub rsp, 8
.endif
    mov rbx, rsi
    mov rdx, rdi
.Lconst_find_comma:
    cmp rdx, rsi
    jae .Lconst_record_bad
    cmp byte ptr [rdx], ','
    je .Lconst_name
    inc rdx
    jmp .Lconst_find_comma
.Lconst_name:
    lea rbp, [rdx + 1]
    mov rsi, rdx
    call native_trim
    call native_identifier
    jc .Lconst_record_bad
    cmp rax, rsi
    jne .Lconst_record_bad
    mov r12d, edi
    mov r13d, esi
    sub r13d, edi
    cmp r13d, NAS_SYMBOL_BYTES
    ja .Lconst_record_bad
    call native_register
    jnc .Lconst_record_bad
    cmp r13d, 3
    jne .Lconst_find_existing
    call native_word_key
    cmp eax, 0x706972  # rip
    je .Lconst_record_bad
.Lconst_find_existing:
    call native_find_constant
    jnc .Lconst_record_bad
.ifdef INVARIANT_NATIVE_INCLUDE
    mov eax, NAS_METADATA + NAS_METADATA_BYTES
    mov edx, NAS_METADATA + NAS_RAW_CONSTANTS_END
.ifdef INVARIANT_NATIVE_KERNEL
    cmp dword ptr [NAS_METADATA + NAS_CONST_BASE], NAS_METADATA + NAS_RAW_CONSTANTS
.else
    cmp dword ptr [NAS_METADATA + NAS_CODE_START], NAS_OUTPUT
.endif
    cmove eax, edx
    cmp [NAS_METADATA + NAS_CONST_END], eax
.else
    cmp dword ptr [NAS_METADATA + NAS_CONST_END], NAS_METADATA + NAS_METADATA_BYTES
.endif
    jae .Lconst_record_bad
    mov rdi, rbp
    mov rsi, rbx
.ifdef INVARIANT_NATIVE_KERNEL
    test r9d, r9d
    jnz .Lconst_layout_value
.endif
.ifdef INVARIANT_NATIVE_INCLUDE
    call native_eval_extended_constant
.else
    call native_eval_constant
.endif
.ifdef INVARIANT_NATIVE_KERNEL
    jmp .Lconst_value_checked
.Lconst_layout_value:
    call native_data_difference
.Lconst_value_checked:
.endif
    jc .Lconst_record_bad
    mov r10d, [NAS_METADATA + NAS_CONST_END]
    mov [r10], r12d
    mov [r10 + NAS_CONST_NAME_LEN], r13d
    mov [r10 + NAS_CONST_VALUE], rax
    add r10d, NAS_CONST_STRIDE
    mov [NAS_METADATA + NAS_CONST_END], r10d
    clc
    jmp .Lconst_record_done
.Lconst_record_bad:
    stc
.Lconst_record_done:
.ifdef INVARIANT_NATIVE_INCLUDE
    lea rsp, [rsp + 8]
.endif
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret

# Serialize exports followed by imports after reserving the precise code span.
native_object_symbols:
    mov r15, r13
    xor r8d, r8d
    call native_emit_symbols
    jc .Lobject_symbols_done
    mov r8d, NAS_IMPORT
    call native_emit_symbols
    jc .Lobject_symbols_done
    mov [r12 + NAS_RELOC_CURSOR], r15d
.Lobject_symbols_done:
    ret

native_emit_symbols:
    mov ebx, NAS_METADATA + NAS_DECLARATIONS
.Lemit_symbol:
    cmp ebx, [r12 + NAS_DECL_END]
    jae .Lemit_symbols_done
    cmp byte ptr [rbx + NAS_DECL_KIND], r8b
    jne .Lemit_symbol_next
    mov edi, [rbx + NAS_DECL_NAME]
    movzx ecx, byte ptr [rbx + NAS_DECL_LENGTH]
    lea rsi, [rdi + rcx]
    call native_resolve_label

    # Exports must name local labels. Imports must have no local definition.
    setnc dl
    xor dl, r8b
    jz .Lemit_symbols_bad
    movzx ecx, byte ptr [rbx + NAS_DECL_LENGTH]
    mov esi, [rbx + NAS_DECL_NAME]
    mov rdi, r15
    test r8b, r8b
    jnz .Lemit_symbol_name
    add rdi, 4
.Lemit_symbol_name:
    lea rdx, [rdi + rcx + 1]
.ifdef INVARIANT_NATIVE_KERNEL
    cmp edx, [r12 + NAS_OUTPUT_LIMIT]
.else
    cmp edx, NAS_LEGACY_END
.endif
    ja .Lemit_symbols_bad
    test r8b, r8b
    jnz .Lemit_symbol_copy
    sub eax, NAS_OBJECT_CODE
    mov [r15], eax
.Lemit_symbol_copy:
    mov [rdi], cl
    inc rdi
    rep movsb
    mov r15, rdi
.Lemit_symbol_next:
    add ebx, NAS_DECL_STRIDE
    jmp .Lemit_symbol
.Lemit_symbols_bad:
    stc
    ret
.Lemit_symbols_done:
    clc
    ret

# Strip ASCII spaces and tabs from the two ends of RDI..RSI.
native_trim:
.Ltrim_first:
    cmp rdi, rsi
    jae .Ltrim_done
    mov al, [rdi]
    cmp al, ' '
    je .Ltrim_first_next
    cmp al, 9
    jne .Ltrim_last
.Ltrim_first_next:
    inc rdi
    jmp .Ltrim_first
.Ltrim_last:
    cmp rsi, rdi
    jbe .Ltrim_done
    mov al, [rsi - 1]
    cmp al, ' '
    je .Ltrim_last_next
    cmp al, 9
    jne .Ltrim_done
.Ltrim_last_next:
    dec rsi
    jmp .Ltrim_last
.Ltrim_done:
    ret

# Labels use normal identifiers or a case-sensitive .L prefix followed
# by a nonempty run of identifier characters, including leading digits.
native_label:
    cmp rdi, rsi
    jae .Lidentifier_fail
    cmp byte ptr [rdi], '.'
    jne native_identifier
    lea rdx, [rdi + 2]
    cmp rdx, rsi
    jae .Lidentifier_fail
    cmp word ptr [rdi], 0x4c2e
    jne .Lidentifier_fail
    lea rax, [rdi + 1]
    call .Lidentifier_next
    cmp rax, rdx
    je .Lidentifier_fail
    ret

.ifdef INVARIANT_NATIVE_INCLUDE
# A label may have horizontal space before its colon. Preserve the line
# bounds, returning the label's end in RDX and the byte after ':' in RAX.
native_line_label:
    sub rsp, 8
    call native_label
    lea rsp, [rsp + 8]
    jc .Lline_label_return
    mov rdx, rax
.Lline_label_space:
    cmp rax, rsi
    jae .Lline_label_bad
    mov cl, [rax]
    cmp cl, ' '
    je .Lline_label_next
    cmp cl, 9
    jne .Lline_label_colon
.Lline_label_next:
    inc rax
    jmp .Lline_label_space
.Lline_label_colon:
    cmp cl, ':'
    jne .Lline_label_bad
    inc rax
    clc
    ret
.Lline_label_bad:
    stc
.Lline_label_return:
    ret
.endif

# RDI..RSI is a counted ASCII span. Return the end of its identifier
# prefix in RAX, or carry when the first byte is invalid or absent.
native_identifier:
    mov rax, rdi
    cmp rax, rsi
    jae .Lidentifier_fail
    mov cl, [rax]
    cmp cl, '_'
    je .Lidentifier_next
    or cl, 0x20
    sub cl, 'a'
    cmp cl, 25
    ja .Lidentifier_fail
.Lidentifier_next:
    inc rax
    cmp rax, rsi
    jae .Lidentifier_done
    mov cl, [rax]
    cmp cl, '_'
    je .Lidentifier_next
    sub cl, '0'
    cmp cl, 9
    jbe .Lidentifier_next
    add cl, '0'
    or cl, 0x20
    sub cl, 'a'
    cmp cl, 25
    jbe .Lidentifier_next
.Lidentifier_done:
    clc
    ret
.Lidentifier_fail:
    stc
    ret

# RDI..RSI is a counted label. Return its absolute target in the output
# buffer or set carry. Preserve RDI, RSI, R8, R9 and callee-saved registers.
native_resolve_label:
    push rdi
    push rsi
    mov rdx, rsi
    sub rdx, rdi
    jz .Lresolve_missing
    mov r10d, NAS_METADATA + NAS_LABELS
    mov r11, [NAS_METADATA + NAS_LABEL_END]
.Lresolve_next:
    cmp r10, r11
    jae .Lresolve_missing
    cmp edx, [r10 + 8]
    jne .Lresolve_advance
    mov rdi, [rsp + 8]
    mov rsi, [r10]
    mov ecx, edx
    repe cmpsb
    jne .Lresolve_advance
    mov eax, [r10 + 12]
    clc
    jmp .Lresolve_done
.Lresolve_advance:
    add r10, NAS_LABEL_STRIDE
    jmp .Lresolve_next
.Lresolve_missing:
    stc
.Lresolve_done:
    pop rsi
    pop rdi
    ret

.include "language/native-encode.inc"
.include "language/native-memory.inc"
native_image_end:
