# Invariant IVX1 assembler

The host assembler converts a small Intel-style x86-64 subset directly into
an IVX1 executable. Assembling an IVX1 task requires Python and uses no
external assembler or linker. The operating system's loader and kernel
still use Clang, and the build tools still run on host Python.

## Run the example

From `independent/`:

```sh
python3 tools/build.py --console
python3 language/assembler.py language/examples/status.asm build/status.ivx
python3 tools/mkvolume.py build/status-volume.img build/status.ivx
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/status-volume.img
```

At the guest prompt, enter `run status.ivx`. The sample calls a subroutine
and checks the sum. The console reports `Exit status 0x0049` for 73.

A minimal standalone task:

```asm
.entry start
start:
    mov edi, 73
    mov eax, 1
    int 0x80
    ud2
```

The exit syscall reads the syscall number in RAX and the byte-sized exit
status in RDI. The trailing `ud2` traps if the exit call returns.

## Source and instructions

Write one instruction or directive per line with destination first. A label
may be on its own line or before an instruction or directive. Labels are case-sensitive
ASCII names starting with a letter or underscore, followed by letters,
digits, or underscores. Supported register names are reserved. Mnemonics and registers
are case-insensitive. A hash or semicolon starts a comment to the end of
the line. Operands are comma-separated.

Declare exactly one `.entry name` with a defined label. Labels bind to the
next emitted instruction, so a label at the end of the file is invalid.
Branches can refer to labels defined earlier or later in the file. Each
direct branch uses a signed 32-bit displacement from the end of the
instruction.

Operands can use `eax`, `ecx`, `edx`, `ebx`, `esp`, `ebp`, `esi`, `edi`,
`r8d` through `r15d`, and their 64-bit forms. Register pairs must have
the same width.

| Instructions | Operands |
| --- | --- |
| `mov` | Two registers of the same width, or a register and an integer literal |
| `add`, `sub`, `xor`, `cmp`, `test` | Two registers of the same width |
| `push`, `pop` | One 64-bit register |
| `jmp`, `call`, `je`, `jne`, `jl`, `jle`, `jg`, `jge`, `jb`, `jbe`, `ja`, `jae`, `jo`, `jno` | A direct label |
| `int` | The IVX1 syscall vector `0x80` |
| `ret`, `nop`, `ud2` | None |

`jl`, `jle`, `jg`, and `jge` test signed order. `jb`, `jbe`, `ja`, and
`jae` test unsigned order. `jo` and `jno` test overflow. Set the CPU flags
with an appropriate instruction before branching on them.

Literals use decimal or the `0x` hexadecimal prefix with an optional sign.
An N-bit destination accepts values from `-(2**(N - 1))` through `2**N - 1`.
Negative values are stored in two's complement. Arithmetic and stack use
follow x86-64 behavior and are the assembly programmer's responsibility.

This assembler supports register operands, literals, and direct label
branches. Memory expressions, data directives, external symbols, sections,
and object-file output are outside its current scope.

## Image limits

The source limit is 65,536 characters. The IVX1 header and code fit in one
4,096-byte page. The header records the byte offset of the selected entry
instruction from the start of the file. A failed assembly leaves an existing
output file intact. The guest loader and its syscall checks still enforce the
usual IVX1 process and capability boundaries.
