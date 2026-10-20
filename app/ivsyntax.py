"""Two small Invariant language frontends, sharing a checked stack IR."""
from __future__ import annotations

from dataclasses import dataclass, field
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
class Function:
    name: str
    arity: int
    ops: list[Op]
    variables: list[str]
    stack_arguments: bool = False
    line: int = 1


@dataclass
class Program:
    ops: list[Op]
    variables: list[str]
    strings: dict[str, bytes]
    functions: dict[str, Function] = field(default_factory=dict)


TOKEN = re.compile(r'(?P<space>\s+)|(?P<comment>\#[^\n]*|//[^\n]*)|(?P<string>"(?:[^"\\\n]|\\.)*")|(?P<number>\d+)|(?P<name>[A-Za-z_][A-Za-z_0-9]*)|(?P<op>==|!=|<=|>=|[{}();:+*/%<>=!,-])')
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z_0-9]*\Z')
KEYWORDS = {'let', 'print', 'if', 'else', 'while', 'return', 'i64', 'fn'}
MAX_ARGUMENTS = 64
MAX_FUNCTIONS = 1024
MAX_FRAME_VALUES = 4096
MAX_CALL_DEPTH = 128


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
        self.function: Function | None = None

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
        ops = self.function.ops if self.function is not None else self.program.ops
        ops.append(Op(name, arg, line or self.token.line))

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
            if self.token.text == '(':
                self.call(token.text, token.line)
            else:
                self.emit('load', self.lookup(token.text), token.line)
        else:
            self.fail('expected an i64 expression')
        while self.PRECEDENCE.get(self.token.text, -1) >= minimum:
            operator = self.take()
            self.expression(self.PRECEDENCE[operator.text] + 1)
            self.emit(self.OPERATORS[operator.text], line=operator.line)

    def call(self, name: str, line: int) -> None:
        self.take('(')
        count = 0
        if self.token.text != ')':
            while True:
                self.expression()
                count += 1
                if count > MAX_ARGUMENTS:
                    self.fail(f'calls accept at most {MAX_ARGUMENTS} arguments')
                if not self.accept(','):
                    break
        self.take(')')
        self.emit('call', (name, count), line)

    def declaration(self) -> None:
        line = self.take('fn').line
        name = self.identifier()
        if name in self.program.functions:
            self.fail(f'duplicate function {name!r}')
        if len(self.program.functions) >= MAX_FUNCTIONS:
            self.fail(f'program exceeds the {MAX_FUNCTIONS}-function limit')
        self.take('(')
        parameters = {}
        if self.token.text != ')':
            while True:
                parameter = self.identifier()
                if parameter in parameters:
                    self.fail(f'duplicate parameter {parameter!r}')
                parameters[parameter] = self.fresh('param')
                if len(parameters) > MAX_ARGUMENTS:
                    self.fail(f'functions accept at most {MAX_ARGUMENTS} arguments')
                if self.accept(':'):
                    self.take('i64')
                if not self.accept(','):
                    break
        self.take(')')
        if self.accept(':'):
            self.take('i64')
        function = Function(name, len(parameters), [], list(parameters.values()), line=line)
        self.program.functions[name] = function
        scopes = self.scopes
        self.scopes, self.function = [parameters], function
        self.block()
        self.emit('push', 0, line)
        self.emit('ret', line=line)
        self.scopes, self.function = scopes, None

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
            variables = self.function.variables if self.function is not None else self.program.variables
            variables.append(slot)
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
            self.emit('ret' if self.function is not None else 'exit', line=line)
        elif self.token.text == 'fn':
            self.fail('functions must be declared at the top level')
        else:
            name = self.identifier()
            if self.token.text == '(':
                self.call(name, line)
                self.take(';')
                self.emit('drop', line=line)
                return
            slot = self.lookup(name)
            self.take('=')
            self.expression()
            self.take(';')
            self.emit('store', slot, line)

    def parse(self) -> Program:
        while self.token.text != '<eof>':
            if self.token.text == 'fn':
                self.declaration()
            else:
                self.statement()
        self.emit('push', 0)
        self.emit('exit')
        return self.program


