"""Original x86-64 machine-code and ELF emitter. No C compiler or assembler."""
from __future__ import annotations

import struct

from ivsyntax import Program

BASE = 0x400000
CODE_OFFSET = 0x1000


class Machine:
    def __init__(self):
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str, bool]] = []

    def emit(self, hex_bytes: str) -> None:
        self.code.extend(bytes.fromhex(hex_bytes))

    def mark(self, name: str) -> None:
        self.labels[name] = len(self.code)

    def immediate(self, value: int) -> None:
        self.emit('48 b8')  # movabs rax, imm64
        self.code.extend(struct.pack('<Q', value & (2**64 - 1)))

    def reference(self, instruction: str, label: str, absolute: bool = False) -> None:
        self.emit(instruction)
        self.fixups.append((len(self.code), label, absolute))
        self.code.extend(b'\0' * (8 if absolute else 4))

    def finish(self, data_labels: dict[str, int]) -> bytes:
        for offset, name, absolute in self.fixups:
            target = data_labels[name] if name in data_labels else BASE + CODE_OFFSET + self.labels[name]
            if absolute:
                struct.pack_into('<Q', self.code, offset, target)
            else:
                displacement = target - (BASE + CODE_OFFSET + offset + 4)
                struct.pack_into('<i', self.code, offset, displacement)
        return bytes(self.code)


def emit_elf(program: Program) -> bytes:
    machine = Machine()
    m = machine
    conditions = {'eq': '94', 'ne': '95', 'lt': '9c', 'le': '9e', 'gt': '9f', 'ge': '9d'}
    for index, op in enumerate(program.ops):
        name, arg = op.name, op.arg
        if name == 'label':
            m.mark('label:' + arg)
        elif name == 'push':
            m.immediate(arg)
            m.emit('50')
        elif name in {'load', 'addr'}:
            m.reference('48 8d 05' if name == 'addr' else '48 8b 05', 'data:' + arg)
            m.emit('50')
        elif name == 'store':
            m.emit('58')
            m.reference('48 89 05', 'data:' + arg)
        elif name == 'dup':
            m.emit('58 50 50')
        elif name == 'drop':
            m.emit('58')
        elif name == 'swap':
            m.emit('58 5b 50 53')
        elif name in {'neg', 'not'}:
            m.emit('58')
            m.emit('48 f7 d8' if name == 'neg' else '48 85 c0 0f 94 c0 48 0f b6 c0')
            m.emit('50')
        elif name in {'add', 'sub', 'mul', 'div', 'mod', *conditions}:
            m.emit('5b 58')  # rhs -> rbx, lhs -> rax
            if name in conditions:
                m.emit('48 39 d8 0f ' + conditions[name] + ' c0 48 0f b6 c0')
            elif name in {'div', 'mod'}:
                m.emit('48 85 db')
                m.reference('0f 84', 'arithmetic_error')
                # idiv also traps on INT64_MIN / -1. Turn that into exit 70.
                m.emit('48 83 fb ff')
                m.reference('0f 85', f'divide:{index}')
                m.emit('48 b9 00 00 00 00 00 00 00 80 48 39 c8')
                m.reference('0f 84', 'arithmetic_error')
                m.mark(f'divide:{index}')
                m.emit('48 99 48 f7 fb')
                if name == 'mod':
                    m.emit('48 89 d0')
            else:
                m.emit({'add': '48 01 d8', 'sub': '48 29 d8', 'mul': '48 0f af c3'}[name])
            m.emit('50')
        elif name == 'read64':
            m.emit('58 48 8b 00 50')
        elif name == 'write64':
            m.emit('5b 58 48 89 18')  # address, value -> *address = value
        elif name == 'jmp':
            m.reference('e9', 'label:' + arg)
        elif name == 'jz':
            m.emit('58 48 85 c0')
            m.reference('0f 84', 'label:' + arg)
        elif name == 'exit':
            m.emit('5f b8 3c 00 00 00 0f 05')
        elif name == 'syscall':
            number, count = arg
            registers = ['5f', '5e', '5a', '41 5a', '41 58', '41 59']
            for register in reversed(registers[:count]):
                m.emit(register)
            m.immediate(number)
            m.emit('0f 05 50')
        elif name == 'print':
            m.emit('58')
            m.reference('e8', 'print_i64')
        elif name == 'textout':
            m.emit('b8 01 00 00 00 bf 01 00 00 00')
            m.reference('48 8d 35', 'data:' + arg)
            m.emit('ba')
            m.code.extend(struct.pack('<I', len(program.strings[arg])))
            m.emit('0f 05')
        else:
            raise ValueError(f'Unsupported IR instruction: {name}')

    # Signed decimal formatter, including INT64_MIN; output includes a newline.
    m.mark('print_i64')
    m.emit('55 48 89 e5 48 83 ec 40 48 8d 74 24 3f c6 06 0a')
    m.emit('41 b8 0a 00 00 00 45 31 c9 48 85 c0')
    m.reference('0f 89', 'digits')
    m.emit('48 f7 d8 41 b9 01 00 00 00')
    m.mark('digits')
    m.emit('31 d2 49 f7 f0 80 c2 30 48 ff ce 88 16 48 85 c0')
    m.reference('0f 85', 'digits')
    m.emit('45 85 c9')
    m.reference('0f 84', 'write_number')
    m.emit('48 ff ce c6 06 2d')
    m.mark('write_number')
    m.emit('48 8d 54 24 40 48 29 f2 bf 01 00 00 00 b8 01 00 00 00 0f 05 c9 c3')
    m.mark('arithmetic_error')
    error = b'ivc runtime: division by zero or signed division overflow\n'
    m.emit('b8 01 00 00 00 bf 02 00 00 00')
    m.reference('48 8d 35', 'error_message')
    m.emit('ba')
    m.code.extend(struct.pack('<I', len(error)))
    m.emit('0f 05 bf 46 00 00 00 b8 3c 00 00 00 0f 05')
    m.mark('error_message')
    m.code.extend(error)
    for name, data in program.strings.items():
        m.mark('data:' + name)
        m.code.extend(data)
    code_size = len(m.code)
    data_offset = (CODE_OFFSET + code_size + 4095) & ~4095
    data_labels = {'data:' + name: BASE + data_offset + i * 8 for i, name in enumerate(program.variables)}
    code = m.finish(data_labels)
    data = b'\0' * max(8, len(program.variables) * 8)
    # ELF64, little-endian, ET_EXEC, EM_X86_64, three program headers, no sections.
    ident = b'\x7fELF\x02\x01\x01' + b'\0' * 9
    header = struct.pack('<16sHHIQQQIHHHHHH', ident, 2, 62, 1, BASE + CODE_OFFSET,
                         64, 0, 0, 64, 56, 3, 0, 0, 0)
    executable = struct.pack('<IIQQQQQQ', 1, 5, CODE_OFFSET, BASE + CODE_OFFSET,
                             BASE + CODE_OFFSET, len(code), len(code), 4096)
    writable = struct.pack('<IIQQQQQQ', 1, 6, data_offset, BASE + data_offset,
                           BASE + data_offset, len(data), len(data), 4096)
    stack = struct.pack('<IIQQQQQQ', 0x6474e551, 6, 0, 0, 0, 0, 0, 16)
    prefix = (header + executable + writable + stack).ljust(CODE_OFFSET, b'\0')
    return (prefix + code).ljust(data_offset, b'\0') + data
