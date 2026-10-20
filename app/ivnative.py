"""Original x86-64 machine-code and ELF emitter. No C compiler or assembler."""
from __future__ import annotations

import struct

from ivsyntax import Program, MAX_CALL_DEPTH

CODE_OFFSET = 0x1000


class Machine:
    def __init__(self):
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str]] = []

    def emit(self, hex_bytes: str) -> None:
        self.code.extend(bytes.fromhex(hex_bytes))

    def mark(self, name: str) -> None:
        self.labels[name] = len(self.code)

    def immediate(self, value: int) -> None:
        self.emit('48 b8')  # movabs rax, imm64
        self.code.extend(struct.pack('<Q', value & (2**64 - 1)))

    def reference(self, instruction: str, label: str) -> None:
        self.emit(instruction)
        self.fixups.append((len(self.code), label))
        self.code.extend(b'\0' * 4)

    def finish(self, data_labels: dict[str, int]) -> bytes:
        for offset, name in self.fixups:
            target = data_labels[name] if name in data_labels else CODE_OFFSET + self.labels[name]
            # Branches, calls, strings and variable addresses are all relative
            # to RIP. No absolute link-time virtual address needs relocation.
            displacement = target - (CODE_OFFSET + offset + 4)
            struct.pack_into('<i', self.code, offset, displacement)
        return bytes(self.code)


