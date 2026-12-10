"""Compile a status-only Invariant Language task to an IVX1 executable."""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
import re
import struct
import tempfile


HEADER = struct.Struct("<4sIII")
IMAGE_LIMIT = 4096
STACK_BYTES = 4096
# Scheduled IVX1 volume-task ABI from kernel/paging.inc and kernel/tasks.inc.
DATA_PAGE_ADDRESS = 0x40004000
DATA_PAGE_BYTES = 4096
VFS_READ_SYSCALL = 13
VFS_REPLACE_SYSCALL = 17
INVALID_ARGUMENT = -22
VALUE_BYTES = 8
CALL_FRAME_SLOTS = 2  # Return address and saved frame pointer.
STACK_SLOTS = STACK_BYTES // VALUE_BYTES
SOURCE_LIMIT = 65536
NESTING_LIMIT = 64
EXIT = bytes.fromhex("b8 01 00 00 00 cd 80 0f 0b")

TOKEN = re.compile(r"#[^\n]*|[{}]|[^\s{}#]+")
INTEGER = re.compile(r"-?(?:0|[1-9][0-9]*)")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class CompileError(ValueError):
    """A diagnostic for invalid source or a program outside the target limits."""


@dataclass(frozen=True)
class Token:
    text: str
    line: int
    column: int

    def error(self, reason):
        return CompileError(f"{self.line}:{self.column}: {reason}")


@dataclass(frozen=True)
class NamedOperation:
    token: Token
    name: Token


@dataclass(frozen=True)
class Conditional:
    token: Token
    true_body: tuple[Statement, ...]
    false_body: tuple[Statement, ...]


@dataclass(frozen=True)
class Loop:
    token: Token
    condition: tuple[Statement, ...]
    body: tuple[Statement, ...]


Statement = Token | NamedOperation | Conditional | Loop


@dataclass(frozen=True)
class Function:
    name: Token
    parameters: tuple[str, ...]
    result: str
    body: tuple[Statement, ...]
    local_count: int


@dataclass(frozen=True)
class Task:
    body: tuple[Statement, ...]
    local_count: int
    functions: tuple[Function, ...] = ()


class Op(Enum):
    PUSH_I64 = auto()
    ADD_I64 = auto()
    SUB_I64 = auto()
    MUL_I64 = auto()
    EQ_I64 = auto()
    NE_I64 = auto()
    LT_I64 = auto()
    LE_I64 = auto()
    GT_I64 = auto()
    GE_I64 = auto()
    LOAD_BYTE = auto()
    STORE_BYTE = auto()
    INPUT_READ = auto()
    OUTPUT_WRITE = auto()
    TO_STATUS = auto()
    STORE_LOCAL = auto()
    LOAD_LOCAL = auto()
    CALL = auto()
    RETURN = auto()
    EXIT = auto()


@dataclass(frozen=True)
class Instruction:
    op: Op
    operand: int = 0


@dataclass(frozen=True)
class Branch:
    true_body: tuple[LoweredOperation, ...]
    false_body: tuple[LoweredOperation, ...]


@dataclass(frozen=True)
class LoweredLoop:
    condition: tuple[LoweredOperation, ...]
    body: tuple[LoweredOperation, ...]


LoweredOperation = Instruction | Branch | LoweredLoop


def lex(source):
    tokens = []
    lines = source.split("\n")
    for line_number, line in enumerate(lines, 1):
        for match in TOKEN.finditer(line):
            word = match[0]
            if word.startswith("#"):
                break
            tokens.append(Token(word, line_number, match.start() + 1))
    tokens.append(Token("", len(lines), len(lines[-1]) + 1))
    return tokens


TYPES = frozenset(("i64", "bool", "status"))
LOCAL_DECLARATIONS = frozenset(("let", "var"))
NAMED_OPERATIONS = LOCAL_DECLARATIONS | {"get", "set", "call"}


def count_locals(body):
    return sum(isinstance(part, NamedOperation) and part.token.text in LOCAL_DECLARATIONS for part in body)


