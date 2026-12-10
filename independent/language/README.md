# Invariant Language

The Invariant Language compiler targets one native task with a byte-sized
exit status, typed functions, and loops. The operand stack and local
bindings contain private values.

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
| `var name` | One value of any supported type | Consumes the value and initializes a mutable local |
| `get name` | | A copy with the local's original type |
| `set name` | One value of the mutable local's original type | Consumes the value and replaces the local |
| `data_size` | | The private byte capacity as `i64` |
| `load8` | `i64` byte offset | The unsigned byte as `i64` |
| `store8` | `i64` byte offset, then `i64` byte value | Consumes both operands |
| `input_read` | `i64` file offset, `i64` data offset, `i64` count | Bytes read or a negative error as `i64` |
| `output_write` | `i64` data offset and `i64` count | Bytes committed or a negative error as `i64` |
| `while { ... } do { ... }` | The incoming stack | The same sequence of stack types |
| `call name` | The function's parameter types in order | The declared result type |
| `return` | Exactly one value of the declared result type | Returns to the caller |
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

## Local bindings

Use `value let name` to store the top operand in an immutable local.
`get name` pushes a copy and preserves its `i64`, `bool`, or `status` type.
Declare locals in the outer body of a task or function before reading them.
Both branches of a conditional can read existing locals. Names are
case-sensitive ASCII identifiers. They start with a letter or underscore
and can continue with letters, underscores, or digits. Local names are
unique within a routine. Local names use the same identifier rules with `let`, `var`, `get`,
and `set`. Contextual words such as `fn`, `call`, `return`, and
`while` remain valid wherever the parser expects a local name.

Use `value var name` to declare a mutable local in the outer body.
`value set name` replaces an existing mutable local with a value of
its original type. The compiler rejects assignment to a `let` binding.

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

## Loops

`while` evaluates its condition block first. The block must leave the
incoming stack types in order followed by one `bool`. The loop consumes
the Boolean. On true it runs the `do` block and reevaluates the condition.
On false it continues after the loop. The `do` block must leave the same
stack types it received. Either block can update a mutable local, call a
function, or contain a nested conditional or loop.

```text
task status {
    0 var index
    58 var total
    while { get index 6 lt } do {
        get total get index add set total
        get index 1 add set index
    }
    get total to_status exit
}
```

This task exits with status 73. The compiler bounds stack use across
iterations. The ordinary guest task time limit still applies.

## Private bytes

A program launched from a volume by the console or desktop receives
4,096 zeroed, writable, non-executable data bytes. Functions in the same
program share this page. Each new task receives its own page.

`data_size` pushes 4,096. Pass an offset from zero through
`data_size - 1` to `load8` or `store8`. A write also requires a value
from zero through 255. Both operations check the complete operand before
accessing the page. A negative or out-of-range operand terminates the
task with status 255. A load returns a value from zero through 255.

```text
task status {
    0 70 store8
    data_size 1 sub 3 store8
    0 load8 data_size 1 sub load8 add
    to_status exit
}
```

The example returns 73. These operations take offsets within the private
page. They cannot address other memory or open files.

## Source files

In the console, `run reader.ivx source.iv` launches a task with one
read-only source handle. `input_read` copies up to the requested byte count
from that file into the private page. The file offset is zero-based. The
data offset and count must describe a span within the 4,096-byte page.
An empty span may start at offset 4,096. A read at EOF returns zero.
A read ending past EOF returns the number of bytes available.

```text
task status {
    0 0 data_size input_read let length
    get length 0 lt if { 1 } else { 0 }
    to_status exit
}
```

An invalid span, negative file offset, or offset beyond EOF returns
`-22`. An absent or revoked source handle returns `-13`. The kernel
checks the file when reading and can return `-5` if it cannot read or
verify the bytes. On error the destination stays unchanged. The caller can
inspect the result before processing any bytes. The source grant is
released when the task exits.

## Output files

Run `run program.ivx source.iv /notes/result.iv` to grant a task one
read-only source and one replace-only target. The target must already
exist directly in the console's selected writable typed directory.
`output_write` replaces the entire target with the selected span of the
private data page. A span may be empty. A failed bounds check returns
`-22` before touching the file. A missing or revoked grant returns `-13`.
A replacement attempt that reaches the transaction revokes both grants,
so read and prepare the output before committing it.

The [native newline normalizer](examples/normalize-newlines.iv) converts
CRLF and lone CR to LF in one pass. From `independent/`, prepare a
disposable input volume and an empty target.

```sh
mkdir -p build/normalize-tree/notes
printf 'first\r\nsecond\rlast\n' > build/normalize-tree/source.iv
: > build/normalize-tree/notes/normalized.iv
python3 language/compiler.py language/examples/normalize-newlines.iv build/normalize-tree/normalize.ivx
python3 tools/mkvolume.py build/normalize.raw --tree build/normalize-tree
python3 tools/build.py --console
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/normalize.raw --export-volume build/normalized.raw
```

Enter `run normalize.ivx source.iv /notes/normalized.iv`. Status zero
indicates a committed replacement. Enter `cat /notes/normalized.iv` to
read the result and `exit` to publish the writable copy.