def parse_low(source: str) -> Program:
    """A line-oriented stack language with memory and Linux syscall access."""
    program = Program([], [], {})
    function = None
    simple = {'add', 'sub', 'mul', 'div', 'mod', 'eq', 'ne', 'lt', 'le', 'gt', 'ge',
              'neg', 'not', 'dup', 'drop', 'swap', 'print', 'exit', 'read64', 'write64'}
    for number, raw in enumerate(source.splitlines(), 1):
        tokens = lex(raw)[:-1]
        if not tokens:
            continue
        words = [token.text for token in tokens]
        op, args = words[0], words[1:]
        if op == 'fn' and len(args) == 2 and IDENTIFIER.fullmatch(args[0]) and args[1].isdecimal():
            if function is not None:
                raise CompileError(f'{number}: functions cannot be nested')
            if args[0] in program.functions:
                raise CompileError(f'{number}: duplicate function {args[0]}')
            if len(program.functions) >= MAX_FUNCTIONS:
                raise CompileError(f'{number}: program exceeds the {MAX_FUNCTIONS}-function limit')
            arity = 0
            for digit in args[1]:
                arity = arity*10+int(digit)
                if arity > MAX_ARGUMENTS:
                    raise CompileError(f'{number}: functions accept at most {MAX_ARGUMENTS} arguments')
            function = Function(args[0], arity, [], [], stack_arguments=True, line=number)
            program.functions[args[0]] = function
            continue
        if op == 'end' and not args and function is not None:
            function = None
            continue
        ops = function.ops if function is not None else program.ops
        variables = function.variables if function is not None else program.variables
        if op == 'ret' and not args:
            if function is None:
                raise CompileError(f'{number}: ret requires a function')
            ops.append(Op(op, line=number))
            continue
        if op == 'call' and len(args) == 1 and IDENTIFIER.fullmatch(args[0]):
            ops.append(Op(op, args[0], number))
            continue
        if len(words) == 2 and words[1] == ':':
            op, args = 'label', words[:1]
        if op == 'push' and len(args) == 2 and args[0] == '-':
            args = ['-' + args[1]]
        if op in simple and not args:
            ops.append(Op(op, line=number))
            continue
        if op == 'push' and len(args) == 1:
            ops.append(Op(op, integer(args[0], number), number))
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
            ops.append(Op(op, (syscall, count), number))
            continue
        if op == 'text' and len(args) == 2 and IDENTIFIER.fullmatch(args[0]) and args[1].startswith('"'):
            if args[0] in program.strings or args[0] in program.variables or args[0] in variables:
                raise CompileError(f'{number}: duplicate data symbol {args[0]}')
            try:
                program.strings[args[0]] = json.loads(args[1]).encode('utf-8')
            except (ValueError, UnicodeError):
                raise CompileError(f'{number}: expected a UTF-8 string literal') from None
            continue
        if op in {'slot', 'load', 'store', 'addr', 'jmp', 'jz', 'label'} and len(args) == 1 and IDENTIFIER.fullmatch(args[0]):
            if op == 'slot':
                if args[0] in variables or args[0] in program.strings:
                    raise CompileError(f'{number}: duplicate data symbol {args[0]}')
                variables.append(args[0])
            else:
                ops.append(Op(op, args[0], number))
            continue
        raise CompileError(f'{number}: invalid low-level instruction: {raw.strip()}')
    if function is not None:
        raise CompileError(f'{function.line}: function {function.name} needs end')
    # Falling off the program exits successfully, but must leave an empty stack.
    program.ops.extend([Op('push', 0), Op('exit')])
    return program


def validate(program: Program) -> None:
    validate_body(program, program.ops, program.variables)
    for function in program.functions.values():
        for name in function.variables:
            if name in program.strings:
                raise CompileError(f'{function.line}: duplicate data symbol {name}')
        validate_body(program, function.ops, program.variables + function.variables, function)


def validate_body(program: Program, ops: list[Op], variables: list[str], function: Function | None = None) -> None:
    labels = {}
    for index, op in enumerate(ops):
        if op.name == 'label':
            if op.arg in labels:
                raise CompileError(f'{op.line}: duplicate label {op.arg}')
            labels[op.arg] = index
    for op in ops:
        if op.name in {'jmp', 'jz'} and op.arg not in labels:
            raise CompileError(f'{op.line}: unknown label {op.arg}')
        if op.name in {'load', 'store'} and op.arg not in variables:
            raise CompileError(f'{op.line}: unknown slot {op.arg}')
        if op.name == 'addr' and op.arg not in variables and op.arg not in program.strings:
            raise CompileError(f'{op.line}: unknown data symbol {op.arg}')
        if op.name == 'call':
            target = op.arg[0] if isinstance(op.arg, tuple) else op.arg
            if target not in program.functions:
                raise CompileError(f'{op.line}: unknown function {target}')
            if isinstance(op.arg, tuple) and op.arg[1] != program.functions[target].arity:
                raise CompileError(f'{op.line}: function {target} expects {program.functions[target].arity} arguments, got {op.arg[1]}')
    effects = {'push': (0, 1), 'load': (0, 1), 'addr': (0, 1), 'store': (1, 0),
               'dup': (1, 2), 'drop': (1, 0), 'swap': (2, 2), 'print': (1, 0),
               'exit': (1, 0), 'ret': (1, 0), 'jz': (1, 0), 'neg': (1, 1), 'not': (1, 1),
               'read64': (1, 1), 'write64': (2, 0)}
    effects.update({name: (2, 1) for name in ('add', 'sub', 'mul', 'div', 'mod', 'eq', 'ne', 'lt', 'le', 'gt', 'ge')})
    initial = function.arity if function is not None and function.stack_arguments else 0
    frame_size = len(function.variables) if function is not None else 0
    if initial + frame_size > MAX_FRAME_VALUES:
        raise CompileError(f'{function.line}: function frame exceeds the {MAX_FRAME_VALUES}-value limit')
    depths, pending = {}, [(0, initial)]
    while pending:
        index, depth = pending.pop()
        if index in depths:
            if depths[index] != depth:
                raise CompileError(f'{ops[index].line}: inconsistent stack depth at control-flow merge')
            continue
        if index >= len(ops):
            raise CompileError('function can fall past its return' if function is not None else 'program can fall past its exit')
        depths[index] = depth
        op = ops[index]
        consume, produce = effects.get(op.name, (0, 0))
        if op.name == 'syscall':
            consume, produce = op.arg[1], 1
        elif op.name == 'call':
            target = op.arg[0] if isinstance(op.arg, tuple) else op.arg
            consume, produce = program.functions[target].arity, 1
        if depth < consume:
            raise CompileError(f'{op.line}: stack underflow in {op.name}')
        after = depth - consume + produce
        if after + frame_size > MAX_FRAME_VALUES:
            raise CompileError(f'{op.line}: stack or function frame exceeds the {MAX_FRAME_VALUES}-value limit')
        if op.name in {'exit', 'ret'}:
            if after:
                raise CompileError(f'{op.line}: {op.name} leaves {after} unused stack values')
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