def parse(tokens):
    index = 0
    functions = []
    names = set()
    while tokens[index].text == "fn":
        name = tokens[index + 1]
        validate_name(name, "function", FUNCTION_KEYWORDS)
        if name.text in names:
            raise name.error(f"duplicate function {name.text!r}")
        names.add(name.text)

        index += 2
        parameters = []
        while tokens[index].text != "->":
            parameter = tokens[index]
            if parameter.text not in TYPES:
                raise parameter.error("expected a parameter type or '->'")
            parameters.append(parameter.text)
            index += 1
        result = tokens[index + 1]
        if result.text not in TYPES:
            raise result.error("expected a function result type")
        opening = tokens[index + 2]
        if opening.text != "{":
            raise opening.error("expected '{' after function signature")
        body, index = parse_block(tokens, index + 3, 0)
        functions.append(Function(name, tuple(parameters), result.text, body, count_locals(body)))

    for token, expected in zip(tokens[index:index + 3], ("task", "status", "{")):
        if token.text != expected:
            raise token.error(f"expected {expected!r}")
    body, index = parse_block(tokens, index + 3, 0)
    trailing = tokens[index]
    if trailing.text:
        raise trailing.error("expected end of source")
    return Task(body, count_locals(body), tuple(functions))


def validate_name(token, kind, reserved):
    if not IDENTIFIER.fullmatch(token.text):
        raise token.error(f"invalid {kind} name {token.text!r}")
    if token.text in reserved:
        raise token.error(f"{kind} name {token.text!r} is reserved")


def parse_block(tokens, index, depth):
    body = []
    while True:
        token = tokens[index]
        index += 1
        if token.text == "}":
            return tuple(body), index
        if not token.text:
            raise token.error("expected '}'")
        if token.text == "{":
            raise token.error("unexpected '{'")
        if token.text == "else":
            raise token.error("unexpected 'else'")
        if token.text in NAMED_OPERATIONS:
            name = tokens[index]
            kind = "function" if token.text == "call" else "local"
            if name.text in ("", "{", "}"):
                raise name.error(f"expected a {kind} name after {token.text!r}")
            reserved = FUNCTION_KEYWORDS if kind == "function" else RESERVED_NAMES
            validate_name(name, kind, reserved)
            body.append(NamedOperation(token, name))
            index += 1
            continue
        if token.text not in ("if", "while"):
            body.append(token)
            continue
        statement, index = parse_control(tokens, index, token, depth)
        body.append(statement)


def parse_control(tokens, index, token, depth):
    conditional = token.text == "if"
    if depth == NESTING_LIMIT:
        kind = "conditional" if conditional else "loop"
        raise token.error(f"{kind} nesting exceeds {NESTING_LIMIT} levels")

    opening = tokens[index]
    if opening.text != "{":
        raise opening.error(f"expected '{{' after {token.text!r}")
    first, index = parse_block(tokens, index + 1, depth + 1)
    separator = "else" if conditional else "do"
    if tokens[index].text != separator:
        raise tokens[index].error(f"expected {separator!r} after {token.text} block")
    opening = tokens[index + 1]
    if opening.text != "{":
        raise opening.error(f"expected '{{' after {separator!r}")
    second, index = parse_block(tokens, index + 2, depth + 1)
    control = Conditional if conditional else Loop
    return control(token, first, second), index


ARITHMETIC = {"add": Op.ADD_I64, "sub": Op.SUB_I64, "mul": Op.MUL_I64}
COMPARISON = {
    "eq": Op.EQ_I64, "ne": Op.NE_I64,
    "lt": Op.LT_I64, "le": Op.LE_I64, "gt": Op.GT_I64, "ge": Op.GE_I64,
}


RESERVED_NAMES = frozenset(ARITHMETIC) | frozenset(COMPARISON) | {
    "task", "status", "bool", "i64", "to_status", "if", "else", "exit", "let", "get",
}


FUNCTION_KEYWORDS = RESERVED_NAMES | {"fn", "call", "return"}


@dataclass(frozen=True)
class CallSite:
    token: Token
    callee: int
    depth: int