## Typed functions

Place function declarations before the final `task status` block. A
signature lists its input types, an arrow, and one result type. Functions
can use `i64`, `bool`, or `status` for any input or result. An empty input
list is allowed.

```text
fn sum_pair i64 i64 -> i64 {
    add return
}

fn calculate i64 i64 -> status {
    call sum_pair to_status return
}

task status {
    70 3 call calculate exit
}
```

The last input is on top of the operand stack. Each call passes only the
declared inputs and pushes a single result, leaving earlier caller
operands in place. Functions have separate local bindings. They can call
functions declared later in the file. Each function ends with one
outer-body `return` that consumes its only remaining operand. Task
termination uses `exit` in the task body.

The compiler rejects recursive call cycles and checks the maximum combined
stack use of each call chain within the 4,096-byte task stack. The check
includes local slots, live operands, argument copies, return addresses, and
saved frame pointers. Run `python3 tests/functions_qemu.py` from
`independent/` to exercise nested and reused functions in the guest.

Arithmetic overflow, an out-of-range status conversion, and an invalid
byte offset or value terminate with status 255. Programs can also request
status 255 explicitly. Source is limited to 65,536 characters and 64 levels of combined conditional and loop nesting.
The executable including its header fits in one 4,096-byte page.

## Compile inside Invariant OS

The guest compiler accepts function declarations followed by one
`task status` block. It supports signed 64-bit literals, checked arithmetic,
comparisons, typed locals, conditionals, loops, private byte access, scoped
file I/O, and typed calls and returns. It accepts up to 4,096 bytes of
ASCII source, 12 levels of control flow nesting, and 63 functions plus
the task. Each routine can declare up to 64 locals and use up to 64
operand slots. The compiler rejects recursive call cycles and call chains
that exceed the 4 KiB task stack. It emits IVX1 of up to 4,096 bytes. The
compiler itself is a two-page IVX2 program and requires a V4 volume.

From `independent/`, bootstrap the tool and prepare a typed volume with
the [uppercase example](examples/uppercase.iv) and two empty targets.
The program uses a forward call to transform each byte and scoped file
operations to read and publish the copy.

```sh
mkdir -p build/native-compile-tree/notes
python3 tools/build_native_compiler.py build/native-compile-tree/compiler.ivx
cp language/examples/uppercase.iv build/native-compile-tree/uppercase.iv
printf 'Compile in the guest.\n' > build/native-compile-tree/sample.txt
: > build/native-compile-tree/notes/uppercase.ivx
: > build/native-compile-tree/notes/result.txt
python3 tools/mkvolume.py build/native-compile.raw --tree build/native-compile-tree --expanded
python3 tools/build.py --console
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/native-compile.raw --export-volume build/native-compile-saved.raw
```

Enter these commands in the guest.

```text
run compiler.ivx uppercase.iv /notes/uppercase.ivx
run /notes/uppercase.ivx sample.txt /notes/result.txt
cat /notes/result.txt
exit
```

The compiler exits with status 0 when it publishes an executable.
It uses status 1 for invalid source or a size or depth limit, and status 2
for a grant or I/O failure. Rejected source preserves the existing target.
The example runs the compiled executable, prints the uppercased result,
and publishes the writable volume on exit. The verified QEMU bundle
includes a preformatted example at
`independent/build/examples/native-compile.raw`.

## Compiler and format

From `independent/`, run `python3 language/compiler.py task.iv task.ivx`.
The compiler lexes and parses the task, validates operand types and depth,
lowers to typed operations, and encodes position-independent native x86-64
instructions. It has no compiler backend or guest language runtime
dependency. The Python version runs on the development host.

The IVX1 file starts with a 16-byte little-endian header. It contains the
four-byte `IVX1` magic, unsigned 32-bit format version 1, unsigned 32-bit
total file size, and unsigned 32-bit entry offset from the beginning of the
file. The compiler writes 16 as the entry offset. Code expects a clean
writable stack and terminates using interrupt `0x80`, syscall 1 in RAX,
and the exit status in RDI.

Volume-launched IVX2 files use magic `IVX2` and version 2. They retain
the same total-size and entry fields and add an unsigned 32-bit data page
count at byte 16. The count must be between one and five. The entry must
follow the 20-byte header and fall within the file. All requested pages
are contiguous in virtual memory from `0x40004000`. They are private,
zeroed, writable, and non-executable. Syscall buffers must fit within one
page. IVX1 tasks retain one code page and one private data page. An
IVX2 image of up to 4,096 bytes uses the single code page at
`0x40000000`. A larger image uses two contiguous read-execute pages
starting at `0x40010000` and must be no larger than 8,192 bytes.
Use position-independent code for both layouts. Launching a two-page
image from a volume requires V4. The guarded stack and explicit file
and device grants are the same in both layouts.

The [host assembler and linker](ASSEMBLER.md) build IVX1 executables from
Intel-style assembly, including separately assembled modules with exports
and imports. The Invariant Language compiler emits IVX1 directly. Language
modules, allocation, and compiler self-hosting remain future work.
