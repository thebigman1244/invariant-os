"""Compile a status-only Invariant Language task to an IVX1 executable."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
import re
import struct
import tempfile


HEADER = struct.Struct("<4sIII")
IMAGE_LIMIT = 4096
STACK_SLOTS = 4096 // 8
SOURCE_LIMIT = 65536
NESTING_LIMIT = 64
EXIT = bytes.fromhex("b8 01 00 00 00 cd 80 0f 0b")

TOKEN = re.compile(r"#[^\n]*|[{}]|[^\s{}#]+")
INTEGER = re.compile(r"-?(?:0|[1-9][0-9]*)")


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
class Conditional:
    token: Token
    true_body: tuple[Token | Conditional, ...]
    false_body: tuple[Token | Conditional, ...]


@dataclass(frozen=True)
class Task:
    body: tuple[Token | Conditional, ...]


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
    TO_STATUS = auto()
    EXIT = auto()


@dataclass(frozen=True)
class Instruction:
    op: Op
    operand: int = 0


@dataclass(frozen=True)
class Branch:
    true_body: tuple[Instruction | Branch, ...]
    false_body: tuple[Instruction | Branch, ...]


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


def parse(tokens):
    for token, expected in zip(tokens, ("task", "status", "{")):
        if token.text != expected:
            raise token.error(f"expected {expected!r}")
    body, index = parse_block(tokens, 3, 0)
    trailing = tokens[index]
    if trailing.text:
        raise trailing.error("expected end of source")
    return Task(body)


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
        if token.text != "if":
            body.append(token)
            continue
        if depth == NESTING_LIMIT:
            raise token.error(f"conditional nesting exceeds {NESTING_LIMIT} levels")
        opening = tokens[index]
        if opening.text != "{":
            raise opening.error("expected '{' after 'if'")
        true_body, index = parse_block(tokens, index + 1, depth + 1)
        alternative = tokens[index]
        if alternative.text != "else":
            raise alternative.error("expected 'else' after if block")
        opening = tokens[index + 1]
        if opening.text != "{":
            raise opening.error("expected '{' after 'else'")
        false_body, index = parse_block(tokens, index + 2, depth + 1)
        body.append(Conditional(token, true_body, false_body))


ARITHMETIC = {"add": Op.ADD_I64, "sub": Op.SUB_I64, "mul": Op.MUL_I64}
COMPARISON = {
    "eq": Op.EQ_I64, "ne": Op.NE_I64,
    "lt": Op.LT_I64, "le": Op.LE_I64, "gt": Op.GT_I64, "ge": Op.GE_I64,
}


def lower(task):
    return lower_block(task.body, [], top_level=True)


def lower_block(body, stack, *, top_level=False):
    program = []
    exited = False
    for part in body:
        token = part.token if isinstance(part, Conditional) else part
        if exited:
            raise token.error("operation after exit")
        if isinstance(part, Conditional):
            if stack[-1:] != ["bool"]:
                raise token.error("if requires a bool condition")
            stack.pop()
            true_stack = stack.copy()
            true_body = lower_block(part.true_body, true_stack)
            false_body = lower_block(part.false_body, stack)
            if stack != true_stack:
                raise token.error("if and else must leave the same stack types")
            program.append(Branch(true_body, false_body))
            continue

        word = token.text
        if INTEGER.fullmatch(word):
            if len(word.removeprefix("-")) > 19:
                raise token.error("integer does not fit i64")
            number = int(word)
            if not -(1 << 63) <= number < 1 << 63:
                raise token.error("integer does not fit i64")
            if len(stack) == STACK_SLOTS:
                raise token.error("operand stack exceeds 4096 bytes")
            stack.append("i64")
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
        elif word == "to_status":
            if stack[-1:] != ["i64"]:
                raise token.error("to_status requires an i64 operand")
            stack[-1] = "status"
            program.append(Instruction(Op.TO_STATUS))
        elif word == "exit":
            if not top_level:
                raise token.error("exit is only allowed at the top level")
            if stack != ["status"]:
                raise token.error("exit requires exactly one status operand")
            stack.pop()
            program.append(Instruction(Op.EXIT))
            exited = True
        else:
            raise token.error(f"unknown operation {word!r}")
    if top_level and not exited:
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
TRAP = bytes.fromhex("bf ff 00 00 00") + EXIT


def jump_placeholder(code, opcode):
    code.extend(opcode)
    offset = len(code)
    code.extend(b"\0" * 4)
    return offset


def patch_jump(code, offset, target):
    struct.pack_into("<i", code, offset, target - (offset + 4))


def emit_block(program, code, traps):
    for instruction in program:
        if isinstance(instruction, Branch):
            # Consume the condition and skip exactly one branch at runtime.
            false_jump = jump_placeholder(code, bytes.fromhex("58 48 85 c0 0f 84"))
            emit_block(instruction.true_body, code, traps)
            join_jump = jump_placeholder(code, b"\xe9")
            patch_jump(code, false_jump, len(code))
            emit_block(instruction.false_body, code, traps)
            patch_jump(code, join_jump, len(code))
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
            elif op is Op.TO_STATUS:
                # Unsigned comparison includes negative i64s in the out-of-range values.
                opcode = bytes.fromhex("48 81 3c 24 ff 00 00 00 0f 87")
                traps.append(jump_placeholder(code, opcode))  # ja trap
            elif op is Op.EXIT:
                code.extend(b"\x5f" + EXIT)
        if HEADER.size + len(code) + len(TRAP) > IMAGE_LIMIT:
            raise CompileError("executable exceeds one 4096-byte page")


def generate(program):
    code = bytearray()
    traps = []
    emit_block(program, code, traps)
    trap_offset = len(code)
    code.extend(TRAP)
    for offset in traps:
        patch_jump(code, offset, trap_offset)
    return HEADER.pack(b"IVX1", 1, HEADER.size + len(code), HEADER.size) + code


def compile_source(source: str) -> bytes:
    """Compile one complete task, raising CompileError for invalid source."""
    if len(source) > SOURCE_LIMIT:
        raise CompileError("source exceeds 65536 characters")
    return generate(lower(parse(lex(source))))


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