@dataclass(frozen=True)
class Binding:
    slot: int
    value_type: str
    mutable: bool


@dataclass
class Lowering:
    signatures: dict[str, tuple[int, Function]]
    function: Function | None
    operand_limit: int
    peak: int
    bindings: dict[str, Binding] = field(default_factory=dict)
    calls: list[CallSite] = field(default_factory=list)


def lower_routine(body, local_count, signatures, function=None):
    fixed = local_count + (CALL_FRAME_SLOTS if function is not None else 0)
    if fixed > STACK_SLOTS:
        raise CompileError(f"local frame exceeds {STACK_BYTES} bytes")
    stack = list(function.parameters) if function is not None else []
    limit = STACK_SLOTS - fixed
    if len(stack) > limit:
        raise function.name.error(f"function arguments and frame exceed {STACK_BYTES} bytes")
    state = Lowering(signatures, function, limit, len(stack))
    return lower_block(body, stack, state, top_level=True), state


def lower(task):
    signatures = {function.name.text: (index, function)
                  for index, function in enumerate(task.functions)}
    program, state = lower_routine(task.body, task.local_count, signatures)
    functions = tuple(lower_routine(function.body, function.local_count, signatures, function)
                      for function in task.functions)
    verify_call_graph(task, state, functions)
    return program, tuple(body for body, _ in functions)


def routine_peak(state, fixed, costs):
    peak = fixed + state.peak
    for call in state.calls:
        depth = fixed + call.depth + costs[call.callee]
        if depth > STACK_SLOTS:
            raise call.token.error(f"call chain exceeds {STACK_BYTES} stack bytes")
        peak = max(peak, depth)
    return peak


def verify_call_graph(task, main, functions):
    # Compute each callee's complete cost before visiting any of its callers.
    dependencies = [{call.callee for call in state.calls} for _, state in functions]
    callers = [[] for _ in functions]
    for index, needed in enumerate(dependencies):
        for callee in needed:
            callers[callee].append(index)
    ready = deque(index for index, needed in enumerate(dependencies) if not needed)
    costs = [0] * len(functions)
    while ready:
        index = ready.popleft()
        function = task.functions[index]
        fixed = function.local_count + CALL_FRAME_SLOTS
        costs[index] = routine_peak(functions[index][1], fixed, costs)
        for caller in callers[index]:
            dependencies[caller].remove(index)
            if not dependencies[caller]:
                ready.append(caller)
    for index, needed in enumerate(dependencies):
        if needed:
            raise task.functions[index].name.error("recursive function calls are not supported")
    routine_peak(main, task.local_count, costs)


def push_type(stack, value_type, state, token):
    if len(stack) >= state.operand_limit:
        if state.operand_limit == STACK_SLOTS:
            raise token.error(f"operand stack exceeds {STACK_BYTES} bytes")
        if state.function is None:
            raise token.error(f"locals and operand stack exceed {STACK_BYTES} bytes")
        raise token.error(f"function frame and operand stack exceed {STACK_BYTES} bytes")
    stack.append(value_type)
    state.peak = max(state.peak, len(stack))


def lower_named(part, stack, state, top_level):
    token, name = part.token, part.name.text
    bindings = state.bindings
    if token.text in LOCAL_DECLARATIONS:
        if not top_level:
            raise token.error(f"{token.text} is only allowed at the top level")
        if name in bindings:
            raise part.name.error(f"duplicate local {name!r}")
        if not stack:
            raise token.error(f"{token.text} requires an operand")
        slot = len(bindings)
        bindings[name] = Binding(slot, stack.pop(), mutable=token.text == "var")
        return Instruction(Op.STORE_LOCAL, slot)
    if token.text in ("get", "set"):
        binding = bindings.get(name)
        if binding is None:
            raise part.name.error(f"undefined local {name!r}")
        if token.text == "get":
            push_type(stack, binding.value_type, state, token)
            return Instruction(Op.LOAD_LOCAL, binding.slot)
        if not binding.mutable:
            raise part.name.error(f"cannot set immutable local {name!r}")
        if stack[-1:] != [binding.value_type]:
            raise token.error(f"set {name!r} requires an operand of type {binding.value_type}")
        stack.pop()
        return Instruction(Op.STORE_LOCAL, binding.slot)

    if name not in state.signatures:
        raise part.name.error(f"undefined function {name!r}")
    index, function = state.signatures[name]
    count = len(function.parameters)
    if count and tuple(stack[-count:]) != function.parameters:
        expected = " ".join(function.parameters)
        raise token.error(f"call {name!r} requires operands of type {expected}")
    state.calls.append(CallSite(token, index, len(stack)))
    if count:
        del stack[-count:]
    push_type(stack, function.result, state, token)
    return Instruction(Op.CALL, index)


