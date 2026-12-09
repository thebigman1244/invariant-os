# Invariant Language

The first compiler targets one status-only task. A task declares its effect
up front, and its type-checked operand stack contains only private values.
The status effect permits exit with a byte-sized result. This subset has no
pointers, shared memory, or ambient filesystem authority.

```text
task status {
    6 7 mul
    to_status exit
}
```

Whitespace separates operations. Braces delimit the task and may touch other
tokens. A `#` starts a comment to the end of the line. An integer is a
base-10 signed 64-bit literal with an optional minus sign. Except for zero
itself, literals use no leading zeros.

| Operation | Stack inputs | Stack output |
| --- | --- | --- |
| Integer literal | | `i64` |
| `add`, `sub`, `mul` | `i64 i64` | `i64` |
| `eq`, `ne`, `lt`, `le`, `gt`, `ge` | `i64 i64` | `bool` |
| `if { ... } else { ... }` | `bool` | The stack shared by both branches |
| `let name` | One value of any supported type | Consumes the value |
| `get name` | | A copy with the local's original type |
| `to_status` | `i64` | `status` |
| `exit` | Exactly one `status`, with no other operands | Terminates the task |

Binary operators consume the right operand first and apply the operation to
the preceding left operand. Ordering comparisons use signed i64 order.
A comparison produces a Boolean condition. `if` consumes it and evaluates
only the selected block. Both blocks start with the same remaining stack and
must leave the same stack depth and types in the same order. The blocks may
be empty and may contain nested conditionals. A task ends with a single
top-level `exit`.

```text
task status {
    7 9 lt if {
        73
    } else {
        1
    }
    to_status exit
}
```

## Immutable local bindings

Use `value let name` to store the top operand in an immutable local.
`get name` pushes a copy and preserves its `i64`, `bool`, or `status` type.
Declare locals in the outer task body before reading them. Both branches of
a conditional can read existing locals. Names are case-sensitive ASCII
identifiers. They start with a letter or underscore and can continue with
letters, underscores, or digits. Language words and repeated names are
invalid.

```text
task status {
    70 let base
    3 let step
    get base get step gt let ready
    get ready if {
        get base get step add
    } else {
        1
    }
    to_status let result
    get result exit
}
```

The compiler reserves eight bytes per local in the private task stack
before evaluating the body. This fixed frame and the operand stack share
the same 4,096-byte page. For programs without locals, the compiler emits
the same code as before. Run `python3 tests/locals_qemu.py` from
`independent/` to exercise compiled locals through the native console.

Overflow and conversion outside 0–255
terminate with status 255. Programs can also explicitly exit with status 255,
so that status alone cannot distinguish an arithmetic fault from a requested
exit. Source is limited to 65,536 characters and 64 nested conditionals.
The executable including its header fits in one 4,096-byte page.

## Compiler and format

From `independent/`, run `python3 language/compiler.py task.iv task.ivx`.
The compiler lexes and parses the task, validates operand types and depth,
lowers to typed operations, and encodes position-independent native x86-64
instructions. It has no compiler backend or guest language runtime
dependency. It currently runs under Python on the development host.

The IVX1 file starts with a 16-byte little-endian header. It contains the
four-byte `IVX1` magic, unsigned 32-bit format version 1, unsigned 32-bit
total file size, and unsigned 32-bit entry offset from the beginning of the
file. The compiler writes 16 as the entry offset. Code expects a clean
writable stack and terminates using interrupt `0x80`, syscall 1 in RAX,
and the exit status in RDI.

The [host assembler and linker](ASSEMBLER.md) build IVX1 executables from
Intel-style assembly, including separately assembled modules with exports
and imports. The Invariant Language compiler emits IVX1 directly. Functions,
modules, allocation, and compiler self-hosting remain future work for the
language compiler.
