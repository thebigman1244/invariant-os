# Invariant languages and native compiler

The 0.5 alpha introduces two experimental languages with original frontends,
a shared checked stack IR, an original x86-64 machine-code emitter, and an ELF64
writer. `ivc` is implemented in Python's standard library. Generated programs
are native Linux x86-64 executables: no Python runtime, C compiler, assembler,
linker, libc, or interpreter is needed to run them. The small built-in runtime
uses Linux syscalls. This is the first language implementation, not a finished
general-purpose language or a self-hosting compiler.

Source files use UTF-8 and have a 1 MiB byte limit. The CLI checks the opened
file's type and bounds the actual read, including a file that grows after opening.
On Linux, named pipes and device files are rejected before reading. Invalid
input leaves an existing build output intact. Ordinary UTF-8 files with Windows
line endings are supported.

## Invariant (`.iv`)

```text
print("Hello from Invariant");
let i: i64 = 1;
let total = 0;
while i <= 100 {
    total = total + i;
    i = i + 1;
}
if total == 5050 {
    print(total);
} else {
    return 1;
}
```

Statements: `let name[: i64] = expression;`, `name = expression;`,
`print(expression);`, `print("literal");`, `if expression { ... } else { ... }`,
`while expression { ... }`, `return expression;`. Semicolons are required on
simple statements. `else` is optional. Comments start with `//` or `#`.
Blocks have lexical variable scope; inner declarations can shadow outer ones.
Variables must be declared and initialized before use.

Only signed 64-bit integers and printed UTF-8 string literals exist initially.
Strings use JSON escapes. There are no string variables or implicit coercions.
Arithmetic: `+ - * / %`; comparisons: `== != < <= > >=`; unary `-` and `!`;
grouping with parentheses. Comparisons produce 0 or 1; zero is false.
Multiply/divide/modulo bind above add/subtract, then ordered comparisons, then
equality. Unary operators bind most tightly.

Add/subtract/multiply/negate wrap in two's-complement i64 arithmetic. Division
truncates toward zero; the remainder has the dividend's sign. Division by zero
and signed division overflow (`INT64_MIN / -1`, including modulo) print a runtime
error to stderr and exit 70. Literal overflow is a compile error. `return`
becomes a Linux process exit; only the low eight status bits reach the shell.
Falling off the end exits 0. `print` always appends a newline.