def lower_block(body, stack, state, *, top_level=False):
    program = []
    finished = None
    for part in body:
        token = part if isinstance(part, Token) else part.token
        if finished:
            raise token.error(f"operation after {finished}")
        if isinstance(part, Conditional):
            if stack[-1:] != ["bool"]:
                raise token.error("if requires a bool condition")
            stack.pop()
            true_stack = stack.copy()
            true_body = lower_block(part.true_body, true_stack, state)
            false_body = lower_block(part.false_body, stack, state)
            if stack != true_stack:
                raise token.error("if and else must leave the same stack types")
            program.append(Branch(true_body, false_body))
            continue

        if isinstance(part, Loop):
            condition_stack = stack.copy()
            condition = lower_block(part.condition, condition_stack, state)
            if condition_stack != stack + ["bool"]:
                raise token.error("while condition must leave the incoming stack types followed by a bool")
            body_stack = stack.copy()
            loop_body = lower_block(part.body, body_stack, state)
            if body_stack != stack:
                raise token.error("while body must preserve the incoming stack types")
            program.append(LoweredLoop(condition, loop_body))
            continue

        if isinstance(part, NamedOperation):
            program.append(lower_named(part, stack, state, top_level))
            continue

        word = token.text
        if INTEGER.fullmatch(word):
            if len(word.removeprefix("-")) > 19:
                raise token.error("integer does not fit i64")
            number = int(word)
            if not -(1 << 63) <= number < 1 << 63:
                raise token.error("integer does not fit i64")
            push_type(stack, "i64", state, token)
            program.append(Instruction(Op.PUSH_I64, number))
        elif word in ARITHMETIC:
            if stack[-2:] != ["i64", "i64"]:
                raise token.error(f"{word} requires two i64 operands")
            stack.pop()
            program.append(Instruction(ARITHMETIC[word]))
        elif word in COMPARISON:
            if stack[-2:] != ["i64", "i64"]:
                raise token.error(f"{word} requires two i64 operands")
            stack[-2:] = ["bool"]
            program.append(Instruction(COMPARISON[word]))
        elif word == "data_size":
            push_type(stack, "i64", state, token)
            program.append(Instruction(Op.PUSH_I64, DATA_PAGE_BYTES))
        elif word == "load8":
            if stack[-1:] != ["i64"]:
                raise token.error("load8 requires an i64 offset")
            program.append(Instruction(Op.LOAD_BYTE))
        elif word == "store8":
            if stack[-2:] != ["i64", "i64"]:
                raise token.error("store8 requires an i64 offset and an i64 byte value")
            del stack[-2:]
            program.append(Instruction(Op.STORE_BYTE))
        elif word == "input_read":
            if stack[-3:] != ["i64", "i64", "i64"]:
                raise token.error("input_read requires i64 file offset, destination offset, and count")
            stack[-3:] = ["i64"]
            program.append(Instruction(Op.INPUT_READ))
        elif word == "output_write":
            if stack[-2:] != ["i64", "i64"]:
                raise token.error("output_write requires an i64 source offset and an i64 count")
            stack.pop()
            program.append(Instruction(Op.OUTPUT_WRITE))
        elif word == "to_status":
            if stack[-1:] != ["i64"]:
                raise token.error("to_status requires an i64")
            stack[-1] = "status"
            program.append(Instruction(Op.TO_STATUS))
        elif word == "exit":
            if state.function is not None:
                raise token.error("exit is only allowed in the task")
            if not top_level:
                raise token.error("exit is only allowed at the top level")
            if stack != ["status"]:
                raise token.error("exit requires exactly one status operand")
            stack.pop()
            program.append(Instruction(Op.EXIT))
            finished = word
        elif word == "return":
            function = state.function
            if function is None or not top_level:
                raise token.error("return is only allowed at a function's top level")
            if stack != [function.result]:
                raise token.error(f"return requires exactly one {function.result} operand")
            stack.pop()
            program.append(Instruction(Op.RETURN, len(function.parameters)))
            finished = word
        else:
            raise token.error(f"unknown operation {word!r}")
    if top_level and not finished:
        if state.function is not None:
            raise state.function.name.error("function must end with return")
        raise CompileError("task must end with exit")
    return tuple(program)

