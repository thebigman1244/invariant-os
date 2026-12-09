"""Compile a status-only Invariant Language task to an IVX1 executable."""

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
class Task:
    body: tuple[Token, ...]


class Op(Enum):
    PUSH_I64 = auto()
    ADD_I64 = auto()
    SUB_I64 = auto()
    MUL_I64 = auto()
    TO_STATUS = auto()
    EXIT = auto()


@dataclass(frozen=True)
class Instruction:
    op: Op
    operand: int = 0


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
    body = []
    for index, token in enumerate(tokens[3:], 3):
        if token.text == "}":
            trailing = tokens[index + 1]
            if trailing.text:
                raise trailing.error("expected end of source")
            return Task(tuple(body))
        if not token.text:
            raise token.error("expected '}'")
        body.append(token)
    raise tokens[-1].error("expected '{'")


ARITHMETIC = {"add": Op.ADD_I64, "sub": Op.SUB_I64, "mul": Op.MUL_I64}


def lower(task):
    stack = []
    program = []
    exited = False
    for token in task.body:
        if exited:
            raise token.error("operation after exit")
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
        elif word == "to_status":
            if stack[-1:] != ["i64"]:
                raise token.error("to_status requires an i64 operand")
            stack[-1] = "status"
            program.append(Instruction(Op.TO_STATUS))
        elif word == "exit":
            if stack != ["status"]:
                raise token.error("exit requires exactly one status operand")
            stack.pop()
            program.append(Instruction(Op.EXIT))
            exited = True
        else:
            raise token.error(f"unknown operation {word!r}")
    if not exited:
        raise CompileError("task must end with exit")
    return program


MACHINE_ARITHMETIC = {
    Op.ADD_I64: bytes.fromhex("48 01 c8"),     # add rax, rcx
    Op.SUB_I64: bytes.fromhex("48 29 c8"),     # sub rax, rcx
    Op.MUL_I64: bytes.fromhex("48 0f af c1"),  # imul rax, rcx
}


def generate(program):
    code = bytearray()
    traps = []
    for instruction in program:
        op = instruction.op
        if op is Op.PUSH_I64:
            code.extend(b"\x48\xb8" + struct.pack("<q", instruction.operand) + b"\x50")
        elif op in MACHINE_ARITHMETIC:
            code.extend(b"\x59\x58" + MACHINE_ARITHMETIC[op] + b"\x0f\x80")
            traps.append(len(code))  # jo trap
            code.extend(b"\0\0\0\0\x50")
        elif op is Op.TO_STATUS:
            # An unsigned comparison rejects both negative i64s and values above 255.
            code.extend(bytes.fromhex("48 81 3c 24 ff 00 00 00 0f 87"))
            traps.append(len(code))  # ja trap
            code.extend(b"\0" * 4)
        elif op is Op.EXIT:
            code.extend(b"\x5f" + EXIT)
        if HEADER.size + len(code) > IMAGE_LIMIT:
            raise CompileError("executable exceeds one 4096-byte page")
    trap_offset = len(code)
    code.extend(bytes.fromhex("bf ff 00 00 00") + EXIT)
    if HEADER.size + len(code) > IMAGE_LIMIT:
        raise CompileError("executable exceeds one 4096-byte page")
    for offset in traps:
        struct.pack_into("<i", code, offset, trap_offset - (offset + 4))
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
