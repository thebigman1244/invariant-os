"""Assemble Intel-style x86-64 source into an IVX image or IVXO object."""

import argparse
from dataclasses import dataclass
from operator import eq, ge, gt, le, lt, ne
from pathlib import Path
import re
from struct import Struct

if __package__:
    from .compiler import HEADER, IMAGE_LIMIT, SOURCE_LIMIT, jump_placeholder, patch_jump, write_image
    from .include_pack import DEPTH_LIMIT, EXPANSION_LIMIT, PACK_LIMIT, canonical_include_path, decode_include_pack
    from .objectfile import ObjectModule, RELOCATION_LIMIT, SYMBOL, SYMBOL_LIMIT, encode_object
else:
    from compiler import HEADER, IMAGE_LIMIT, SOURCE_LIMIT, jump_placeholder, patch_jump, write_image
    from include_pack import DEPTH_LIMIT, EXPANSION_LIMIT, PACK_LIMIT, canonical_include_path, decode_include_pack
    from objectfile import ObjectModule, RELOCATION_LIMIT, SYMBOL, SYMBOL_LIMIT, encode_object


class AssemblyError(ValueError):
    """Invalid source or an instruction outside the assembler's supported subset."""


LABEL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
INSTRUCTION_LABEL = re.compile(LABEL.pattern + r"|\.L[A-Za-z0-9_]+")
LABEL_DELTA = re.compile(
    rf"({INSTRUCTION_LABEL.pattern})[ \t]*-[ \t]*({INSTRUCTION_LABEL.pattern})"
)
LABEL_PREFIX = re.compile(r"([^:\s]+)[ \t]*:")
STRING_ESCAPES = dict(zip('bfnrt"\\', '\b\f\n\r\t"\\'))
STRING_ESCAPE = re.compile(r"\\(.)")
STRING_LITERAL = re.compile(r'"((?:\\[bfnrt"\\]|[\x20-\x21\x23-\x5b\x5d-\x7e])*)"')
INCLUDE_DIRECTIVE = re.compile(r"\.include(?:[ \t]|$)", re.IGNORECASE | re.ASCII)
VOLUME_PATH_LITERAL = re.compile(r'"([^"\\]+)"')
MACRO_PARAMETER = re.compile(r"\\([A-Za-z_][A-Za-z0-9_]*)")
MACRO_LIMIT = 8
MACRO_ARGUMENT_LIMIT = 4
MACRO_EXPANSION_LIMIT = 128
MACRO_EXPANSION_BYTES = 512
UNSIGNED_INTEGER = r"(?:0[xX][0-9a-fA-F]+|[0-9]+)"
INTEGER = re.compile(r"[+-]?" + UNSIGNED_INTEGER)
RAW_CHARACTER = re.compile(r"'([\x20-\x7e])'")
CONSTANT_ATOM = re.compile(UNSIGNED_INTEGER + "|" + LABEL.pattern)
CONSTANT_SIGNED_ATOM = re.compile(INTEGER.pattern + "|" + LABEL.pattern)
CONSTANT_OPERATOR = re.compile(r"<<|>>|[*/+\-&|]")
CONSTANT_PRECEDENCE = {"|": 1, "&": 2, "<<": 3, ">>": 3, "+": 4, "-": 4, "*": 5, "/": 5}
COMPARISONS = {"==": eq, "!=": ne, "<": lt, "<=": le, ">": gt, ">=": ge}
LOGICAL_OPERATORS = {"||", "&&"}
LOGICAL_OPERATOR = re.compile(r"\|\||&&|<<|>>|==|!=|<=|>=|[<>*/+\-&|]")
LOGICAL_PRECEDENCE = {
    "||": 1, "&&": 2,
    **dict.fromkeys(COMPARISONS, 3),
    **{op: tier + 3 for op, tier in CONSTANT_PRECEDENCE.items()},
}
CONDITION_DEPTH_LIMIT = 16
SPACES = re.compile(r"[ \t]*")
WORD_BREAK = re.compile(r"[ \t]+")
PHYSICAL_LINE = re.compile(r"[^\r\n]*(?:\r\n|[\r\n]|$)")
CONSTANT_LIMIT = 56
RAW_CONSTANT_LIMIT = 119
CONSTANT_GROUP_LIMIT = 8
I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1
MEMORY = re.compile(
    r"(?:(byte|word|dword|qword)[ \t]+ptr[ \t]*)?\[[ \t]*([a-z][a-z0-9]*)[ \t]*"
    r"(?:\+[ \t]*([a-z][a-z0-9]*)[ \t]*(?:\*[ \t]*([1248])[ \t]*)?)?"
    r"(?:([+-])[ \t]*(" + UNSIGNED_INTEGER + "|" + LABEL.pattern + r")[ \t]*)?\]",
    re.IGNORECASE | re.ASCII,
)
RIP_MEMORY = re.compile(
    r"(?:(byte|word|dword|qword)[ \t]+ptr[ \t]*)?\[[ \t]*rip[ \t]*\+[ \t]*("
    + INSTRUCTION_LABEL.pattern + r")[ \t]*\]",
    re.IGNORECASE | re.ASCII,
)
IVX2_HEADER = Struct("<4sIIII")
IVX2_IMAGE_LIMIT = 4 * IMAGE_LIMIT
IVX2_DATA_PAGES = 9

REGISTERS = {
    name: (width, index)
    for width, names in (
        (8, "al cl dl bl spl bpl sil dil r8b r9b r10b r11b r12b r13b r14b r15b ah ch dh bh"),
        (16, "ax cx dx bx sp bp si di r8w r9w r10w r11w r12w r13w r14w r15w"),
        (32, "eax ecx edx ebx esp ebp esi edi r8d r9d r10d r11d r12d r13d r14d r15d"),
        (64, "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15"),
    )
    for index, name in enumerate(names.split())
}
REGISTER_OPS = {
    "mov": 0x89, "add": 0x01, "or": 0x09, "and": 0x21, "sub": 0x29,
    "xor": 0x31, "cmp": 0x39, "test": 0x85,
}
ALU_IMMEDIATE_GROUPS = {"add": 0, "or": 1, "and": 4, "sub": 5, "xor": 6, "cmp": 7}
ALU_IMMEDIATE_EXTENSIONS = frozenset(ALU_IMMEDIATE_GROUPS.values())
RM_GROUP_SUFFIX_BYTES = {
    0x80: 1, 0x81: 4, 0x83: 1, 0xc0: 1, 0xc1: 1, 0xc6: 1, 0xc7: 4,
    0xd0: 0, 0xd1: 0, 0xd2: 0, 0xd3: 0, 0xf6: 1, 0xf7: 4, 0xfe: 0, 0xff: 0,
}
BYTE_GROUPS = frozenset((0x80, 0xc0, 0xc6, 0xd0, 0xd2, 0xf6, 0xfe))
WORD_GROUPS = RM_GROUP_SUFFIX_BYTES.keys() - BYTE_GROUPS
MEMORY_WIDTHS = {"byte": 8, "word": 16, "dword": 32, "qword": 64}
DATA_WIDTHS = {".byte": 1, ".word": 2, ".short": 2, ".long": 4, ".quad": 8}
ALIGNMENT_DIRECTIVES = {".p2align", ".balign"}
ALIGNMENT_LIMIT = 4096
ALIGNMENT_NOP = tuple(bytes.fromhex(encoded) for encoded in (
    "", "90", "6690", "0f1f00", "0f1f4000", "0f1f440000", "660f1f440000", "0f1f8000000000",
    "0f1f840000000000", "660f1f840000000000", "662e0f1f840000000000",
))
MEMORY_OPS = {"mov": (0x89, 0x8b), "cmp": (0x39, 0x3b), "lea": (None, 0x8d)}
STACK_OPS = {"push": 0x50, "pop": 0x58}
UNARY_OPS = {"inc": 0, "dec": 1}
SHIFT_OPS = {"shl": 4, "sal": 4, "shr": 5, "sar": 7}
SHIFT_EXTENSIONS = frozenset(SHIFT_OPS.values())
SHIFT_GROUPS = frozenset((0xc0, 0xc1, 0xd0, 0xd1, 0xd2, 0xd3))
EXTEND_OPS = {"movzx": 0xb6, "movsx": 0xbe, "movsxd": 0x63}
FIXED_OPS = {"nop": b"\x90", "ret": b"\xc3", "ud2": b"\x0f\x0b"}
RAW_FIXED = {"cli": b"\xfa", "cld": b"\xfc", "hlt": b"\xf4", "lodsb": b"\xac", "pause": b"\xf3\x90"}
BRANCH_OPS = {
    "jmp": b"\xe9",
    "call": b"\xe8",
    "jo": b"\x0f\x80",
    "jno": b"\x0f\x81",
    "jb": b"\x0f\x82",
    "jc": b"\x0f\x82",
    "jae": b"\x0f\x83",
    "jnc": b"\x0f\x83",
    "je": b"\x0f\x84",
    "jz": b"\x0f\x84",
    "jne": b"\x0f\x85",
    "jnz": b"\x0f\x85",
    "jbe": b"\x0f\x86",
    "js": b"\x0f\x88",
    "jns": b"\x0f\x89",
    "jp": b"\x0f\x8a",
    "jpe": b"\x0f\x8a",
    "jnp": b"\x0f\x8b",
    "jpo": b"\x0f\x8b",
    "ja": b"\x0f\x87",
    "jl": b"\x0f\x8c",
    "jge": b"\x0f\x8d",
    "jle": b"\x0f\x8e",
    "jg": b"\x0f\x8f",
}