def emit_elf(program: Program) -> bytes:
    machine = Machine()
    m = machine
    conditions = {'eq': '94', 'ne': '95', 'lt': '9c', 'le': '9e', 'gt': '9f', 'ge': '9d'}
    # r12 tracks generated-language calls; Linux syscalls and our helpers preserve it.
    m.emit('45 31 e4')

    def emit_body(ops, function=None):
        prefix = 'function:'+function.name+':' if function is not None else 'entry:'
        offsets = {name: -8*(i+1) for i, name in enumerate(function.variables)} if function is not None else {}
        if function is not None:
            m.mark('function:'+function.name)
            m.emit('41 81 fc')  # cmp r12d, MAX_CALL_DEPTH
            m.code.extend(struct.pack('<I', MAX_CALL_DEPTH))
            m.reference('0f 83', 'call_depth_error')
            m.emit('49 ff c4 55 48 89 e5')  # inc r12; push rbp; mov rbp,rsp
            if offsets:
                m.emit('48 81 ec')
                m.code.extend(struct.pack('<I', len(offsets)*8))
                m.emit('48 89 e7 31 c0 b9')  # zero fresh frame storage
                m.code.extend(struct.pack('<I', len(offsets)))
                m.emit('fc f3 48 ab')
            for i in range(function.arity):
                # The caller evaluates and pushes arguments from left to right.
                m.emit('48 8b 85')
                m.code.extend(struct.pack('<i', 16+8*(function.arity-1-i)))
                if function.stack_arguments:
                    m.emit('50')
                else:
                    m.emit('48 89 85')
                    m.code.extend(struct.pack('<i', -8*(i+1)))
        for index, op in enumerate(ops):
            name, arg = op.name, op.arg
            if name == 'label':
                m.mark('label:' + prefix + arg)
            elif name == 'push':
                m.immediate(arg)
                m.emit('50')
            elif name in {'load', 'addr'}:
                if arg in offsets:
                    m.emit('48 8d 85' if name == 'addr' else '48 8b 85')
                    m.code.extend(struct.pack('<i', offsets[arg]))
                else:
                    m.reference('48 8d 05' if name == 'addr' else '48 8b 05', 'data:' + arg)
                m.emit('50')
            elif name == 'store':
                m.emit('58')
                if arg in offsets:
                    m.emit('48 89 85')
                    m.code.extend(struct.pack('<i', offsets[arg]))
                else:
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
                    m.reference('0f 85', f'divide:{prefix}{index}')
                    m.emit('48 b9 00 00 00 00 00 00 00 80 48 39 c8')
                    m.reference('0f 84', 'arithmetic_error')
                    m.mark(f'divide:{prefix}{index}')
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
                m.reference('e9', 'label:' + prefix + arg)
            elif name == 'jz':
                m.emit('58 48 85 c0')
                m.reference('0f 84', 'label:' + prefix + arg)
            elif name == 'exit':
                m.emit('5f b8 3c 00 00 00 0f 05')
            elif name == 'call':
                target = arg[0] if isinstance(arg, tuple) else arg
                m.reference('e8', 'function:'+target)
                arity = program.functions[target].arity
                if arity:
                    m.emit('48 81 c4')
                    m.code.extend(struct.pack('<I', arity*8))
                m.emit('50')
            elif name == 'ret':
                m.emit('58 c9 49 ff cc c3')  # result -> rax; leave; dec r12; ret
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
                m.reference('e8', 'write_all')
            else:
                raise ValueError(f'Unsupported IR instruction: {name}')

    emit_body(program.ops)
    for function in program.functions.values():
        emit_body(function.ops, function)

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
    m.emit('48 8d 54 24 40 48 29 f2 bf 01 00 00 00')
    m.reference('e8', 'write_all')
    m.emit('c9 c3')
    # Keep stdout byte-exact across partial writes and EINTR. Other failures
    # stop the program instead of silently dropping the remaining output.
    m.mark('write_all')
    m.emit('48 85 d2')
    m.reference('0f 84', 'write_done')
    m.mark('write_again')
    m.emit('b8 01 00 00 00 0f 05 48 83 f8 fc')
    m.reference('0f 84', 'write_again')
    m.emit('48 85 c0')
    m.reference('0f 8e', 'output_error')
    m.emit('48 01 c6 48 29 c2')
    m.reference('0f 85', 'write_again')
    m.mark('write_done')
    m.emit('c3')
    m.mark('output_error')
    output_error = b'ivc runtime: standard output could not be written\n'
    m.emit('b8 01 00 00 00 bf 02 00 00 00')
    m.reference('48 8d 35', 'output_error_message')
    m.emit('ba')
    m.code.extend(struct.pack('<I', len(output_error)))
    m.emit('0f 05 bf 4a 00 00 00 b8 3c 00 00 00 0f 05')
    m.mark('output_error_message')
    m.code.extend(output_error)
    m.mark('arithmetic_error')
    error = b'ivc runtime: division by zero or signed division overflow\n'
    m.emit('b8 01 00 00 00 bf 02 00 00 00')
    m.reference('48 8d 35', 'error_message')
    m.emit('ba')
    m.code.extend(struct.pack('<I', len(error)))
    m.emit('0f 05 bf 46 00 00 00 b8 3c 00 00 00 0f 05')
    m.mark('error_message')
    m.code.extend(error)
    m.mark('call_depth_error')
    call_error = f'ivc runtime: call depth exceeds {MAX_CALL_DEPTH}\n'.encode('ascii')
    m.emit('b8 01 00 00 00 bf 02 00 00 00')
    m.reference('48 8d 35', 'call_depth_message')
    m.emit('ba')
    m.code.extend(struct.pack('<I', len(call_error)))
    m.emit('0f 05 bf 46 00 00 00 b8 3c 00 00 00 0f 05')
    m.mark('call_depth_message')
    m.code.extend(call_error)
    for name, data in program.strings.items():
        m.mark('data:' + name)
        m.code.extend(data)
    code_size = len(m.code)
    data_offset = (CODE_OFFSET + code_size + 4095) & ~4095
    data_labels = {'data:' + name: data_offset + i * 8 for i, name in enumerate(program.variables)}
    code = m.finish(data_labels)
    data = b'\0' * max(8, len(program.variables) * 8)
    # Static position-independent ELF64: ET_DYN, EM_X86_64, no interpreter,
    # dynamic loader, relocations or sections. Linux selects the load address.
    ident = b'\x7fELF\x02\x01\x01' + b'\0' * 9
    header = struct.pack('<16sHHIQQQIHHHHHH', ident, 3, 62, 1, CODE_OFFSET,
                         64, 0, 0, 64, 56, 3, 0, 0, 0)
    executable = struct.pack('<IIQQQQQQ', 1, 5, 0, 0,
                             0, CODE_OFFSET+len(code), CODE_OFFSET+len(code), 4096)
    writable = struct.pack('<IIQQQQQQ', 1, 6, data_offset, data_offset,
                           data_offset, len(data), len(data), 4096)
    stack = struct.pack('<IIQQQQQQ', 0x6474e551, 6, 0, 0, 0, 0, 0, 16)
    prefix = (header + executable + writable + stack).ljust(CODE_OFFSET, b'\0')
    return (prefix + code).ljust(data_offset, b'\0') + data
