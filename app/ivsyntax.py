"""Two small Invariant language frontends, sharing a checked stack IR."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re


class CompileError(ValueError):
    pass


@dataclass(frozen=True)
class Token:
    text: str
    line: int
    column: int


@dataclass(frozen=True)
class Op:
    name: str
    arg: object = None
    line: int = 1


@dataclass
class Program:
    ops: list[Op]
    variables: list[str]
    strings: dict[str, bytes]


TOKEN = re.compile(r'(?P<space>\s+)|(?P<comment>\#[^\n]*|//[^\n]*)|(?P<string>"(?:[^"\\\n]|\\.)*")|(?P<number>\d+)|(?P<name>[A-Za-z_][A-Za-z_0-9]*)|(?P<op>==|!=|<=|>=|[{}();:+*/%<>=!,-])')
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z_0-9]*\Z')
KEYWORDS = {'let', 'print', 'if', 'else', 'while', 'return', 'i64'}


def lex(source: str) -> list[Token]:
    tokens = []
    offset, line, column = 0, 1, 1
    while offset < len(source):
        match = TOKEN.match(source, offset)
        if match is None:
            raise CompileError(f'{line}:{column}: unexpected character {source[offset]!r}')
        value = match.group()
        if match.lastgroup not in ('space', 'comment'):
            tokens.append(Token(value, line, column))
        if '\n' in value:
            line += value.count('\n')
            column = len(value.rsplit('\n', 1)[1]) + 1
        else:
            column += len(value)
        offset = match.end()
    return tokens + [Token('<eof>', line, column)]


def integer(text: str, line: int) -> int:
    try:
        value = int(text)
    except ValueError:
        raise CompileError(f'{line}: invalid integer {text!r}') from None
    if not -(2**63) <= value < 2**63:
        raise CompileError(f'{line}: integer is outside signed i64 range')
    return value


class Parser:
    PRECEDENCE = {'==': 1, '!=': 1, '<': 2, '>': 2, '<=': 2, '>=': 2,
                  '+': 3, '-': 3, '*': 4, '/': 4, '%': 4}
    OPERATORS = {'+': 'add', '-': 'sub', '*': 'mul', '/': 'div', '%': 'mod',
                 '==': 'eq', '!=': 'ne', '<': 'lt', '>': 'gt', '<=': 'le', '>=': 'ge'}

    def __init__(self, source: str):
        self.tokens = lex(source)
        self.index = 0
        self.program = Program([], [], {})
        self.scopes: list[dict[str, str]] = [{}]
        self.counter = 0

    @property
    def token(self) -> Token:
        return self.tokens[self.index]

    def fail(self, message: str) -> None:
        raise CompileError(f'{self.token.line}:{self.token.column}: {message}')

    def take(self, value: str | None = None) -> Token:
        token = self.token
        if value is not None and token.text != value:
            self.fail(f'expected {value!r}, got {token.text!r}')
        self.index += 1
        return token

    def accept(self, value: str) -> bool:
        if self.token.text != value:
            return False
        self.take()
        return True

    def fresh(self, prefix: str) -> str:
        self.counter += 1
        return f'{prefix}_{self.counter}'

    def emit(self, name: str, arg: object = None, line: int | None = None) -> None:
        self.program.ops.append(Op(name, arg, line or self.token.line))

    def lookup(self, name: str) -> str:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        self.fail(f'unknown variable {name!r}')

    def identifier(self) -> str:
        name = self.token.text
        if not IDENTIFIER.fullmatch(name) or name in KEYWORDS:
            self.fail('expected a variable name')
        self.take()
        return name

    def expression(self, minimum: int = 0) -> None:
        token = self.token
        if self.accept('-'):
            if self.token.text.isdecimal():
                literal = self.take()
                self.emit('push', integer('-' + literal.text, literal.line), token.line)
            else:
                self.expression(5)
                self.emit('neg', line=token.line)
        elif self.accept('!'):
            self.expression(5)
            self.emit('not', line=token.line)
        elif self.accept('('):
            self.expression()
            self.take(')')
        elif token.text.isdecimal():
            self.take()
            self.emit('push', integer(token.text, token.line), token.line)
        elif IDENTIFIER.fullmatch(token.text) and token.text not in KEYWORDS:
            self.take()
            self.emit('load', self.lookup(token.text), token.line)
        else:
            self.fail('expected an i64 expression')
        while self.PRECEDENCE.get(self.token.text, -1) >= minimum:
            operator = self.take()
            self.expression(self.PRECEDENCE[operator.text] + 1)
            self.emit(self.OPERATORS[operator.text], line=operator.line)

    def block(self) -> None:
        self.take('{')
        self.scopes.append({})
        while self.token.text not in ('}', '<eof>'):
            self.statement()
        self.take('}')
        self.scopes.pop()

    def statement(self) -> None:
        line = self.token.line
        if self.accept('let'):
            name = self.identifier()
            if name in self.scopes[-1]:
                self.fail(f'duplicate declaration {name!r}')
            if self.accept(':'):
                self.take('i64')
            self.take('=')
            self.expression()
            self.take(';')
            slot = self.fresh('var')
            self.scopes[-1][name] = slot
            self.program.variables.append(slot)
            self.emit('store', slot, line)
        elif self.accept('print'):
            self.take('(')
            if self.token.text.startswith('"'):
                token = self.take()
                try:
                    data = json.loads(token.text).encode('utf-8') + b'\n'
                except (ValueError, UnicodeError):
                    raise CompileError(f'{token.line}:{token.column}: invalid UTF-8 string literal') from None
                label = self.fresh('text')
                self.program.strings[label] = data
                self.emit('textout', label, line)
            else:
                self.expression()
                self.emit('print', line=line)
            self.take(')')
            self.take(';')
        elif self.accept('if'):
            self.expression()
            otherwise, end = self.fresh('else'), self.fresh('end')
            self.emit('jz', otherwise, line)
            self.block()
            self.emit('jmp', end, line)
            self.emit('label', otherwise, line)
            if self.accept('else'):
                self.block()
            self.emit('label', end, line)
        elif self.accept('while'):
            start, end = self.fresh('loop'), self.fresh('end')
            self.emit('label', start, line)
            self.expression()
            self.emit('jz', end, line)
            self.block()
            self.emit('jmp', start, line)
            self.emit('label', end, line)
        elif self.accept('return'):
            self.expression()
            self.take(';')
            self.emit('exit', line=line)
        else:
            name = self.identifier()
            slot = self.lookup(name)
            self.take('=')
            self.expression()
            self.take(';')
            self.emit('store', slot, line)

    def parse(self) -> Program:
        while self.token.text != '<eof>':
            self.statement()
        self.emit('push', 0)
        self.emit('exit')
        return self.program


def parse_low(source: str) -> Program:
    """A line-oriented stack language with memory and Linux syscall access."""
    program = Program([], [], {})
    simple = {'add', 'sub', 'mul', 'div', 'mod', 'eq', 'ne', 'lt', 'le', 'gt', 'ge',
              'neg', 'not', 'dup', 'drop', 'swap', 'print', 'exit', 'read64', 'write64'}
    for number, raw in enumerate(source.splitlines(), 1):
        tokens = lex(raw)[:-1]
        if not tokens:
            continue
        words = [token.text for token in tokens]
        op, args = words[0], words[1:]
        if len(words) == 2 and words[1] == ':':
            op, args = 'label', words[:1]
        if op == 'push' and len(args) == 2 and args[0] == '-':
            args = ['-' + args[1]]
        if op in simple and not args:
            program.ops.append(Op(op, line=number))
            continue
        if op == 'push' and len(args) == 1:
            program.ops.append(Op(op, integer(args[0], number), number))
            continue
        if op == 'syscall' and len(args) == 2 and all(a.isdecimal() for a in args):
            # Accumulate within each instruction bound, without constructing
            # an unbounded integer or depending on Python's digit limit.
            values = []
            for argument, maximum in zip(args, (0x7fffffff, 6)):
                value = 0
                for digit in argument:
                    value = value * 10 + int(digit)
                    if value > maximum:
                        raise CompileError(f'{number}: syscall needs a nonnegative number and 0..6 arguments')
                values.append(value)
            syscall, count = values
            program.ops.append(Op(op, (syscall, count), number))
            continue
        if op == 'text' and len(args) == 2 and IDENTIFIER.fullmatch(args[0]) and args[1].startswith('"'):
            if args[0] in program.strings or args[0] in program.variables:
                raise CompileError(f'{number}: duplicate data symbol {args[0]}')
            try:
                program.strings[args[0]] = json.loads(args[1]).encode('utf-8')
            except (ValueError, UnicodeError):
                raise CompileError(f'{number}: expected a UTF-8 string literal') from None
            continue
        if op in {'slot', 'load', 'store', 'addr', 'jmp', 'jz', 'label'} and len(args) == 1 and IDENTIFIER.fullmatch(args[0]):
            if op == 'slot':
                if args[0] in program.variables or args[0] in program.strings:
                    raise CompileError(f'{number}: duplicate data symbol {args[0]}')
                program.variables.append(args[0])
            else:
                program.ops.append(Op(op, args[0], number))
            continue
        raise CompileError(f'{number}: invalid low-level instruction: {raw.strip()}')
    # Falling off the program exits successfully, but must leave an empty stack.
    program.ops.extend([Op('push', 0), Op('exit')])
    return program


def validate(program: Program) -> None:
    labels = {}
    for index, op in enumerate(program.ops):
        if op.name == 'label':
            if op.arg in labels:
                raise CompileError(f'{op.line}: duplicate label {op.arg}')
            labels[op.arg] = index
    for op in program.ops:
        if op.name in {'jmp', 'jz'} and op.arg not in labels:
            raise CompileError(f'{op.line}: unknown label {op.arg}')
        if op.name in {'load', 'store'} and op.arg not in program.variables:
            raise CompileError(f'{op.line}: unknown slot {op.arg}')
        if op.name == 'addr' and op.arg not in program.variables and op.arg not in program.strings:
            raise CompileError(f'{op.line}: unknown data symbol {op.arg}')
    effects = {'push': (0, 1), 'load': (0, 1), 'addr': (0, 1), 'store': (1, 0),
               'dup': (1, 2), 'drop': (1, 0), 'swap': (2, 2), 'print': (1, 0),
               'exit': (1, 0), 'jz': (1, 0), 'neg': (1, 1), 'not': (1, 1),
               'read64': (1, 1), 'write64': (2, 0)}
    effects.update({name: (2, 1) for name in ('add', 'sub', 'mul', 'div', 'mod', 'eq', 'ne', 'lt', 'le', 'gt', 'ge')})
    depths, pending = {}, [(0, 0)]
    while pending:
        index, depth = pending.pop()
        if index in depths:
            if depths[index] != depth:
                raise CompileError(f'{program.ops[index].line}: inconsistent stack depth at control-flow merge')
            continue
        if index >= len(program.ops):
            raise CompileError('program can fall past its exit')
        depths[index] = depth
        op = program.ops[index]
        consume, produce = effects.get(op.name, (0, 0))
        if op.name == 'syscall':
            consume, produce = op.arg[1], 1
        if depth < consume:
            raise CompileError(f'{op.line}: stack underflow in {op.name}')
        after = depth - consume + produce
        if after > 4096:
            raise CompileError(f'{op.line}: stack exceeds the 4096-value limit')
        if op.name == 'exit':
            if after:
                raise CompileError(f'{op.line}: exit leaves {after} unused stack values')
            continue
        if op.name in {'jmp', 'jz'}:
            pending.append((labels[op.arg], after))
        if op.name != 'jmp':
            pending.append((index + 1, after))


def parse(source: str, language: str) -> Program:
    if len(source.encode('utf-8')) > 1024 * 1024:
        raise CompileError('source exceeds the 1 MiB limit')
    try:
        program = parse_low(source) if language == 'low' else Parser(source).parse()
        validate(program)
        return program
    except RecursionError:
        raise CompileError('expression or block nesting is too deep') from None
