# Invariant function ABI 1

ivc 0.4 uses this calling convention for functions within a single high- or
low-language source file targeting Linux x86-64. Parameters and results are
signed 64-bit integers with the arithmetic rules in [Languages](LANGUAGES.md).
This version does not provide object files, cross-language linking, imports,
external C calls, variadic arguments or a stable binary library interface.

The caller evaluates arguments from left to right and pushes each eight-byte
value. An original RIP-relative `call` transfers to the function, which saves
the previous RBP and establishes its frame. Argument `i` is at
`RBP + 16 + 8 * (arity - 1 - i)`. Local slot `i` is at `RBP - 8 * (i + 1)`.
The entry body uses the Linux process entry stack and static global slots.

High-language parameters occupy the first local slots. Their incoming values
are copied into those slots; subsequent assignment changes only this call.
All remaining local slots start at zero, then declarations initialize them in
source order. Lexical scope is resolved at compilation. Low functions start
with copies of their arguments on the operand stack, below the frame storage;
their declared local slots start at zero. Caller arguments remain in place
until the call returns, so recursive/nested calls cannot consume their storage.

Every normal return consumes one operand into RAX, restores RSP/RBP and returns
to the caller. The caller removes its argument values and pushes RAX as the
expression result. Generated code treats other general registers as scratch.
R12 holds the active generated-function count and is restored to its previous
count on normal return. Internal print/write helpers preserve RBP and R12;
there is no external register-preservation or stack-alignment contract.

Function labels are private to their body. All branch/call/data fixups remain
relative to RIP. Function support retains static position-independent ET_DYN,
separate RX code and RW data, no interpreter/relocations and a non-executable
stack. Writable function frames are on the ordinary non-executable Linux stack.

Compilation limits each function to 64 arguments and 4,096 combined local slots
and operand values, and each source to 1,024 functions and 1 MiB. Control-flow
validation runs separately on every body, including functions never called by
the entry. It rejects unknown functions, wrong high-language arity, underflow,
inconsistent merges, invalid cross-body jumps and extra return operands. Low
calls consume the declared arity. High fallthrough returns zero; Low requires
an explicit return or process exit on every reachable path.

The runtime refuses the 129th active generated call, prints
`ivc runtime: call depth exceeds 128` to stderr and exits 70. Repeated sequential
calls reuse the allowance. The frame limit bounds generated local/operand
storage to about 4 MiB over 128 maximum-sized frames, plus call records and
runtime helpers. Linux stack limits and process resource policy still apply;
this is not a replacement for app confinement. Low's raw memory and syscalls
remain unsafe, and returned pointers to expired local storage are invalid.