MACHINE_ARITHMETIC = {
    Op.ADD_I64: bytes.fromhex("48 01 c8"),     # add rax, rcx
    Op.SUB_I64: bytes.fromhex("48 29 c8"),     # sub rax, rcx
    Op.MUL_I64: bytes.fromhex("48 0f af c1"),  # imul rax, rcx
}


MACHINE_COMPARISON = {
    Op.EQ_I64: 0x94,  # sete
    Op.NE_I64: 0x95,  # setne
    Op.LT_I64: 0x9c,  # setl
    Op.LE_I64: 0x9e,  # setle
    Op.GT_I64: 0x9f,  # setg
    Op.GE_I64: 0x9d,  # setge
}
MACHINE_LOCAL = {
    Op.STORE_LOCAL: bytes.fromhex("8f 85"),  # pop qword ptr [rbp + disp32]
    Op.LOAD_LOCAL: bytes.fromhex("ff b5"),   # push qword ptr [rbp + disp32]
}
FRAME_PROLOGUE = bytes.fromhex("48 89 e5 48 81 ec")  # mov rbp, rsp; sub rsp, imm32
POP_TEST_JUMP_IF_FALSE = bytes.fromhex("58 48 85 c0 0f 84")
TRAP = bytes.fromhex("bf ff 00 00 00") + EXIT
# Offset in RAX, optional store value in RCX, private page base in EDX.
CHECK_DATA_OFFSET = b"\x48\x3d" + struct.pack("<I", DATA_PAGE_BYTES) + b"\x0f\x83"
CHECK_BYTE_VALUE = bytes.fromhex("48 81 f9 ff 00 00 00 0f 87")
LOAD_DATA_BASE = b"\xba" + struct.pack("<I", DATA_PAGE_ADDRESS)


def jump_placeholder(code, opcode):
    code.extend(opcode)
    offset = len(code)
    code.extend(b"\0" * 4)
    return offset


def patch_jump(code, offset, target, *, suffix_bytes=0):
    struct.pack_into("<i", code, offset, target - (offset + 4 + suffix_bytes))


def emit_page_span(code):
    # RDX holds the page offset and R10 the count. Leave the address in RDX.
    page_size = struct.pack("<I", DATA_PAGE_BYTES)
    invalid_offset = jump_placeholder(code, b"\x48\x81\xfa" + page_size + b"\x0f\x87")

    # Test count <= page_size - destination without a wrapping sum.
    code.extend(b"\xb9" + page_size + bytes.fromhex("48 29 d1"))  # mov ecx, size; sub rcx, rdx
    invalid_count = jump_placeholder(code, bytes.fromhex("49 39 ca 0f 87"))  # cmp r10, rcx; ja
    code.extend(bytes.fromhex("48 81 c2") + struct.pack("<I", DATA_PAGE_ADDRESS))  # add rdx, base
    return invalid_offset, invalid_count