@dataclass(frozen=True)
class Fixup:
    line: int | str
    label: str
    displacement: int
    kind: str = "branch"
    suffix_bytes: int = 0


def register(text):
    result = REGISTERS.get(text.lower())
    if result is None:
        raise AssemblyError(f"expected a supported register, got {text!r}")
    return result


def immediate(text, width):
    if not INTEGER.fullmatch(text):
        raise AssemblyError(f"expected an integer literal, got {text!r}")
    digits = text.lstrip("+-")
    hexadecimal = digits[:2].lower() == "0x"
    if hexadecimal:
        digits = digits[2:]
    digits = digits.lstrip("0") or "0"
    if len(digits) > (16 if hexadecimal else 20):
        raise AssemblyError(f"literal does not fit {width} bits")
    value = int(digits, 16 if hexadecimal else 10)
    if text.startswith("-"):
        value = -value
    if not -(1 << (width - 1)) <= value < 1 << width:
        raise AssemblyError(f"literal does not fit {width} bits")
    return value


def constant_term(text, constants, raw=False):
    character = RAW_CHARACTER.fullmatch(text) if raw else None
    if character is not None:
        return ord(character[1])
    if INTEGER.fullmatch(text):
        value = immediate(text, 64)
        if raw and text.startswith(("0x", "0X")) and value > I64_MAX:
            value -= 1 << 64
        if I64_MIN <= value <= I64_MAX:
            return value
        raise AssemblyError("constant term must fit a signed 64-bit integer")
    try:
        return constants[text]
    except KeyError:
        raise AssemblyError(f"undefined constant {text!r}") from None


def constant_operation(op, left, right):
    match op:
        case "+":
            value = left + right
        case "-":
            value = left - right
        case "*":
            value = left * right
        case "/":
            if right == 0:
                raise AssemblyError("division by zero in constant expression")
            magnitude = abs(left) // abs(right)
            value = -magnitude if (left < 0) != (right < 0) else magnitude
        case "<<" | ">>":
            if not 0 <= right <= 63:
                raise AssemblyError("constant shift count must be between 0 and 63")
            value = left << right if op == "<<" else left >> right
        case "&":
            value = left & right
        case "|":
            value = left | right
    if not I64_MIN <= value <= I64_MAX:
        raise AssemblyError("constant expression exceeds signed 64-bit range")
    return value


def constant_expression(
    expression, constants, cursor=0, minimum_precedence=1, depth=0, allow_sign=True, *, logical=False, raw=False,
):
    cursor = SPACES.match(expression, cursor).end()
    negations = 0
    if logical:
        while expression.startswith("!", cursor):
            if negations == CONSTANT_GROUP_LIMIT:
                raise AssemblyError(f"constant expression exceeds {CONSTANT_GROUP_LIMIT} unary negations")
            cursor = SPACES.match(expression, cursor + 1).end()
            negations += 1
    if expression.startswith("(", cursor):
        if depth == CONSTANT_GROUP_LIMIT:
            raise AssemblyError(f"constant expression exceeds {CONSTANT_GROUP_LIMIT} nested groups")
        value, cursor = constant_expression(expression, constants, cursor + 1, depth=depth + 1,
                                            logical=logical, raw=raw)
        if not expression.startswith(")", cursor):
            raise AssemblyError("expected closing parenthesis in constant expression")
        cursor += 1
    else:
        atom = CONSTANT_SIGNED_ATOM if allow_sign else CONSTANT_ATOM
        character = RAW_CHARACTER.match(expression, cursor) if raw else None
        term = character or atom.match(expression, cursor)
        if term is None:
            raise AssemblyError("invalid constant expression")
        value = constant_term(term[0], constants, raw)
        cursor = term.end()

    if negations:
        value = int(bool(value) != bool(negations % 2))
    pattern, precedence_table = ((LOGICAL_OPERATOR, LOGICAL_PRECEDENCE) if logical
                                 else (CONSTANT_OPERATOR, CONSTANT_PRECEDENCE))
    compared = False
    while True:
        cursor = SPACES.match(expression, cursor).end()
        operator = pattern.match(expression, cursor)
        if operator is None:
            return value, cursor
        op = operator[0]
        precedence = precedence_table[op]
        if precedence < minimum_precedence:
            return value, cursor
        comparison = COMPARISONS.get(op)
        if comparison is not None and compared:
            raise AssemblyError("invalid condition expression: chained comparisons")
        amount, cursor = constant_expression(
            expression, constants, operator.end(), precedence + 1, depth,
            allow_sign=comparison is not None or op in LOGICAL_OPERATORS, logical=logical, raw=raw,
        )
        if comparison is not None:
            value = -int(comparison(value, amount))
            compared = True
        elif op in LOGICAL_OPERATORS:
            value = int(bool(value) and bool(amount) if op == "&&" else bool(value) or bool(amount))
        else:
            value = constant_operation(op, value, amount)


def define_constant(operands, constants, raw=False):
    require_operands(".equ", operands, 2)
    name, expression = operands
    if not SYMBOL.fullmatch(name) or name.lower() in REGISTERS or name.lower() == "rip":
        raise AssemblyError(f"invalid constant name {name!r}")
    if name in constants:
        raise AssemblyError(f"duplicate constant {name!r}")
    limit = RAW_CONSTANT_LIMIT if raw else CONSTANT_LIMIT
    if len(constants) == limit:
        raise AssemblyError(f".equ exceeds {limit} definitions")

    value, cursor = constant_expression(expression, constants, logical=True, raw=raw)
    if cursor != len(expression):
        raise AssemblyError("invalid constant expression")
    constants[name] = value


def condition_value(directive, arguments, constants, raw=False):
    if directive in (".ifdef", ".ifndef"):
        if not SYMBOL.fullmatch(arguments):
            raise AssemblyError(f"{directive} expects one constant name")
        return (arguments in constants) == (directive == ".ifdef")
    value, cursor = constant_expression(arguments, constants, logical=True, raw=raw)
    if cursor != len(arguments):
        raise AssemblyError("invalid condition expression")
    return bool(value)


@dataclass
class ConditionalBlock:
    line: int | str
    parent_active: bool
    branch_selected: bool
    seen_else: bool = False


class AssemblyConditions:
    def __init__(self, constants, raw=False):
        self.constants = constants
        self.raw = raw
        self.blocks = []
        self.active = True

    def consume(self, line, directive, arguments):
        if directive in (".if", ".ifdef", ".ifndef"):
            if len(self.blocks) == CONDITION_DEPTH_LIMIT:
                raise AssemblyError(f"conditionals exceed {CONDITION_DEPTH_LIMIT} nested blocks")
            selected = self.active and condition_value(directive, arguments, self.constants, self.raw)
            self.blocks.append(ConditionalBlock(line, self.active, selected))
            self.active = selected
        elif directive in (".elseif", ".else", ".endif"):
            if not self.blocks:
                raise AssemblyError(f"{directive} without an opening conditional")
            block = self.blocks[-1]
            if directive != ".elseif" and arguments:
                raise AssemblyError(f"{directive} expects no arguments")
            if directive == ".endif":
                self.blocks.pop()
                self.active = block.parent_active
            else:
                if block.seen_else:
                    raise AssemblyError(f"{directive} after .else")
                block.seen_else = directive == ".else"
                available = block.parent_active and not block.branch_selected
                self.active = available and (block.seen_else or condition_value(
                    directive, arguments, self.constants, self.raw,
                ))
                block.branch_selected |= self.active
        else:
            return False
        return True

    def finish(self):
        if self.blocks:
            raise AssemblyError(f"{self.blocks[-1].line}: missing .endif")