Functions, imports, arrays, structs, heap allocation, concurrency, a standard
library, optimization, debug symbols, and self-hosting remain future work.
Starting with ivc 0.3, both languages emit static position-independent ET_DYN executables: all
code/data references are relative to the instruction pointer, with no dynamic
loader or runtime relocations. Linux can randomize their load addresses when
[address randomization is enabled](https://docs.kernel.org/admin-guide/sysctl/kernel.html#randomize-va-space).
Real-process tests check changing code/data mappings in repeated runs of both
languages, alongside native arithmetic, control flow, memory and syscall tests.
The ELF retains separate RX code and RW data segments and a non-executable stack.
This hardening does not add memory safety or replace an app's confinement.
High-level variables use static storage; there is no recursion or call stack yet.
`print` retries interrupted writes and continues from the exact byte after a
short write. A different write error or a zero-byte write reports an output
error and exits 74. This does not change inherited signal handling (for example,
normal SIGPIPE behavior) or Low's explicit raw `syscall` instruction.

## Invariant Low (`.ivl`)

One instruction per line. Labels use `name:`. `slot name` declares a zeroed
64-bit writable location; `text name "literal"` declares UTF-8 bytes without an
implicit newline or terminator. Symbols are resolved across the entire file.

```text
text message "Hello from Invariant Low\n"
push 1
addr message
push 25
syscall 1 3
drop
push 0
exit
```

| Instruction | Effect |
| --- | --- |
| `push signed_integer` | Push an i64 |
| `load slot`, `store slot` | Push a slot's value; pop into a slot |
| `addr symbol` | Push a slot or text address |
| `read64` | Pop an address and push its 64-bit contents |
| `write64` | Pop value, then address, and write the value |
| `dup`, `drop`, `swap` | Duplicate top, discard top, swap top two |
| `add sub mul div mod` | Pop rhs, pop lhs, push result |
| `eq ne lt le gt ge` | Pop rhs, pop lhs, push comparison (0 or 1) |
| `neg`, `not` | Negate top; convert zero to 1 and nonzero to 0 |
| `jmp label`, `jz label` | Jump; or pop and jump when zero |
| `print` | Pop and print a signed integer plus newline |
| `syscall number count` | Pop 0..6 arguments into the Linux x86-64 syscall registers, push return value |
| `exit` | Pop process exit status; the data stack must then be empty |

Push syscall arguments in their natural order (fd, address, byte count for
write). The instruction's syscall number is limited to 0..2147483647 and its
argument count to 0..6. These decimal operands are checked as they are read;
oversized numbers report a compiler diagnostic, and leading zeros remain valid.
Compile-time control-flow analysis rejects stack underflows,
inconsistent depths at joins/back edges, unknown symbols, duplicate labels,
and unused stack values at exit. The initial data stack limit is 4096 values.
`read64`, `write64` and syscalls intentionally expose unsafe native operations.
Invalid addresses can fault, and programs have the same permissions as the
user executing them. Compilation and `ivc run` are not a sandbox. The run timeout
controls ordinary accidental loops, not hostile programs that escape a session.

## Commands

### Projects (ivc 0.2 / OS source alpha2)

```sh
ivc new hello
cd hello
ivc check
ivc build
ivc run
./build/hello
```

`ivc new hello-low --language low` creates the equivalent Low project. Each new
folder contains a source file, `invariant.toml`, build instructions and a
`.gitignore` for generated binaries. Existing folders are refused, including
empty folders. Names start with a letter and contain up to 64 ASCII letters,
digits, `_` or `-`; folder spaces become `-` in the default name. Use `--name`
to choose another executable name.

```toml
format = 1

[project]
name = "hello"
language = "high"
entry = "main.iv"
```

Without a source argument, `check`, `build`, `ir` and `run` find the nearest
manifest in the current directory or its parents. An explicit project folder
also works, such as `ivc build ./hello`. Invalid nearest manifests report an
error instead of silently selecting a parent project. The manifest is strictly
declarative: format 1 accepts only the fields above, with no dependency downloads
or executable hooks. The entry must stay inside the project, with `.iv` for high
or `.ivl` for low. It may be in a subfolder such as `src/main.iv`.

Project builds default to `build/NAME`. `run` rebuilds that executable, retains
it, runs from the project root and returns its exit status. Failed compilation
preserves the previous binary. Source files and the manifest cannot be used as
the output. The default build directory cannot be redirected through a symlink.
`-o PATH` overrides a project build's output; `run` keeps its default output.
These are single-entry projects; multi-file modules and dependencies are future work.

In Invariant Terminal, **Project → Open project** selects the folder. **Edit
source** opens its entry file in Invariant Editor, with highlighting for both
languages, find and guarded UTF-8 saves. **Check**, **Build** and **Run** create
separate terminal tabs, preserving diagnostics and other shell sessions.

### Individual files

```bash
ivc check /usr/share/invariant/examples/hello.iv
ivc ir /usr/share/invariant/examples/hello.iv
ivc build /usr/share/invariant/examples/hello.iv -o ./hello
./hello
ivc run /usr/share/invariant/examples/fibonacci.iv
ivc run /usr/share/invariant/examples/memory.ivl
```

`.ivl` selects Low automatically; `--language high|low` overrides detection.
For individual files, `build` requires an explicit output path and refuses to overwrite the input
source. Existing output is atomically replaced only after successful compilation.
`check`, `ir`, and `build` also work on Windows; the output always targets Linux
x86-64. `run` requires Linux x86-64 and defaults to a 10-second timeout.

For a fresh offline Linux instance, use `ivc run --isolated` with a project or
source file. Host home/project files, network, desktop sockets and inherited
credentials are unavailable. Private files disappear on exit. Missing sandbox
support stops execution rather than executing on the host. Terminal exposes
the same command as **Project → Run isolated** (Ctrl+Shift+I). Ordinary Run keeps
normal user access. See the [security model and limits](../SECURITY.md); this
profile isolates console programs and is not yet desktop-wide confinement.

In a source checkout, replace `ivc` with `python3 app/ivcompiler.py`.