def emit_checked_syscall(code, number, invalid_branches):
    code.extend(b"\xb8" + struct.pack("<I", number) + b"\xcd\x80")
    done = jump_placeholder(code, b"\xe9")

    for offset in invalid_branches:
        patch_jump(code, offset, len(code))
    code.extend(bytes.fromhex("48 c7 c0") + struct.pack("<i", INVALID_ARGUMENT))  # mov rax, -22
    patch_jump(code, done, len(code))
    code.extend(b"\x50")  # push the syscall result or local error


def emit_input_read(code):
    code.extend(bytes.fromhex("41 5a 5a 5e"))  # pop count, destination offset, file offset
    invalid_file = jump_placeholder(code, bytes.fromhex("48 85 f6 0f 88"))  # test rsi, rsi; js
    invalid_span = emit_page_span(code)
    code.extend(bytes.fromhex("4c 89 ff"))  # mov rdi, r15
    emit_checked_syscall(code, VFS_READ_SYSCALL, (invalid_file, *invalid_span))


def emit_output_write(code):
    code.extend(bytes.fromhex("41 5a 5a"))  # pop count and source offset
    invalid_span = emit_page_span(code)
    code.extend(bytes.fromhex("48 89 d6 4c 89 d2 4c 89 f7"))  # RSI address, RDX count, RDI handle
    emit_checked_syscall(code, VFS_REPLACE_SYSCALL, invalid_span)


def emit_block(program, code, traps, calls):
    for instruction in program:
        if isinstance(instruction, Branch):
            # Consume the condition and skip exactly one branch at runtime.
            false_jump = jump_placeholder(code, POP_TEST_JUMP_IF_FALSE)
            emit_block(instruction.true_body, code, traps, calls)
            join_jump = jump_placeholder(code, b"\xe9")
            patch_jump(code, false_jump, len(code))
            emit_block(instruction.false_body, code, traps, calls)
            patch_jump(code, join_jump, len(code))
        elif isinstance(instruction, LoweredLoop):
            start = len(code)
            emit_block(instruction.condition, code, traps, calls)
            done = jump_placeholder(code, POP_TEST_JUMP_IF_FALSE)
            emit_block(instruction.body, code, traps, calls)
            patch_jump(code, jump_placeholder(code, b"\xe9"), start)
            patch_jump(code, done, len(code))
        else:
            op = instruction.op
            if op is Op.PUSH_I64:
                code.extend(b"\x48\xb8" + struct.pack("<q", instruction.operand) + b"\x50")
            elif op in MACHINE_ARITHMETIC:
                opcode = b"\x59\x58" + MACHINE_ARITHMETIC[op] + b"\x0f\x80"
                traps.append(jump_placeholder(code, opcode))  # jo trap
                code.extend(b"\x50")
            elif op in MACHINE_COMPARISON:
                code.extend(bytes.fromhex("59 58 48 39 c8 0f"))  # pop right, pop left, cmp
                code.extend((MACHINE_COMPARISON[op], 0xc0))  # setcc al
                code.extend(bytes.fromhex("0f b6 c0 50"))  # movzx eax, al; push rax
            elif op is Op.LOAD_BYTE:
                # Unsigned checks reject negative offsets before forming an address.
                code.extend(b"\x58")  # pop rax
                traps.append(jump_placeholder(code, CHECK_DATA_OFFSET))
                code.extend(LOAD_DATA_BASE)
                code.extend(bytes.fromhex("0f b6 04 02 50"))  # movzx eax, byte [rdx + rax]; push rax
            elif op is Op.STORE_BYTE:
                code.extend(b"\x59\x58")  # pop value, pop offset
                traps.append(jump_placeholder(code, CHECK_DATA_OFFSET))
                traps.append(jump_placeholder(code, CHECK_BYTE_VALUE))
                code.extend(LOAD_DATA_BASE)
                code.extend(bytes.fromhex("88 0c 02"))  # mov byte [rdx + rax], cl
            elif op is Op.INPUT_READ:
                emit_input_read(code)
            elif op is Op.OUTPUT_WRITE:
                emit_output_write(code)
            elif op is Op.TO_STATUS:
                # Unsigned comparison includes negative i64s in the out-of-range values.
                opcode = bytes.fromhex("48 81 3c 24 ff 00 00 00 0f 87")
                traps.append(jump_placeholder(code, opcode))  # ja trap
            elif op in MACHINE_LOCAL:
                displacement = -(instruction.operand + 1) * VALUE_BYTES
                code.extend(MACHINE_LOCAL[op] + struct.pack("<i", displacement))
            elif op is Op.CALL:
                calls.append((jump_placeholder(code, b"\xe8"), instruction.operand))
                code.extend(b"\x50")  # Push the returned RAX value.
            elif op is Op.RETURN:
                code.extend(b"\x58\xc9")  # pop rax; leave
                if instruction.operand:
                    code.extend(b"\xc2" + struct.pack("<H", instruction.operand * VALUE_BYTES))
                else:
                    code.extend(b"\xc3")
            elif op is Op.EXIT:
                code.extend(b"\x5f" + EXIT)
        if HEADER.size + len(code) + len(TRAP) > IMAGE_LIMIT:
            raise CompileError("executable exceeds one 4096-byte page")