def rex(width, reg, rm, sib_index=0, *, force=False):
    # R extends the register field, X the SIB index, and B the base.
    prefix = 0x40 | ((width == 64) << 3) | ((reg >> 3) << 2) | ((sib_index >> 3) << 1) | (rm >> 3)
    return bytes((prefix,)) if prefix != 0x40 or force else b""


def register_index(index):
    # Keep high byte registers distinct until the REX decision is made.
    return index if index < 16 else index - 12


def operand_prefix(width, reg, rm, sib_index=0, *, byte_registers=()):
    prefix = rex(width, register_index(reg), register_index(rm), sib_index,
                 force=any(4 <= index <= 7 for index in byte_registers))
    if prefix and any(index >= 16 for index in byte_registers):
        raise AssemblyError("high byte registers cannot be used with a REX prefix")
    return (b"\x66" if width == 16 else b"") + prefix


def register_instruction(op, destination, source, constants):
    width, dest = register(destination)
    if INTEGER.fullmatch(source) or source in constants:
        prefix = operand_prefix(width, 0, dest, byte_registers=(dest,) if width == 8 else ())
        dest_code = register_index(dest) & 7
        if op == "mov":
            value = operand_value(source, width, constants) & ((1 << width) - 1)
            opcode = 0xb0 if width == 8 else 0xb8
            return prefix + bytes((opcode | dest_code,)) + value.to_bytes(width // 8, "little")
        opcode, extension, payload = rm_immediate(op, width, source, constants)
        modrm = 0xc0 | (extension << 3) | dest_code
        return prefix + bytes((opcode, modrm)) + payload
    if op == "mov" and source.lower() not in REGISTERS:
        raise AssemblyError(f"expected a register or integer literal, got {source!r}")
    source_width, src = register(source)
    if width != source_width:
        raise AssemblyError("register widths must match")
    byte = width == 8
    modrm = 0xc0 | ((register_index(src) & 7) << 3) | (register_index(dest) & 7)
    prefix = operand_prefix(width, src, dest, byte_registers=(src, dest) if byte else ())
    return prefix + bytes((REGISTER_OPS[op] - byte, modrm))


def rm_immediate(op, width, source, constants):
    immediate_width = min(width, 32)
    value = operand_value(source, immediate_width, constants)
    if value >= 1 << (immediate_width - 1):
        if width == 64:
            raise AssemblyError("64-bit operand requires a signed 32-bit immediate")
        value -= 1 << immediate_width
    if op in ("mov", "test"):
        opcode, extension = (0xc7 if op == "mov" else 0xf7), 0
        if width == 8:
            opcode -= 1
    else:
        extension = ALU_IMMEDIATE_GROUPS[op]
        if width == 8:
            opcode = 0x80
        else:
            opcode = 0x83 if -128 <= value <= 127 else 0x81
    size = min(RM_GROUP_SUFFIX_BYTES[opcode], immediate_width // 8)
    return opcode, extension, value.to_bytes(size, "little", signed=True)


def operand_value(text, width, constants):
    if text not in constants:
        return immediate(text, width)
    value = constants[text]
    if not -(1 << (width - 1)) <= value < 1 << width:
        raise AssemblyError(f"constant {text!r} does not fit {width} bits")
    return value


def memory_instruction(op, destination, source, constants):
    memory_first = "[" in destination
    memory, other = (destination, source) if memory_first else (source, destination)
    opcode = MEMORY_OPS[op][0 if memory_first else 1]
    if opcode is None or "[" in other:
        raise AssemblyError(f"{op} requires a supported register and memory operand")
    width, index = register(other)
    byte = width == 8
    if op == "lea" and width < 32:
        raise AssemblyError("lea requires a 32-bit or 64-bit register")
    opcode -= byte
    byte_registers = (index,) if byte else ()
    relative = RIP_MEMORY.fullmatch(memory)
    address = relative or MEMORY.fullmatch(memory)
    if address is None:
        raise AssemblyError(f"invalid memory operand {memory!r}")
    qualifier = address[1]
    if qualifier and width != MEMORY_WIDTHS[qualifier.lower()]:
        raise AssemblyError("memory operand width must match its register")
    if relative:
        return rip_memory_encoding(width, index, opcode, relative[2], byte_registers=byte_registers)

    return base_memory_encoding(address, memory, width, index, opcode, constants,
                                byte_registers=byte_registers), None


def qualified_memory(memory):
    relative = RIP_MEMORY.fullmatch(memory)
    address = relative or MEMORY.fullmatch(memory)
    if address is None or (relative is None and address[2].lower() == "rip"):
        raise AssemblyError(f"invalid memory operand {memory!r}")
    if address[1] is None:
        raise AssemblyError("memory destination requires an explicit byte, word, dword, or qword size")
    return address, bool(relative), MEMORY_WIDTHS[address[1].lower()]


def memory_immediate_instruction(op, memory, source, constants):
    address, relative, width = qualified_memory(memory)
    opcode, extension, payload = rm_immediate(op, width, source, constants)
    if relative:
        encoding, label = rip_memory_encoding(width, extension, opcode, address[2])
        return encoding, label, payload
    return base_memory_encoding(address, memory, width, extension, opcode, constants), None, payload


def indirect_call(operand, constants):
    address, relative, width = qualified_memory(operand)
    if relative or width != 64:
        raise AssemblyError("indirect call requires qword memory with one base register")
    # Near indirect CALL has a default 64-bit operand size.
    return base_memory_encoding(address, operand, 32, 2, 0xff, constants, allow_index=False)


def unary_instruction(op, operand, constants):
    extension = UNARY_OPS[op]
    return single_operand_group(operand, extension, 0xfe, 0xff, constants)


def shift_instruction(op, operand, count, constants, *, raw=False):
    if count.lower() == "cl":
        byte_opcode, payload = 0xd2, b""
    else:
        value = raw_value(count, constants) if raw else operand_value(count, 8, constants)
        if not 0 <= value <= 255:
            raise AssemblyError("shift count must be between 0 and 255")
        if value == 1:
            byte_opcode, payload = 0xd0, b""
        else:
            byte_opcode, payload = 0xc0, bytes((value,))
    encoding, label = single_operand_group(operand, SHIFT_OPS[op], byte_opcode, byte_opcode + 1, constants)
    return encoding, label, payload


def single_operand_group(operand, extension, byte_opcode, wide_opcode, constants):
    if "[" in operand:
        address, relative, width = qualified_memory(operand)
        opcode = byte_opcode if width == 8 else wide_opcode
        if relative:
            return rip_memory_encoding(width, extension, opcode, address[2])
        return base_memory_encoding(address, operand, width, extension, opcode, constants), None
    width, index = register(operand)
    opcode = byte_opcode if width == 8 else wide_opcode
    prefix = operand_prefix(width, 0, index, byte_registers=(index,) if width == 8 else ())
    modrm = 0xc0 | (extension << 3) | (register_index(index) & 7)
    return prefix + bytes((opcode, modrm)), None


def extend_instruction(op, destination, source, constants):
    width, dest = register(destination)
    from_memory = "[" in source
    if from_memory:
        relative = RIP_MEMORY.fullmatch(source)
        address = relative or MEMORY.fullmatch(source)
        if address is None or (address[1] is None and op != "movsxd"):
            raise AssemblyError("extending memory source requires a matching size")
        source_width = MEMORY_WIDTHS[address[1].lower()] if address[1] else 32
    else:
        source_width, src = register(source)

    if op == "movsxd":
        if width != 64 or source_width != 32:
            raise AssemblyError("movsxd requires a 64-bit destination and a 32-bit source")
        escape, opcode = b"", 0x63
    else:
        if source_width not in (8, 16) or width <= source_width:
            raise AssemblyError(f"{op} requires a wider destination and an 8-bit or 16-bit source")
        escape, opcode = b"\x0f", EXTEND_OPS[op] + (source_width == 16)

    if from_memory:
        if relative:
            return rip_memory_encoding(width, dest, opcode, address[2], escape=escape)
        return base_memory_encoding(address, source, width, dest, opcode, constants, escape=escape), None
    byte_registers = (src,) if source_width == 8 else ()
    prefix = operand_prefix(width, dest, src, byte_registers=byte_registers)
    modrm = 0xc0 | ((dest & 7) << 3) | (register_index(src) & 7)
    return prefix + escape + bytes((opcode, modrm)), None


def rip_memory_encoding(width, reg_field, opcode, label, *, byte_registers=(), escape=b""):
    label_name(label)
    if label.lower() in REGISTERS:
        raise AssemblyError("RIP-relative memory requires an instruction label or import")
    modrm = ((register_index(reg_field) & 7) << 3) | 5
    prefix = operand_prefix(width, reg_field, 0, byte_registers=byte_registers)
    return prefix + escape + bytes((opcode, modrm)), label


def base_memory_encoding(
    address, memory, width, reg_field, opcode, constants, *, byte_registers=(), escape=b"", allow_index=True,
):
    _, base_text, index_text, scale_text, sign, term = address.groups()
    # An unscaled name after the base can be an index or a displacement.
    if index_text in constants and scale_text is None and term is None:
        sign, term, index_text = "+", index_text, None
    if index_text and not allow_index:
        raise AssemblyError("indirect call requires qword memory with one base register")
    base_width, base = register(base_text)
    if base_width != 64:
        raise AssemblyError("memory base must be a 64-bit register")
    sib_index = 0
    scale = 0
    if index_text:
        index_width, sib_index = register(index_text)
        if index_width != 64 or sib_index == 4:
            raise AssemblyError("memory index must be a 64-bit register other than rsp")
        if scale_text:
            scale = int(scale_text).bit_length() - 1
    displacement = 0
    if sign:
        if term in constants:
            displacement = constants[term] if sign == "+" else -constants[term]
        elif INTEGER.fullmatch(term):
            displacement = immediate(sign + term, 32)
        else:
            raise AssemblyError(f"invalid memory operand {memory!r}")
    if not -(1 << 31) <= displacement < 1 << 31:
        raise AssemblyError("memory displacement must fit a signed 32-bit integer")

    base_field = base & 7
    if displacement == 0 and base_field != 5:
        displacement_bytes = b""
    elif -128 <= displacement <= 127:
        displacement_bytes = displacement.to_bytes(1, "little", signed=True)
    else:
        displacement_bytes = displacement.to_bytes(4, "little", signed=True)
    mode = {0: 0, 1: 1, 4: 2}[len(displacement_bytes)]
    sib = b""
    if index_text:
        sib = bytes(((scale << 6) | ((sib_index & 7) << 3) | base_field,))
    elif base_field == 4:
        sib = b"\x24"
    rm = 4 if sib else base_field
    modrm = (mode << 6) | ((register_index(reg_field) & 7) << 3) | rm
    prefix = operand_prefix(width, reg_field, base, sib_index, byte_registers=byte_registers)
    return prefix + escape + bytes((opcode, modrm)) + sib + displacement_bytes


def label_name(text):
    if not INSTRUCTION_LABEL.fullmatch(text):
        raise AssemblyError(f"invalid label {text!r}")
    return text


def require_operands(op, operands, count):
    if len(operands) != count or any(not operand for operand in operands):
        raise AssemblyError(f"{op} expects {count} operand{'s' if count != 1 else ''}")


def strip_comment(line, raw=False):
    quoted = escaped = False
    literal_end = 0
    for offset, char in enumerate(line):
        if offset < literal_end:
            continue
        if raw and not quoted and char == "'" and RAW_CHARACTER.match(line, offset):
            literal_end = offset + 3
        elif escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and char in "#;":
            return line[:offset].strip(" \t")
    return line.strip(" \t")


def include_path(name):
    try:
        return canonical_include_path(name)
    except ValueError as error:
        raise AssemblyError(str(error)) from error


@dataclass(frozen=True)
class AssemblyMacro:
    parameters: tuple[str, ...]
    body: tuple[str, ...]


MACRO_INSTRUCTIONS = (set(REGISTER_OPS) | set(MEMORY_OPS) | set(STACK_OPS) | set(UNARY_OPS)
                      | set(SHIFT_OPS) | set(EXTEND_OPS) | set(FIXED_OPS) | set(BRANCH_OPS) | {"int"})
RAW_MACRO_INSTRUCTIONS = MACRO_INSTRUCTIONS | set(RAW_FIXED) | {"rep", "in", "out", "imul", "loop", "rol"}


def read_macro(arguments, physical_lines, active, raw=False):
    words = WORD_BREAK.split(arguments, maxsplit=1)
    name = words[0]
    parameters = tuple(part.strip() for part in words[1].split(",")) if len(words) == 2 else ()
    if active and (not SYMBOL.fullmatch(name) or len(parameters) > MACRO_ARGUMENT_LIMIT
                   or len(set(parameters)) != len(parameters) or not all(map(SYMBOL.fullmatch, parameters))):
        raise AssemblyError(".macro expects a name and up to four unique parameter names")
    body = []
    supported_instructions = RAW_MACRO_INSTRUCTIONS if raw else MACRO_INSTRUCTIONS
    for _, physical in physical_lines:
        text = strip_comment(physical[0].rstrip("\r\n"), raw)
        op = WORD_BREAK.split(text, maxsplit=1)[0].lower()
        if op == ".endm":
            if text.lower() != ".endm":
                raise AssemblyError(".endm expects no arguments")
            return name, AssemblyMacro(parameters, tuple(body))
        if op == ".macro":
            raise AssemblyError("nested .macro definitions are unsupported")
        if active and text:
            if op not in supported_instructions:
                raise AssemblyError("macro bodies accept supported instructions only")
            parameters_used = MACRO_PARAMETER.findall(text)
            if any(item not in parameters for item in parameters_used) or "\\" in MACRO_PARAMETER.sub("", text):
                raise AssemblyError("unknown macro parameter")
            body.append(text)
    raise AssemblyError("missing .endm")


def macro_expansion(name, arguments, macro):
    operands = [part.strip() for part in arguments.split(",")] if arguments else []
    if (len(operands) != len(macro.parameters)
            or any(not SYMBOL.fullmatch(part) and not INTEGER.fullmatch(part) for part in operands)):
        raise AssemblyError(f"{name} expects {len(macro.parameters)} literal arguments")
    bindings = dict(zip(macro.parameters, operands))
    lines = [MACRO_PARAMETER.sub(lambda match: bindings[match[1]], line) for line in macro.body]
    length = sum(len(line) + 1 for line in lines)
    if length > MACRO_EXPANSION_BYTES:
        raise AssemblyError(f"macro expansion exceeds {MACRO_EXPANSION_BYTES} bytes")
    return lines, length


def assembly_lines(source, conditions, include_file, packed_member):
    bound_path = None
    bound_text = None
    if include_file is not None:
        name, bound_text = include_file
        bound_path = include_path(name)
        if len(bound_text) > SOURCE_LIMIT:
            raise AssemblyError(f"included source exceeds {SOURCE_LIMIT} characters")
    expanded_length = len(source)
    expansions = 0
    macro_expansions = 0
    macros = {}

    def resolve(path, active):
        if packed_member is None:
            if active:
                raise AssemblyError("nested .include is unsupported")
            if expansions:
                raise AssemblyError("only one .include is supported")
            if path != bound_path:
                raise AssemblyError(f"no source granted for {path!r}")
            return bound_text
        member = packed_member(path)
        if member is None:
            raise AssemblyError(f"no source granted for {path!r}")
        if path in active:
            raise AssemblyError(f"include cycle at {path!r}")
        if len(active) == DEPTH_LIMIT or expansions == EXPANSION_LIMIT:
            raise AssemblyError("include pack expansion limit exceeded")
        return member.decode("utf-8")

    def expand(current, active, outer_suffix=False):
        nonlocal expanded_length, expansions, macro_expansions
        physical_lines = enumerate(PHYSICAL_LINE.finditer(current), 1)
        for line, physical in physical_lines:
            text = strip_comment(physical[0].rstrip("\r\n"), conditions.raw)
            if not text:
                continue
            location = f"{active[-1]}:{line}" if active else line
            words = WORD_BREAK.split(text, maxsplit=1)
            name = words[0]
            arguments = words[1] if len(words) == 2 else ""
            try:
                if name.lower() == ".endm":
                    raise AssemblyError(".endm without an opening macro")
                if name.lower() == ".macro":
                    macro_name, macro = read_macro(arguments, physical_lines, conditions.active, conditions.raw)
                    if conditions.active:
                        if macro_name in macros or len(macros) == MACRO_LIMIT:
                            raise AssemblyError("duplicate macro name or too many macros")
                        macros[macro_name] = macro
                    yield location, None
                    continue
                if name in macros and conditions.active:
                    if macro_expansions == MACRO_EXPANSION_LIMIT:
                        raise AssemblyError("too many macro expansions")
                    lines, length = macro_expansion(name, arguments, macros[name])
                    expanded_length += length - len(physical[0])
                    if expanded_length > SOURCE_LIMIT:
                        raise AssemblyError(f"expanded source exceeds {SOURCE_LIMIT} characters")
                    macro_expansions += 1
                    yield location, None
                    for expanded in lines:
                        yield location, expanded
                    continue
            except AssemblyError as error:
                raise AssemblyError(f"{location}: {error}") from error
            if not INCLUDE_DIRECTIVE.match(text):
                yield location, text
                continue
            if not conditions.active:
                continue
            try:
                directive = VOLUME_PATH_LITERAL.fullmatch(arguments)
                if directive is None:
                    raise AssemblyError(".include expects one quoted typed volume path")
                path = include_path(directive[1])
                dependency = resolve(path, active)
                suffix = outer_suffix or physical.end() < len(current)
                if dependency and suffix and not dependency.endswith(("\r", "\n")):
                    dependency += "\n"
                expanded_length += len(dependency) - len(physical[0])
                if expanded_length > SOURCE_LIMIT:
                    raise AssemblyError(f"expanded source exceeds {SOURCE_LIMIT} characters")
            except (AssemblyError, UnicodeError) as error:
                raise AssemblyError(f"{location}: {error}") from error
            expansions += 1
            yield location, None
            yield from expand(dependency, (*active, path), suffix)

    yield from expand(source, ())


def string_data(op, text, available, image_limit):
    result = bytearray()
    terminator = b"\0" if op == ".asciz" else b""
    cursor = 0
    while True:
        match = STRING_LITERAL.match(text, SPACES.match(text, cursor).end())
        if match is None:
            raise AssemblyError(f"{op} expects a quoted ASCII string with supported escapes")
        decoded = STRING_ESCAPE.sub(lambda escape: STRING_ESCAPES[escape[1]], match[1]).encode("ascii")
        if len(result) + len(decoded) + len(terminator) > available:
            raise AssemblyError(f"{op} exceeds the {image_limit}-byte image limit")
        result.extend(decoded)
        result.extend(terminator)
        cursor = SPACES.match(text, match.end()).end()
        if cursor == len(text):
            return result
        if text[cursor] != ",":
            raise AssemblyError(f"{op} expects a comma between strings")
        cursor += 1


def emit_data(op, operands, code, constants, deltas, line, raw=False):
    width = DATA_WIDTHS[op]
    bits = width * 8
    for operand in operands:
        if op == ".long":
            difference = LABEL_DELTA.fullmatch(operand)
            if difference and not all(name in constants for name in difference.groups()):
                target, base = difference.groups()
                deltas.append((len(code), target, base, line))
                code.extend(bytes(width))
                continue
        value, end = constant_expression(operand, constants, raw=raw)
        if end != len(operand):
            raise AssemblyError("invalid constant expression")
        if not -(1 << (bits - 1)) <= value < 1 << bits:
            raise AssemblyError(f"{op} operand outside the {bits}-bit range")
        code.extend(value.to_bytes(width, "little", signed=value < 0))


def alignment_padding(op, operands, constants, offset, image_limit, *, raw=False):
    if (not 1 <= len(operands) <= 3 or not operands[0]
            or (len(operands) > 1 and not operands[-1])):
        raise AssemblyError(f"{op} expects alignment and optional fill and maximum skip")
    values = [None, 0x90, None]
    for index, operand in enumerate(operands):
        if operand:
            value, cursor = constant_expression(operand, constants, raw=raw)
            if cursor != len(operand):
                raise AssemblyError("invalid alignment expression")
            values[index] = value
    alignment, fill, maximum = values
    if op == ".p2align":
        if not 0 <= alignment < ALIGNMENT_LIMIT.bit_length():
            raise AssemblyError("alignment exponent must be between 0 and 12")
        alignment = 1 << alignment
    elif alignment == 0:
        alignment = 1
    if not 1 <= alignment <= ALIGNMENT_LIMIT or alignment & (alignment - 1):
        raise AssemblyError("byte alignment must be a power of two from 1 to 4096")
    if not 0 <= fill <= 255:
        raise AssemblyError("alignment fill must fit an unsigned byte")
    if maximum is not None and maximum < 1:
        raise AssemblyError("maximum alignment skip must be positive")
    count = -offset % alignment
    if maximum is not None and count > maximum:
        return b""
    if count > image_limit - offset:
        raise AssemblyError(f"{op} exceeds the {image_limit}-byte image limit")
    if fill != 0x90:
        return bytes((fill,)) * count
    full, tail = divmod(count, len(ALIGNMENT_NOP) - 1)
    return ALIGNMENT_NOP[-1] * full + ALIGNMENT_NOP[tail]


def emit_memory(code, fixups, line, encoding, label, payload=b""):
    if label is None:
        code.extend(encoding)
    else:
        offset = jump_placeholder(code, encoding)
        fixups.append(Fixup(line, label, offset, "RIP-relative", len(payload)))
    code.extend(payload)


def raw_operands(arguments):
    if not arguments:
        return []
    fields = []
    start = 0
    for token in re.finditer(RAW_CHARACTER.pattern + "|,", arguments):
        if token[0] == ",":
            fields.append(arguments[start:token.start()].strip(" \t"))
            start = token.end()
    fields.append(arguments[start:].strip(" \t"))
    return fields


def raw_value(operand, constants):
    value, end = constant_expression(operand, constants, raw=True)
    if end != len(operand):
        raise AssemblyError("invalid raw constant expression")
    return value


def emit_raw(op, operands, code, fixups, line, constants):
    if op in RAW_FIXED:
        require_operands(op, operands, 0)
        code.extend(RAW_FIXED[op])
    elif op == "rep":
        if [operand.lower() for operand in operands] != ["stosq"]:
            raise AssemblyError("rep requires stosq")
        code.extend(b"\xf3\x48\xab")
    elif op in ("in", "out"):
        expected = ["al", "dx"] if op == "in" else ["dx", "al"]
        if [operand.lower() for operand in operands] != expected:
            raise AssemblyError(f"{op} requires {', '.join(expected)}")
        code.append(0xec if op == "in" else 0xee)
    elif op == "imul":
        require_operands(op, operands, 2)
        width, dest = register(operands[0])
        source_width, src = register(operands[1])
        if width != 64 or source_width != 64:
            raise AssemblyError("imul requires two 64-bit registers")
        code.extend(rex(64, dest, src) + bytes((0x0f, 0xaf, 0xc0 | ((dest & 7) << 3) | (src & 7))))
    elif op == "jmp" and len(operands) == 1 and operands[0].lower() in REGISTERS:
        width, dest = register(operands[0])
        if width != 64:
            raise AssemblyError("indirect jmp requires a 64-bit register")
        code.extend(rex(32, 0, dest) + bytes((0xff, 0xe0 | (dest & 7))))
    elif op == "loop":
        require_operands(op, operands, 1)
        label = label_name(operands[0])
        fixups.append(Fixup(line, label, len(code) + 1, "rel8 loop"))
        code.extend(b"\xe2\x00")
    elif op == "rol":
        require_operands(op, operands, 2)
        width, index = register(operands[0])
        if width != 64:
            raise AssemblyError("rol requires a 64-bit register")
        if operands[1].lower() == "cl":
            opcode, immediate_bytes = 0xd3, b""
        else:
            count = raw_value(operands[1], constants)
            if not 0 <= count <= 255:
                raise AssemblyError("rotate count must be between 0 and 255")
            opcode, immediate_bytes = (0xd1, b"") if count == 1 else (0xc1, bytes((count,)))
        code.extend(rex(64, 0, index) + bytes((opcode, 0xc0 | (index & 7))) + immediate_bytes)
    else:
        return False
    return True


def emit(op, operands, code, fixups, line, constants, *, raw=False):
    if op in FIXED_OPS:
        require_operands(op, operands, 0)
        code.extend(FIXED_OPS[op])
    elif (op in REGISTER_OPS and len(operands) == 2 and "[" in operands[0]
          and (INTEGER.fullmatch(operands[1]) or operands[1] in constants)):
        emit_memory(code, fixups, line, *memory_immediate_instruction(op, *operands, constants))
    elif op in MEMORY_OPS and (op == "lea" or any("[" in operand for operand in operands)):
        require_operands(op, operands, 2)
        emit_memory(code, fixups, line, *memory_instruction(op, *operands, constants))
    elif op in REGISTER_OPS:
        require_operands(op, operands, 2)
        code.extend(register_instruction(op, *operands, constants))
    elif op in UNARY_OPS:
        require_operands(op, operands, 1)
        emit_memory(code, fixups, line, *unary_instruction(op, operands[0], constants))
    elif op in SHIFT_OPS:
        require_operands(op, operands, 2)
        emit_memory(code, fixups, line, *shift_instruction(op, *operands, constants, raw=raw))
    elif op in EXTEND_OPS:
        require_operands(op, operands, 2)
        emit_memory(code, fixups, line, *extend_instruction(op, *operands, constants))
    elif op in STACK_OPS:
        require_operands(op, operands, 1)
        width, index = register(operands[0])
        if width != 64:
            raise AssemblyError(f"{op} requires a 64-bit register")
        code.extend(rex(32, 0, index) + bytes((STACK_OPS[op] | (index & 7),)))
    elif op in BRANCH_OPS:
        require_operands(op, operands, 1)
        label = label_name(operands[0])
        # Register names cannot denote an indirect target in this subset.
        if label.lower() in REGISTERS:
            raise AssemblyError("branch requires a label, not a register")
        fixups.append(Fixup(line, label, jump_placeholder(code, BRANCH_OPS[op])))
    elif op == "int":
        require_operands(op, operands, 1)
        operand = operands[0]
        vector = raw_value(operand, constants) if raw else operand_value(operand, 8, constants)
        if vector != 0x80:
            raise AssemblyError("only the IVX1 system call vector 0x80 is supported")
        code.extend(b"\xcd\x80")
    else:
        raise AssemblyError(f"unknown instruction {op!r}")


WIDE_REGISTER_ENCODINGS = frozenset(REGISTER_OPS.values())
BYTE_REGISTER_ENCODINGS = frozenset(code - 1 for code in WIDE_REGISTER_ENCODINGS)
REGISTER_ENCODINGS = WIDE_REGISTER_ENCODINGS | BYTE_REGISTER_ENCODINGS
WORD_MEMORY_ENCODINGS = frozenset((*MEMORY_OPS["mov"], *MEMORY_OPS["cmp"]))
BYTE_MEMORY_ENCODINGS = frozenset(code - 1 for code in WORD_MEMORY_ENCODINGS)
MEMORY_ENCODINGS = WORD_MEMORY_ENCODINGS | BYTE_MEMORY_ENCODINGS | {0x8d}
MEMORY_OPERAND_ENCODINGS = MEMORY_ENCODINGS | RM_GROUP_SUFFIX_BYTES.keys()
BYTE_ENCODINGS = BYTE_REGISTER_ENCODINGS | BYTE_MEMORY_ENCODINGS | BYTE_GROUPS | set(range(0xb0, 0xb8))
WORD_ENCODINGS = WIDE_REGISTER_ENCODINGS | WORD_MEMORY_ENCODINGS | WORD_GROUPS | set(range(0xb8, 0xc0))
BYTE_EXTEND_ENCODINGS = frozenset((b"\x0f\xb6", b"\x0f\xbe"))
EXTEND_ENCODINGS = BYTE_EXTEND_ENCODINGS | {b"\x0f\xb7", b"\x0f\xbf"}
BRANCH_ENCODINGS = frozenset(BRANCH_OPS.values())
FIXED_ENCODINGS = frozenset(FIXED_OPS.values()) | {b"\xcd\x80"}


def memory_instruction_end(code, opcode, start, prefix):
    modrm = code[opcode + 1]
    mode, rm = modrm >> 6, modrm & 7
    if mode == 3:
        raise AssemblyError(f"unsupported memory addressing at code offset {start}")
    offset = opcode + 2
    if mode == 0 and rm == 5:
        if prefix & 3:
            raise AssemblyError(f"invalid prefix on RIP-relative memory at code offset {start}")
        return offset + 4, offset
    base = rm
    if rm == 4:
        if offset == len(code):
            raise AssemblyError(f"truncated SIB at code offset {start}")
        sib = code[offset]
        base = sib & 7
        index = ((sib >> 3) & 7) | ((prefix & 2) << 2)
        if index == 4 and sib != 0x24:
            raise AssemblyError(f"noncanonical SIB without an index at code offset {start}")
        offset += 1
    elif prefix & 2:
        raise AssemblyError(f"index extension without a SIB at code offset {start}")
    if mode == 0 and base == 5:
        raise AssemblyError(f"unsupported memory addressing at code offset {start}")
    size = (0, 1, 4)[mode]
    end = offset + size
    if end > len(code):
        raise AssemblyError(f"truncated instruction at code offset {start}")
    if mode == 1 and code[offset] == 0 and base != 5:
        raise AssemblyError(f"noncanonical zero displacement at code offset {start}")
    if mode == 2 and -128 <= int.from_bytes(code[offset:end], "little", signed=True) <= 127:
        raise AssemblyError(f"noncanonical displacement at code offset {start}")
    return end, None


def rm_group_end(code, opcode, start, prefix, word):
    first = code[opcode]
    immediate_start = opcode + 2
    if immediate_start > len(code):
        raise AssemblyError(f"truncated instruction at code offset {start}")
    modrm = code[opcode + 1]
    extension = (modrm >> 3) & 7
    register_operand = modrm >= 0xc0
    if first in (0xfe, 0xff):
        allowed = {0, 1}
    elif first in SHIFT_GROUPS:
        allowed = SHIFT_EXTENSIONS
    elif first in (0xc6, 0xc7, 0xf6, 0xf7):
        allowed = {0}
    else:
        allowed = ALU_IMMEDIATE_EXTENSIONS
    if prefix & 4 or extension not in allowed or (register_operand and first in (0xc6, 0xc7)):
        raise AssemblyError(f"invalid immediate encoding at code offset {start}")
    relocation = None
    if not register_operand:
        immediate_start, relocation = memory_instruction_end(code, opcode, start, prefix)
    size = min(RM_GROUP_SUFFIX_BYTES[first], 2) if word else RM_GROUP_SUFFIX_BYTES[first]
    end = immediate_start + size
    if end > len(code):
        raise AssemblyError(f"truncated instruction at code offset {start}")
    if first == 0x81 and -128 <= int.from_bytes(code[immediate_start:end], "little", signed=True) <= 127:
        raise AssemblyError(f"noncanonical immediate at code offset {start}")
    if first in (0xc0, 0xc1) and code[immediate_start] == 1:
        raise AssemblyError(f"noncanonical shift count at code offset {start}")
    return end, relocation


def bare_rex_has_byte_register(opcode, instruction):
    if 0xb0 <= opcode <= 0xb7:
        return (opcode & 7) >= 4
    if len(instruction) < 2:
        return False
    if instruction[:2] in BYTE_EXTEND_ENCODINGS:
        return len(instruction) == 3 and instruction[2] >= 0xc0 and (instruction[2] & 7) >= 4
    modrm = instruction[1]
    if opcode in BYTE_GROUPS:
        return modrm >= 0xc0 and (modrm & 7) >= 4
    if opcode in BYTE_REGISTER_ENCODINGS or opcode in BYTE_MEMORY_ENCODINGS:
        return (modrm & 0x20) != 0 or (modrm >= 0xc0 and (modrm & 7) >= 4)
    return False


def instruction_layout(code):
    """Return instruction starts and rel32 offsets for this assembler's encodings."""
    starts, relative_ends = instruction_boundaries(code)
    return starts, set(relative_ends)


def instruction_boundaries(code):
    """Return instruction starts and map each rel32 field to its instruction end."""
    starts = set()
    relative_ends = {}
    start = 0
    while start < len(code):
        starts.add(start)
        opcode = start
        prefix = 0
        word = code[opcode] == 0x66
        if word:
            opcode += 1
            if opcode == len(code):
                raise AssemblyError(f"truncated instruction at code offset {start}")
        if 0x40 <= code[opcode] <= 0x4f:
            prefix = code[opcode]
            opcode += 1
            if opcode == len(code):
                raise AssemblyError(f"invalid register prefix at code offset {start}")
        first = code[opcode]
        displacement = None
        one = code[opcode:opcode + 1]
        two = code[opcode:opcode + 2]
        two_byte_extend = two in EXTEND_ENCODINGS
        extending = two_byte_extend or first == 0x63
        modrm_start = opcode + (2 if two_byte_extend else 1)
        if word and first not in WORD_ENCODINGS and two not in BYTE_EXTEND_ENCODINGS:
            raise AssemblyError(f"invalid word prefix at code offset {start}")
        if prefix & 8 and (word or first in BYTE_ENCODINGS):
            raise AssemblyError(f"invalid REX.W on narrow operand at code offset {start}")
        if prefix == 0x40 and not bare_rex_has_byte_register(first, code[opcode:opcode + 3]):
            raise AssemblyError(f"redundant REX prefix at code offset {start}")
        if prefix & 2 and (not (extending or first in MEMORY_OPERAND_ENCODINGS)
                           or modrm_start >= len(code) or code[modrm_start] >= 0xc0):
            raise AssemblyError(f"invalid index extension at code offset {start}")
        if extending:
            if first == 0x63 and not (prefix & 8):
                raise AssemblyError(f"movsxd requires a 64-bit destination at code offset {start}")
            if modrm_start >= len(code):
                raise AssemblyError(f"truncated instruction at code offset {start}")
            if code[modrm_start] >= 0xc0:
                end = modrm_start + 1
            else:
                end, displacement = memory_instruction_end(code, modrm_start - 1, start, prefix)
        elif first in REGISTER_ENCODINGS and len(two) == 2 and two[1] >= 0xc0:
            end = opcode + 2
        elif first in MEMORY_ENCODINGS and len(two) == 2:
            end, displacement = memory_instruction_end(code, opcode, start, prefix)
        elif first in RM_GROUP_SUFFIX_BYTES:
            end, displacement = rm_group_end(code, opcode, start, prefix, word)
        elif 0xb0 <= first <= 0xbf and not (prefix & 4):
            width = 1 if first < 0xb8 else 2 if word else 8 if prefix & 8 else 4
            end = opcode + 1 + width
        elif 0x50 <= first <= 0x5f and prefix in (0, 0x41):
            end = opcode + 1
        elif not prefix and (one in BRANCH_ENCODINGS or two in BRANCH_ENCODINGS):
            displacement = opcode + (1 if one in BRANCH_ENCODINGS else 2)
            end = displacement + 4
        elif not prefix and (one in FIXED_ENCODINGS or two in FIXED_ENCODINGS):
            end = opcode + (1 if one in FIXED_ENCODINGS else 2)
        else:
            raise AssemblyError(f"unsupported instruction at code offset {start}")
        if end > len(code):
            raise AssemblyError(f"truncated instruction at code offset {start}")
        if displacement is not None:
            relative_ends[displacement] = end
        start = end
    return starts, relative_ends


def _assemble(source, relocatable, include_file, include_pack, raw=False):
    if len(source) > SOURCE_LIMIT:
        raise AssemblyError(f"source exceeds {SOURCE_LIMIT} characters")
    if include_pack is not None and include_file is not None:
        raise AssemblyError("supply a direct include or an include pack")
    members = None

    def packed_member(path):
        nonlocal members
        if members is None:
            try:
                members = decode_include_pack(include_pack)
            except ValueError as error:
                raise AssemblyError(str(error)) from error
        return members.get(path)

    code = bytearray()
    labels = {}
    constants = {}
    conditions = AssemblyConditions(constants, raw)
    globals_declared = {}
    externs_declared = {}
    fixups = []
    deltas = []
    entry = None
    data_pages = None
    header_size = 0 if raw else HEADER.size
    image_limit = IVX2_IMAGE_LIMIT if raw else IMAGE_LIMIT
    first_line = True
    lookup = packed_member if include_pack is not None else None
    for line, text in assembly_lines(source, conditions, include_file, lookup):
        if raw and first_line:
            if text is None or text.lower() != ".raw":
                raise AssemblyError(f"{line}: raw output requires a leading .raw directive")
            first_line = False
            continue
        if text is None:
            first_line = False
            continue
        try:
            words = WORD_BREAK.split(text, maxsplit=1)
            op = words[0].lower()
            arguments = words[1] if len(words) == 2 else ""
            if conditions.consume(line, op, arguments) or not conditions.active:
                first_line = False
                continue
            if op == ".error":
                message = STRING_LITERAL.fullmatch(arguments)
                if message is None:
                    raise AssemblyError(".error expects one quoted ASCII string")
                detail = STRING_ESCAPE.sub(lambda escape: STRING_ESCAPES[escape[1]], message[1])
                raise AssemblyError(f".error {detail}")
            if op == ".ivx2":
                directive = WORD_BREAK.split(text)
                if not first_line or relocatable:
                    raise AssemblyError(".ivx2 must be the first directive in a standalone executable")
                if (len(directive) != 2 or len(directive[1]) != 1
                        or not "1" <= directive[1] <= str(IVX2_DATA_PAGES)):
                    raise AssemblyError(f".ivx2 requires a data page count from 1 to {IVX2_DATA_PAGES}")
                data_pages = int(directive[1])
                header_size = IVX2_HEADER.size
                image_limit = IVX2_IMAGE_LIMIT
                first_line = False
                continue
            first_line = False
            prefix = LABEL_PREFIX.match(text)
            if prefix:
                name = label_name(prefix[1])
                if name.lower() in REGISTERS:
                    raise AssemblyError(f"label {name!r} is a register name")
                if name in labels:
                    raise AssemblyError(f"duplicate label {name!r}")
                labels[name] = len(code), line
                text = text[prefix.end():].strip(" \t")
                if not text:
                    continue
                words = WORD_BREAK.split(text, maxsplit=1)
                op = words[0].lower()
                arguments = words[1] if len(words) == 2 else ""
            if raw and op == ".intel_syntax":
                if words[0] != op or arguments != "noprefix":
                    raise AssemblyError("unsupported raw .intel_syntax directive")
                continue
            if raw and op == ".text":
                if arguments:
                    raise AssemblyError("unsupported raw .text directive")
                continue
            if op == ".incbin":
                if not raw:
                    raise AssemblyError(".incbin requires raw output")
                directive = VOLUME_PATH_LITERAL.fullmatch(arguments)
                if directive is None:
                    raise AssemblyError(".incbin expects one quoted typed volume path")
                path = include_path(directive[1])
                if include_pack is None:
                    raise AssemblyError(".incbin requires an explicitly granted include pack")
                member = packed_member(path)
                if member is None:
                    raise AssemblyError(f"no binary pack member granted for {path!r}")
                if len(member) > image_limit - len(code):
                    raise AssemblyError(f".incbin exceeds the {image_limit}-byte raw text limit")
                code.extend(member)
                continue
            if op in (".ascii", ".asciz"):
                if relocatable:
                    raise AssemblyError(f"{op} requires a standalone executable")
                code.extend(string_data(op, arguments, image_limit - header_size - len(code), image_limit))
                continue
            operands = raw_operands(arguments) if raw else (
                [part.strip() for part in arguments.split(",")] if arguments else []
            )
            if op == ".equ":
                define_constant(operands, constants, raw)
            elif op in ALIGNMENT_DIRECTIVES:
                if relocatable:
                    raise AssemblyError(f"{op} requires a standalone executable")
                fields = operands
                if not raw and arguments:
                    fields = [part.strip(" \t") for part in arguments.split(",")]
                code.extend(alignment_padding(op, fields, constants, header_size + len(code), image_limit, raw=raw))
            elif op == ".zero":
                if relocatable:
                    raise AssemblyError(".zero requires a standalone executable")
                require_operands(op, operands, 1)
                count, cursor = constant_expression(operands[0], constants, raw=raw)
                if cursor != len(operands[0]):
                    raise AssemblyError("invalid constant expression")
                if count < 0:
                    raise AssemblyError(".zero count must be nonnegative")
                if count > image_limit - header_size - len(code):
                    raise AssemblyError(f".zero exceeds the {image_limit}-byte image limit")
                code.extend(bytes(count))
            elif op in DATA_WIDTHS:
                if relocatable:
                    raise AssemblyError(f"{op} requires a standalone executable")
                if not operands or any(not operand for operand in operands):
                    raise AssemblyError(f"{op} requires a comma-separated list of expressions")
                if len(operands) * DATA_WIDTHS[op] > image_limit - header_size - len(code):
                    raise AssemblyError(f"{op} exceeds the {image_limit}-byte image limit")
                emit_data(op, operands, code, constants, deltas, line, raw)
            elif op == ".entry":
                require_operands(op, operands, 1)
                if entry is not None:
                    raise AssemblyError("duplicate .entry directive")
                entry = label_name(operands[0]), line
            elif relocatable and op in (".global", ".extern"):
                require_operands(op, operands, 1)
                name = operands[0]
                if not SYMBOL.fullmatch(name) or name.lower() in REGISTERS:
                    raise AssemblyError(f"invalid object symbol {name!r}")
                if name in globals_declared or name in externs_declared:
                    raise AssemblyError(f"duplicate symbol declaration {name!r}")
                declarations = globals_declared if op == ".global" else externs_declared
                if len(declarations) >= SYMBOL_LIMIT:
                    raise AssemblyError(f"{op} exceeds {SYMBOL_LIMIT} declarations")
                declarations[name] = line
            else:
                if op == "call" and any("[" in operand for operand in operands):
                    if relocatable:
                        raise AssemblyError("indirect call requires a standalone executable")
                    require_operands(op, operands, 1)
                    code.extend(indirect_call(operands[0], constants))
                else:
                    if raw and op in REGISTER_OPS and len(operands) == 2:
                        operand = operands[1]
                        if "[" not in operand and operand.lower() not in REGISTERS:
                            operands[1] = str(raw_value(operand, constants))
                    if not raw or not emit_raw(op, operands, code, fixups, line, constants):
                        emit(op, operands, code, fixups, line, constants, raw=raw)
                if header_size + len(code) > image_limit:
                    if raw:
                        raise AssemblyError(f"raw text exceeds {image_limit} bytes")
                    if data_pages is None:
                        raise AssemblyError(f"executable exceeds one {IMAGE_LIMIT}-byte page")
                    raise AssemblyError(f"IVX2 executable exceeds {image_limit} bytes")
        except AssemblyError as error:
            raise AssemblyError(f"{line}: {error}") from error

    conditions.finish()
    entry_offset = None
    if entry is None:
        if not relocatable:
            raise AssemblyError("missing .entry directive")
    else:
        entry_name, entry_line = entry
        if entry_name not in labels:
            raise AssemblyError(f"{entry_line}: undefined entry label {entry_name!r}")
        entry_offset, _ = labels[entry_name]
        if raw and (entry_name != "uefi_entry" or entry_offset != 0 or not code):
            raise AssemblyError(f"{entry_line}: raw UEFI text requires uefi_entry at byte zero")
    if not raw:
        for name, (offset, line) in labels.items():
            if offset == len(code):
                raise AssemblyError(f"{line}: label {name!r} lies at the end of the image")
    for name, line in globals_declared.items():
        if name not in labels:
            raise AssemblyError(f"{line}: undefined global label {name!r}")
    for name, line in externs_declared.items():
        if name in labels:
            raise AssemblyError(f"{line}: external symbol {name!r} is locally defined")

    for offset, target, base, line in deltas:
        for name in (target, base):
            if name not in labels:
                raise AssemblyError(f"{line}: undefined .long label {name!r}")
        value = labels[target][0] - labels[base][0]
        code[offset:offset + 4] = value.to_bytes(4, "little", signed=True)

    relocations = []
    for fixup in fixups:
        if fixup.label in labels:
            target, _ = labels[fixup.label]
            if target == len(code):
                raise AssemblyError(f"{fixup.line}: {fixup.kind} target lies at the end of the image")
            if fixup.kind == "rel8 loop":
                displacement = target - fixup.displacement - 1
                if not -128 <= displacement <= 127:
                    raise AssemblyError(f"{fixup.line}: loop target does not fit a signed byte")
                code[fixup.displacement] = displacement & 0xff
            else:
                patch_jump(code, fixup.displacement, target, suffix_bytes=fixup.suffix_bytes)
        elif fixup.label in externs_declared:
            if len(relocations) >= RELOCATION_LIMIT:
                raise AssemblyError(f"{fixup.line}: too many external branches")
            relocations.append((fixup.displacement, fixup.label))
        else:
            raise AssemblyError(f"{fixup.line}: undefined {fixup.kind} label {fixup.label!r}")
    if raw:
        return bytes(code)
    if relocatable:
        if not code:
            raise AssemblyError("object has no instructions")
        exports = tuple((name, labels[name][0]) for name in globals_declared)
        module = ObjectModule(bytes(code), entry_offset, exports,
                              tuple(externs_declared), tuple(relocations))
        return encode_object(module)
    if data_pages is not None:
        return IVX2_HEADER.pack(
            b"IVX2", 2, header_size + len(code), header_size + entry_offset, data_pages,
        ) + code
    return HEADER.pack(b"IVX1", 1, header_size + len(code), header_size + entry_offset) + code


def assemble_source(
    source: str, *, include_file: tuple[str, str] | None = None, include_pack: bytes | None = None,
) -> bytes:
    """Assemble a standalone IVX1 or explicitly requested IVX2 executable."""
    return _assemble(source, relocatable=False, include_file=include_file, include_pack=include_pack)


def assemble_object(
    source: str, *, include_file: tuple[str, str] | None = None, include_pack: bytes | None = None,
) -> bytes:
    """Assemble a module with explicit symbol declarations."""
    return _assemble(source, relocatable=True, include_file=include_file, include_pack=include_pack)


def assemble_raw(
    source: str, *, include_file: tuple[str, str] | None = None, include_pack: bytes | None = None,
) -> bytes:
    """Assemble headerless UEFI text with uefi_entry at byte zero."""
    return _assemble(source, relocatable=False, include_file=include_file, include_pack=include_pack, raw=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--object", action="store_true", help="emit a relocatable IVXO module")
    mode.add_argument("--raw", action="store_true", help="emit headerless UEFI text")
    dependencies = parser.add_mutually_exclusive_group()
    dependencies.add_argument("--include", nargs=2, metavar=("VOLUME_PATH", "FILE"),
                              help="supply one explicitly named include from a local file")
    dependencies.add_argument("--include-pack", type=Path, help="supply a native include pack")
    args = parser.parse_args()
    try:
        if args.source.resolve() == args.output.resolve():
            raise AssemblyError("source and output must be different files")
        with args.source.open("rb") as stream:
            source = stream.read(SOURCE_LIMIT * 4 + 1).decode("utf-8")
        include_file = None
        include_pack = None
        if args.include:
            name, path = args.include
            dependency = Path(path)
            if dependency.resolve() == args.output.resolve():
                raise AssemblyError("included source and output must be different files")
            with dependency.open("rb") as stream:
                include_file = (name, stream.read(SOURCE_LIMIT * 4 + 1).decode("utf-8"))
        if args.include_pack is not None:
            if args.include_pack.resolve() == args.output.resolve():
                raise AssemblyError("include pack and output must be different files")
            with args.include_pack.open("rb") as stream:
                include_pack = stream.read(PACK_LIMIT + 1)
        assemble = assemble_raw if args.raw else assemble_object if args.object else assemble_source
        write_image(args.output, assemble(source, include_file=include_file, include_pack=include_pack))
    except (AssemblyError, OSError, UnicodeError) as error:
        parser.exit(1, f"{args.source}: {error}\n")


if __name__ == "__main__":
    main()