def uses_operation(program, op):
    for operation in program:
        if isinstance(operation, Branch):
            if uses_operation(operation.true_body, op) or uses_operation(operation.false_body, op):
                return True
        elif isinstance(operation, LoweredLoop):
            if uses_operation(operation.condition, op) or uses_operation(operation.body, op):
                return True
        elif operation.op is op:
            return True
    return False


def generate(program, local_count=0, functions=()):
    functions = tuple(functions)
    routines = (program, *(body for _, body in functions))
    code = bytearray()
    # Preserve only the launch handles that the machine code actually uses.
    if any(uses_operation(body, Op.INPUT_READ) for body in routines):
        code.extend(bytes.fromhex("49 89 ff"))  # mov r15, rdi
    if any(uses_operation(body, Op.OUTPUT_WRITE) for body in routines):
        code.extend(bytes.fromhex("49 89 f6"))  # mov r14, rsi
    if local_count:
        code.extend(FRAME_PROLOGUE + struct.pack("<I", local_count * VALUE_BYTES))
    traps = []
    calls = []
    emit_block(program, code, traps, calls)
    function_offsets = []
    for function, body in functions:
        function_offsets.append(len(code))
        # Save the caller's frame pointer. The return address and original
        # arguments stay above RBP until the callee returns.
        code.extend(b"\x55")
        if function.local_count:
            code.extend(FRAME_PROLOGUE + struct.pack("<I", function.local_count * VALUE_BYTES))
        else:
            code.extend(FRAME_PROLOGUE[:3])
        for index in reversed(range(len(function.parameters))):
            offset = (CALL_FRAME_SLOTS + index) * VALUE_BYTES
            code.extend(MACHINE_LOCAL[Op.LOAD_LOCAL] + struct.pack("<i", offset))
        emit_block(body, code, traps, calls)
    for offset, function_index in calls:
        patch_jump(code, offset, function_offsets[function_index])
    trap_offset = len(code)
    code.extend(TRAP)
    for offset in traps:
        patch_jump(code, offset, trap_offset)
    return HEADER.pack(b"IVX1", 1, HEADER.size + len(code), HEADER.size) + code


def compile_source(source: str) -> bytes:
    """Compile one complete task, raising CompileError for invalid source."""
    if len(source) > SOURCE_LIMIT:
        raise CompileError("source exceeds 65536 characters")
    task = parse(lex(source))
    program, functions = lower(task)
    return generate(program, task.local_count, zip(task.functions, functions))


def write_image(output, image):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(image)
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.source.resolve() == args.output.resolve():
            raise CompileError("source and output must be different files")
        # Limit input before decoding as well as after parsing API callers' strings.
        with args.source.open("rb") as stream:
            source = stream.read(SOURCE_LIMIT * 4 + 1).decode("utf-8")
        image = compile_source(source)
        write_image(args.output, image)
    except (CompileError, OSError, UnicodeError) as error:
        parser.exit(1, f"{args.source}: {error}\n")


if __name__ == "__main__":
    main()
