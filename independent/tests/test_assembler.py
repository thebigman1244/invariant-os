from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from language.assembler import (
    AssemblyError, IVX2_HEADER, IVX2_IMAGE_LIMIT, assemble_object, assemble_source, instruction_boundaries,
    instruction_layout,
)
from language.compiler import HEADER, IMAGE_LIMIT, SOURCE_LIMIT


def task(body):
    return ".entry start\nstart:\n" + body


class AssemblerTests(unittest.TestCase):
    def test_explicit_entry_and_relative_targets_in_both_directions(self):
        source = """.entry start
early: ret
start: call worker
       jmp finish
worker: jne early
        ret
finish: ud2
"""
        image = assemble_source(source)
        self.assertEqual(HEADER.unpack_from(image), (b"IVX1", 1, len(image), HEADER.size + 1))
        code = image[HEADER.size:]
        self.assertEqual(code[0], 0xc3)
        self.assertEqual(code[1], 0xe8)
        self.assertEqual(6 + struct.unpack_from("<i", code, 2)[0], 11)
        self.assertEqual(code[6], 0xe9)
        self.assertEqual(11 + struct.unpack_from("<i", code, 7)[0], 18)
        self.assertEqual(code[11:13], b"\x0f\x85")
        self.assertEqual(17 + struct.unpack_from("<i", code, 13)[0], 0)
        self.assertEqual(code[18:], b"\x0f\x0b")

    def test_register_and_literal_encodings(self):
        cases = {
            "mov edi, 73": "bf 49 00 00 00",
            "mov r15d, 0xffffffff": "41 bf ff ff ff ff",
            "mov r8, -9223372036854775808": "49 b8 00 00 00 00 00 00 00 80",
            "mov r15, 0xffffffffffffffff": "49 bf ff ff ff ff ff ff ff ff",
            "mov r10d, -0X80": "41 ba 80 ff ff ff",
            "mov eax, +00009": "b8 09 00 00 00",
            "mov r9, r12": "4d 89 e1",
            "mov eax, r9d": "44 89 c8",
            "add r12, rdx": "49 01 d4",
            "sub r9d, r12d": "45 29 e1",
            "xor rax, rax": "48 31 c0",
            "cmp r15, r14": "4d 39 f7",
            "test edi, edi": "85 ff",
            "push rax": "50",
            "push r15": "41 57",
            "pop r12": "41 5c",
            "int 128": "cd 80",
            "nop": "90",
            "ret": "c3",
            "ud2": "0f 0b",
        }
        for statement, encoded in cases.items():
            with self.subTest(statement=statement):
                self.assertEqual(assemble_source(task(statement))[HEADER.size:], bytes.fromhex(encoded))

    def test_named_constants_encode_like_literals(self):
        definition = (
            ".EQU PAGE, +0x40004000\n"
            ".equ slot, 0x100 - 0x80\n"
            ".equ delta, -0x80 - 1\n"
            ".equ vector_0, slot + delta + 129\n"
            ".equ SLOT, 8\n"
            ".equ min64, -9223372036854775808\n"
            ".equ max64, 9223372036854775807\n"
            ".equ smallest, min64 + max64 + 1\n"
        )
        named = """mov r12, PAGE
mov eax, [r12 + slot]
cmp [r12 + r9 * 4 + SLOT], r8d
lea r10, [r12 + delta]
lea r11, [r12 - delta]
mov rax, min64
mov rdx, smallest
int vector_0
"""
        literal = """mov r12, 0x40004000
mov eax, [r12 + 128]
cmp [r12 + r9 * 4 + 8], r8d
lea r10, [r12 - 129]
lea r11, [r12 + 129]
mov rax, -9223372036854775808
mov rdx, 0
int 128
"""
        self.assertEqual(assemble_source(definition + task(named)), assemble_source(task(literal)))
        self.assertEqual(assemble_object(definition + task(named)), assemble_object(task(literal)))

    def test_constants_reject_invalid_expressions_and_operands(self):
        cases = (
            ".equ A, 1\n.equ A, 2\n" + task("ret"),
            ".equ RaX, 1\n" + task("ret"),
            ".equ RIP, 1\n" + task("ret"),
            ".equ " + "A" * 64 + ", 1\n" + task("ret"),
            ".equ A, B + 1\n.equ B, 2\n" + task("ret"),
            task("mov rax, A\n.equ A, 1"),
            ".equ A, 1 + -2\n" + task("ret"),
            ".equ A, 1 % 2\n" + task("ret"),
            ".equ A, 1 +\n" + task("ret"),
            ".equ A, 1\n.equ B, -A\n" + task("ret"),
            ".equ A, 9223372036854775808\n" + task("ret"),
            ".equ A, 9223372036854775807 + 1 - 1\n" + task("ret"),
            ".equ A, -9223372036854775808 - 1 + 1\n" + task("ret"),
            ".equ A, 0 - 9223372036854775808\n" + task("ret"),
            ".equ A, 4294967296\n" + task("mov eax, A"),
            ".equ A, 2147483648\n" + task("mov rax, [rax + A]"),
            ".equ A, -9223372036854775808\n" + task("mov rax, [rax - A]"),
            ".equ A, 128\n" + task("lea rax, [rip + A]"),
            ".equ A, 1\n.ivx2 1\n" + task("ret"),
        )
        for source in cases:
            with self.subTest(source=source), self.assertRaises(AssemblyError):
                assemble_source(source)

    def test_constant_expression_precedence_and_signed_boundaries(self):
        cases = {
            "12 + 2 * 3 << 1 & 0x1f | 1": 5,
            "(12 + 2) * 3": 42,
            "0x10 | 7 & 0x9": 17,
            "24 / 3 / 2 * 5": 20,
            "32 >> 1 >> 2": 4,
            "7 / (-3)": -2,
            "-7 / 3": -2,
            "-7 >> 1": -4,
            "-1 << 63": -(1 << 63),
            "(-1 << 63) / 1": -(1 << 63),
            "-1 & (1 << 62)": 1 << 62,
            "0 << 63": 0,
            "(" * 8 + "73" + ")" * 8: 73,
        }
        for expression, value in cases.items():
            with self.subTest(expression=expression):
                named = ".equ Value, " + expression + "\n" + task("mov rax, Value")
                self.assertEqual(assemble_source(named), assemble_source(task(f"mov rax, {value}")))

    def test_constant_expressions_reject_invalid_groups_and_operations(self):
        cases = (
            "1 / (2 - 2)", "(-1 << 63) / (-1)", "(1 << 63) >> 1",
            "(0x7fffffffffffffff * 2) / 2", "(-1 << 63) * (-1)",
            "1 >> 64", "1 << (-1)", "0 << 64", "1 < 2",
            "1 << -1", "1 / +2", "1 * -2", "-(1)", "1 * ()",
            "(1 + 2", "1 + 2)", "((1) (2))", "1 & & 2",
            "(" * 9 + "1" + ")" * 9,
        )
        for expression in cases:
            with self.subTest(expression=expression), self.assertRaises(AssemblyError):
                assemble_source(".equ Value, " + expression + "\n" + task("mov rax, Value"))

    def test_constant_definition_limit(self):
        definitions = "".join(f".equ C_{index}, {index}\n" for index in range(56))
        self.assertEqual(
            assemble_source(definitions + task("mov eax, C_55")),
            assemble_source(task("mov eax, 55")),
        )
        with self.assertRaisesRegex(AssemblyError, "exceeds 56 definitions"):
            assemble_source(definitions + ".equ LAST, 56\n" + task("ret"))

    def test_conditional_opcodes(self):
        for direction, opcode in (("jo", 0x80), ("jno", 0x81), ("jb", 0x82), ("jae", 0x83),
                                  ("je", 0x84), ("jne", 0x85), ("jbe", 0x86), ("ja", 0x87),
                                  ("js", 0x88), ("jns", 0x89), ("jp", 0x8a), ("jnp", 0x8b),
                                  ("jl", 0x8c), ("jge", 0x8d), ("jle", 0x8e), ("jg", 0x8f)):
            with self.subTest(direction=direction):
                self.assertEqual(assemble_source(task(f"{direction} start"))[HEADER.size:],
                                 bytes((0x0f, opcode, 0xfa, 0xff, 0xff, 0xff)))

    def test_dot_local_labels_work_for_entries_calls_and_rip_operands(self):
        source = """.entry .Lstart
.Lworker: inc eax
ret
.Lstart: call .Lworker
js .Lfinish
jpe .Lfinish
inc word ptr [rip + .Lfinish]
cmp byte ptr [rip + .Lfinish], 0xc3
.Lfinish: ret
"""
        equivalent = source.replace(".L", "local_")
        self.assertEqual(assemble_source(source), assemble_source(equivalent))
        self.assertEqual(assemble_object(source), assemble_object(equivalent))
        for invalid in (
            source.replace("call .Lworker", "call .lworker"),
            ".entry .L\n.L: ret",
            ".entry .Xstart\n.Xstart: ret",
            ".equ .Lvalue, 1\n" + task("ret"),
            task("call .Lmissing"),
            task("mov eax, [rip + .lmissing]"),
        ):
            with self.subTest(source=invalid), self.assertRaises(AssemblyError):
                assemble_source(invalid)
        for directive in (".global", ".extern"):
            with self.subTest(directive=directive), self.assertRaises(AssemblyError):
                assemble_object(directive + " .Lsymbol\n" + task("ret"))

    def test_inc_and_dec_register_and_memory_encodings(self):
        cases = {
            "inc ah": "fe c4",
            "dec spl": "40 fe cc",
            "dec r11w": "66 41 ff cb",
            "inc r13d": "41 ff c5",
            "inc r13": "49 ff c5",
            "inc qword ptr [r13]": "49 ff 45 00",
            "dec byte ptr [r12 + r9 * 8 - 128]": "43 fe 4c cc 80",
            "inc word ptr [rsp + r12 * 2 + 128]": "66 42 ff 84 64 80 00 00 00",
            "dec dword ptr [rax]": "ff 08",
        }
        for statement, expected in cases.items():
            with self.subTest(statement=statement):
                code = assemble_source(task(statement))[HEADER.size:]
                self.assertEqual(code, bytes.fromhex(expected))
                self.assertEqual(instruction_layout(code), ({0}, set()))
        code = assemble_source(task("inc word ptr [rip + .Lstep]\n.Lstep: ret"))[HEADER.size:]
        self.assertEqual(code, bytes.fromhex("66 ff 05 00 00 00 00 c3"))
        self.assertEqual(instruction_boundaries(code), ({0, 7}, {3: 7}))

    def test_unary_group_rejects_unqualified_and_unsupported_forms(self):
        for statement in ("inc [rax]", "inc 0", "dec eax, 1", "inc qword ptr [rip + .Lend + 1]\n.Lend: ret"):
            with self.subTest(statement=statement), self.assertRaises(AssemblyError):
                assemble_source(task(statement))
        for encoded in (
            "ff d0", "ff e0", "fe d0", "66 fe c0", "48 fe c0", "44 ff c0",
            "42 ff c0", "40 fe c0", "40 fe 04 24", "ff 05 00 00 00",
        ):
            with self.subTest(encoded=encoded), self.assertRaises(AssemblyError):
                instruction_layout(bytes.fromhex(encoded))

    def test_shifts_and_extending_moves_have_canonical_encodings(self):
        cases = {
            "shl al, 1": "d0 e0",
            "sal ah, CL": "d2 e4",
            "sar r13w, cl": "66 41 d3 fd",
            "shr rax, 64": "48 c1 e8 40",
            "shl byte ptr [rsp + r12 * 2 + 128], 255": "42 c0 a4 64 80 00 00 00 ff",
            "sar word ptr [r13], 0": "66 41 c1 7d 00 00",
            "movzx ax, ah": "66 0f b6 c4",
            "movsx eax, dil": "40 0f be c7",
            "movzx r14d, word ptr [r12 + r9 * 2 - 128]": "47 0f b7 74 4c 80",
            "movsx r11, word ptr [r9]": "4d 0f bf 19",
            "movsxd rsi, [rdx + r12 * 4]": "4a 63 34 a2",
            "movsxd r8, ecx": "4c 63 c1",
        }
        for statement, expected in cases.items():
            with self.subTest(statement=statement):
                code = assemble_source(task(statement))[HEADER.size:]
                self.assertEqual(code, bytes.fromhex(expected))
                self.assertEqual(instruction_layout(code), ({0}, set()))
        code = assemble_source(task("""shr word ptr [rip + .Lend], 9
movzx ax, byte ptr [rip + .Lend]
.Lend: ret
"""))[HEADER.size:]
        self.assertEqual(code, bytes.fromhex("66 c1 2d 08 00 00 00 09 66 0f b6 05 00 00 00 00 c3"))
        self.assertEqual(instruction_boundaries(code), ({0, 8, 16}, {3: 8, 12: 16}))

    def test_shift_and_extending_move_rejections(self):
        for statement in (
            "shr eax, -1", "shr eax, 256", "sar eax, al", "shl [rax], cl",
            "movzx al, bl", "movzx ax, bx", "movsx rax, eax",
            "movsx rax, ah", "movzx r8d, ch", "movzx eax, [rax]",
            "movsxd eax, ecx", "movsxd rax, word ptr [rax]", "movsxd rax, rcx",
        ):
            with self.subTest(statement=statement), self.assertRaises(AssemblyError):
                assemble_source(task(statement))
        for encoded in (
            "c1 e0 01", "48 d0 e0", "66 c0 e0 02", "d1 c0", "d3 f0", "c1 e0",
            "0f b6", "66 0f b7 c0", "63 c0", "40 0f b6 c0", "42 0f b6 c4",
        ):
            with self.subTest(encoded=encoded), self.assertRaises(AssemblyError):
                instruction_layout(bytes.fromhex(encoded))

    def test_register_immediate_alu_encodings(self):
        cases = {
            "add eax, 127": "83 c0 7f",
            "add eax, 128": "81 c0 80 00 00 00",
            "or r9, -128": "49 83 c9 80",
            "and r9, -129": "49 81 e1 7f ff ff ff",
            "sub r12d, 0xffffffff": "41 83 ec ff",
            "xor r15d, 0xffffff80": "41 83 f7 80",
            "cmp r13, -2147483648": "49 81 fd 00 00 00 80",
            "cmp rsp, 2147483647": "48 81 fc ff ff ff 7f",
            "test eax, 0xffffffff": "f7 c0 ff ff ff ff",
            "test r8, 1": "49 f7 c0 01 00 00 00",
            "or r13, r10": "4d 09 d5",
            "and r8d, r15d": "45 21 f8",
        }
        for instruction, expected in cases.items():
            with self.subTest(instruction=instruction):
                code = assemble_source(task(instruction))[HEADER.size:]
                self.assertEqual(code, bytes.fromhex(expected))
                self.assertEqual(instruction_layout(code), ({0}, set()))
        definition = ".equ Mask, (1 << 31) | 0xff\n"
        source = task("and r8d, Mask\ntest r8d, Mask")
        literal = task("and r8d, 0x800000ff\ntest r8d, 0x800000ff")
        self.assertEqual(assemble_object(definition + source), assemble_object(literal))

    def test_register_immediate_rejects_out_of_range_and_bad_encodings(self):
        for statement in ("add rax, 0x80000000", "test r9, 0xffffffff", "cmp rdx, -2147483649",
                          "test eax, 4294967296", "or [rax], 1", "test rax, [rbx]"):
            with self.subTest(statement=statement), self.assertRaises(AssemblyError):
                assemble_source(task(statement))
        for encoded in (
            "83", "83 c0", "81 c0 80 00 00", "f7 c0 01", "83 d0 00", "83 d8 00",
            "f7 c8 01 00 00 00", "44 83 c0 01", "42 f7 c0 01 00 00 00",
            "81 c0 7f 00 00 00", "81 c0 80 ff ff ff", "40 83 c0 00",
        ):
            with self.subTest(encoded=encoded), self.assertRaises(AssemblyError):
                instruction_layout(bytes.fromhex(encoded))

    def test_memory_immediate_encodings_share_base_and_sib_rules(self):
        cases = {
            "mov dword ptr [rax], 0xffffffff": "c7 00 ff ff ff ff",
            "mov qword ptr [r13], -1": "49 c7 45 00 ff ff ff ff",
            "mov qword ptr [rsp], 127": "48 c7 04 24 7f 00 00 00",
            "add dword ptr [rax], 1": "83 00 01",
            "or dword ptr [rsp + r12 * 2 + 128], 128": "42 81 8c 64 80 00 00 00 80 00 00 00",
            "and qword ptr [r12 + r9 * 8 - 128], -128": "4b 83 64 cc 80 80",
            "sub qword ptr [r11 + 127], -129": "49 81 6b 7f 7f ff ff ff",
            "xor dword ptr [rbx], 0xffffff80": "83 33 80",
            "cmp qword ptr [r15 - 0x80000000], -2147483648": "49 81 bf 00 00 00 80 00 00 00 80",
            "test dword ptr [r13 + rcx * 4], 0x80000000": "41 f7 44 8d 00 00 00 00 80",
        }
        definitions = ".equ Slot, 128\n.equ Mask, 0x80000000\n"
        self.assertEqual(
            assemble_object(definitions + task("test dword ptr [r12 + Slot], Mask")),
            assemble_object(task("test dword ptr [r12 + 128], 0x80000000")),
        )
        for instruction, expected in cases.items():
            with self.subTest(instruction=instruction):
                code = assemble_source(task(instruction))[HEADER.size:]
                self.assertEqual(code, bytes.fromhex(expected))
                self.assertEqual(instruction_layout(code), ({0}, set()))

    def test_memory_immediate_rejects_unsupported_addresses_and_payloads(self):
        for statement in (
            "mov [rax], 1", "mov byte ptr [rax], eax", "cmp dword ptr [rip + start + 1], 1",
            "mov qword ptr [rax], 0x80000000", "or dword ptr [rax], 0x100000000",
            "test qword ptr [rax + rsp * 2], 1", "and dword ptr [rax + 1], [rbx]",
        ):
            with self.subTest(statement=statement), self.assertRaises(AssemblyError):
                assemble_source(task(statement))
        for encoded in (
            "c7 c0 01 00 00 00", "c7 08 01 00 00 00", "f7 08 01 00 00 00",
            "44 83 00 01", "42 83 00 01", "41 83 05 00 00 00 00 01",
            "c7 04 05 00 00 00 00 01 00 00 00", "c7 00 01 00 00",
            "83 44 24 08", "81 00 7f 00 00 00", "81 40 00 80 00 00 00",
        ):
            with self.subTest(encoded=encoded), self.assertRaises(AssemblyError):
                instruction_layout(bytes.fromhex(encoded))

    def test_memory_encodings_cover_base_and_displacement_boundaries(self):
        cases = {
            "mov eax, [rax]": "8b 00",
            "mov qword ptr [rsp], r8": "4c 89 04 24",
            "mov r9d, DWORD PTR[R12 - 128]": "45 8b 4c 24 80",
            "mov r10, [r13]": "4d 8b 55 00",
            "mov [rbp], ecx": "89 4d 00",
            "mov rax, [rdi + 127]": "48 8b 47 7f",
            "mov rax, [rdi + 128]": "48 8b 87 80 00 00 00",
            "cmp [r15 - 129], r11": "4d 39 9f 7f ff ff ff",
            "cmp r11, [r15 - 0x80000000]": "4d 3b 9f 00 00 00 80",
            "lea eax, [rbp + 0x7fffffff]": "8d 85 ff ff ff 7f",
            "lea r12, [r13]": "4d 8d 65 00",
            "lea rsi, qword ptr [rsp + 0]": "48 8d 34 24",
            "mov eax, [rbx + rcx * 4]": "8b 04 8b",
            "mov [r13 + r12 * 8], r10": "4f 89 54 e5 00",
            "cmp r9d, [rsp + r12 * 2 + 128]": "46 3b 8c 64 80 00 00 00",
            "cmp [r12 + r9 * 2 - 129], r11": "4f 39 9c 4c 7f ff ff ff",
            "lea r8d, [rbp + rcx]": "44 8d 44 0d 00",
        }
        for statement, expected in cases.items():
            with self.subTest(statement=statement):
                code = assemble_source(task(statement))[HEADER.size:]
                self.assertEqual(code, bytes.fromhex(expected))
                self.assertEqual(instruction_layout(code), ({0}, set()))

    def test_unsupported_memory_forms_are_rejected(self):
        cases = (
            "mov rax, [eax]", "lea [rax], rbx", "lea eax, rbx",
            "mov [rax], [rbx]", "cmp [rax], 1", "mov eax, qword ptr [rax]",
            "cmp rax, [rip + 1]", "mov rbx, [rax + rsp]", "mov rax, [123]",
            "mov rax, [rax + 0x80000000]", "mov rax, [rax - 2147483649]",
            "mov eax, [rax + r10d]", "mov rax, [rcx * 8]", "mov rax, [rax + rbx * 3]",
            "mov rax, [rax - rbx]", "lea rax, [rax + rbx * 8 + rcx]",
        )
        for statement in cases:
            with self.subTest(statement=statement), self.assertRaises(AssemblyError):
                assemble_source(task(statement))

    def test_byte_and_word_memory_immediate_encodings(self):
        cases = {
            "mov byte ptr [rax], 255": "c6 00 ff",
            "cmp byte ptr [r13], -128": "41 80 7d 00 80",
            "test byte ptr [r12 + r9 * 8 - 128], 0x80": "43 f6 44 cc 80 80",
            "and byte ptr [rsp + r12 * 2 + 128], 0x7f": "42 80 a4 64 80 00 00 00 7f",
            "mov word ptr [r13], 0xffff": "66 41 c7 45 00 ff ff",
            "add word ptr [rax], 128": "66 81 00 80 00",
            "sub word ptr [rbp], 0xff80": "66 83 6d 00 80",
            "cmp word ptr [r12 + r9 * 8 - 128], -129": "66 43 81 7c cc 80 7f ff",
            "test word ptr [rsp + r12 * 2 + 128], 0x8000": "66 42 f7 84 64 80 00 00 00 00 80",
        }
        for instruction, expected in cases.items():
            with self.subTest(instruction=instruction):
                code = assemble_source(task(instruction))[HEADER.size:]
                self.assertEqual(code, bytes.fromhex(expected))
                self.assertEqual(instruction_layout(code), ({0}, set()))
        prefix = ".equ Slot, 128\n.equ Flag, 1 << 15\n"
        self.assertEqual(
            assemble_object(prefix + task("test word ptr [r12 + Slot], Flag")),
            assemble_object(task("test word ptr [r12 + 128], 0x8000")),
        )

    def test_narrow_memory_immediate_rejects_malformed_operands(self):
        for statement in (
            "mov byte ptr [rax], 256", "cmp byte ptr [rax], -129",
            "mov word ptr [rax], 65536", "test word ptr [rax], -32769",
            "cmp word ptr [rip - start], 1", "mov eax, word ptr [rax]",
            "mov ax, 65536", "mov al, 256",
        ):
            with self.subTest(statement=statement), self.assertRaises(AssemblyError):
                assemble_source(task(statement))
        for encoded in (
            "66", "66 66 83 00 01", "41 66 83 00 01", "66 48 83 00 01",
            "66 83 c0", "66 81 00 7f 00", "66 81 00 80", "66 90",
            "66 c6 00 01", "66 f6 00 01", "48 80 00 01", "80 c0",
            "c6 08 01", "f6 08 01", "f6 00", "42 80 00 01",
        ):
            with self.subTest(encoded=encoded), self.assertRaises(AssemblyError):
                instruction_layout(bytes.fromhex(encoded))

    def test_byte_and_word_register_encodings(self):
        cases = {
            "mov al, ah": "88 e0",
            "mov bl, 255": "b3 ff",
            "mov spl, 0x88": "40 b4 88",
            "mov r8b, bl": "41 88 d8",
            "mov r13w, 0xffff": "66 41 bd ff ff",
            "mov bp, ax": "66 89 c5",
            "mov dh, [rbp]": "8a 75 00",
            "mov [r13], bpl": "41 88 6d 00",
            "cmp word ptr [r12 + r9 * 8], r13w": "66 47 39 2c cc",
            "cmp bh, byte ptr [rsp]": "3a 3c 24",
            "add r11w, 0xff80": "66 41 83 c3 80",
            "sub ax, -129": "66 81 e8 7f ff",
            "test ah, 0xff": "f6 c4 ff",
            "test dil, 0x80": "40 f6 c7 80",
            "or r9b, 0xff": "41 80 c9 ff",
            "xor sil, al": "40 30 c6",
            "and ch, dh": "20 f5",
        }
        for instruction, expected in cases.items():
            with self.subTest(instruction=instruction):
                code = assemble_source(task(instruction))[HEADER.size:]
                self.assertEqual(code, bytes.fromhex(expected))
                self.assertEqual(instruction_layout(code), ({0}, set()))
        code = assemble_source(task("mov sil, byte ptr [rip + near]\nnear: ret"))[HEADER.size:]
        self.assertEqual(code, bytes.fromhex("40 8a 35 00 00 00 00 c3"))
        self.assertEqual(instruction_layout(code), ({0, 7}, {3}))

    def test_narrow_registers_reject_width_conflicts_and_redundant_prefixes(self):
        for statement in (
            "mov r8b, ah", "mov ah, spl", "and bh, r9b", "cmp ch, [r12]",
            "mov [rax + r12 * 2], dh", "mov byte ptr [rax], ax",
            "mov al, 256", "add r8w, -32769", "lea ax, [rax]", "push ax", "pop al",
            "mov edi, [ax]", "jmp r14w", "ah: ret", ".equ r15b, 1",
        ):
            with self.subTest(statement=statement), self.assertRaises(AssemblyError):
                assemble_source(task(statement))
        for encoded in (
            "40 b0 01", "40 88 c0", "40 88 04 24", "40 80 20 01",
            "48 88 c0", "66 88 c0", "66 8d 00", "66 41 b8 01",
            "44 b0 01", "66 42 b8 01 00", "66 81 c0 7f 00", "66 48 89 c0",
        ):
            with self.subTest(encoded=encoded), self.assertRaises(AssemblyError):
                instruction_layout(bytes.fromhex(encoded))

    def test_memory_decoder_rejects_noncanonical_or_truncated_forms(self):
        cases = (
            "8d c0", "8b c0", "3b c0", "41 8b 05 00 00 00 00",
            "8b 04", "8b 04 64", "8b 44 24", "8b 40 00",
            "8b 80 7f 00 00 00", "8b 80 01 00",
            "42 8b 00", "42 89 c0", "42 b8 00 00 00 00", "42 50",
            "8d 04 0d 00 00 00 00", "8b 04 20", "8b 44 08 00",
        )
        for encoded in cases:
            with self.subTest(encoded=encoded), self.assertRaises(AssemblyError):
                instruction_layout(bytes.fromhex(encoded))

    def test_branch_aliases_match_the_same_encoding(self):
        for alias, canonical in (("jz", "je"), ("jnz", "jne"), ("jc", "jb"), ("jnc", "jae"),
                                 ("jpe", "jp"), ("jpo", "jnp")):
            with self.subTest(alias=alias):
                self.assertEqual(assemble_source(task(f"{alias} start")), assemble_source(task(f"{canonical} start")))

    def test_rip_references_use_signed_displacements_from_instruction_end(self):
        source = """.entry start
early: nop
start: lea r9, [RIP + late]
mov eax, dword ptr [rip + early]
cmp qword ptr [rip + late], r11
late: ret
"""
        image = assemble_source(source)
        code = image[HEADER.size:]
        self.assertEqual(code, bytes.fromhex(
            "90 4c 8d 0d 0d 00 00 00 8b 05 f2 ff ff ff 4c 39 1d 00 00 00 00 c3"
        ))
        self.assertEqual(instruction_layout(code), ({0, 1, 8, 14, 21}, {4, 10, 17}))

    def test_rip_memory_immediate_fixups_count_every_suffix_byte(self):
        source = task("""cmp byte ptr [rip + near], 0xc3
test word ptr [rip + near], 0x101
mov dword ptr [rip + near], 0x78
cmp qword ptr [rip + near], 127
near: ret
mov qword ptr [rip + near], -1
""")
        code = assemble_source(source)[HEADER.size:]
        self.assertEqual(code, bytes.fromhex(
            "80 3d 1b 00 00 00 c3 "
            "66 f7 05 12 00 00 00 01 01 "
            "c7 05 08 00 00 00 78 00 00 00 "
            "48 83 3d 00 00 00 00 7f c3 "
            "48 c7 05 f4 ff ff ff ff ff ff ff"
        ))
        starts = {0, 7, 16, 26, 34, 35}
        fields = {2: 7, 10: 16, 18: 26, 29: 34, 38: 46}
        self.assertEqual(instruction_layout(code), (starts, set(fields)))
        self.assertEqual(instruction_boundaries(code), (starts, fields))

    def test_rip_relative_syntax_requires_a_plain_case_sensitive_symbol(self):
        for operand in ("[rip]", "[rip - start]", "[rip + start + 1]", "[rip + rax]",
                        "[rip + 1]", "[rip + start * 2]"):
            with self.subTest(operand=operand), self.assertRaises(AssemblyError):
                assemble_source(task(f"lea rax, {operand}"))
        with self.assertRaisesRegex(AssemblyError, "undefined RIP-relative label"):
            assemble_source(task("mov rax, [rip + Start]"))
    def test_comments_case_and_label_aliases_are_deterministic(self):
        formatted = ".ENTRY Start # declaration\n\nStart: ; alias\nSame:\tMOV\tEDI, 0x49\n"
        self.assertEqual(assemble_source(formatted), assemble_source(task("mov edi, 73")))
        with self.assertRaisesRegex(AssemblyError, "undefined entry label"):
            assemble_source(formatted.replace("Start:", "start:"))

    def test_invalid_labels_and_bad_entry(self):
        cases = {
            "ret": "missing .entry",
            ".entry nowhere\nret": "^1: undefined entry label",
            ".entry start\nstart:": "^2: label.*end of the image",
            ".entry start\nstart: jmp end\nend:": "^3: label.*end of the image",
            ".entry start\nstart: nop\nstart: ret": "^3: duplicate label",
            ".entry start\n.entry start\nstart: ret": "^2: duplicate .entry",
            ".entry start, other\nstart: ret": "^1: .entry expects 1 operand",
            ".entry 5start\n5start: ret": "^1: invalid label",
            ".entry start\nstart: ret\nr8: nop": "^3: label.*register name",
            task("jmp missing"): "^3: undefined branch label",
            task("jmp 12"): "^3: invalid label",
            task("jmp rax"): "^3: branch requires a label",
        }
        for source, pattern in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(AssemblyError, pattern):
                assemble_source(source)

    def test_invalid_instructions_operands_and_widths(self):
        cases = {
            "div ecx": "unknown instruction",
            "mov invalid, 1": "expected a supported register",
            "mov rax, eax": "register widths must match",
            "cmp ecx, rax": "register widths must match",
            "add eax, 4294967296": "literal does not fit 32 bits",
            "mov eax, [rax - rcx]": "invalid memory operand",
            "mov eax, 0x": "expected a register or integer literal",
            "mov eax, 4294967296": "literal does not fit 32 bits",
            "mov eax, -2147483649": "literal does not fit 32 bits",
            "mov rax, 18446744073709551616": "literal does not fit 64 bits",
            "mov rax, -9223372036854775809": "literal does not fit 64 bits",
            "mov rax, " + "9" * 10000: "literal does not fit 64 bits",
            "mov eax,": "mov expects 2 operands",
            "pop r8d": "pop requires a 64-bit register",
            "int 0x81": "system call vector 0x80",
            "ret 1": "ret expects 0 operands",
        }
        for statement, pattern in cases.items():
            with self.subTest(statement=statement[:80]), self.assertRaisesRegex(AssemblyError, pattern):
                assemble_source(task(statement))

    def test_source_and_exact_image_bounds(self):
        maximum_body = "nop\n" * (IMAGE_LIMIT - HEADER.size - 1) + "ret"
        image = assemble_source(task(maximum_body))
        self.assertEqual(len(image), IMAGE_LIMIT)
        self.assertEqual(image[-1], 0xc3)
        with self.assertRaisesRegex(AssemblyError, "executable exceeds one 4096-byte page"):
            assemble_source(task(maximum_body + "\nnop"))
        with self.assertRaisesRegex(AssemblyError, "source exceeds 65536 characters"):
            assemble_source(" " * (SOURCE_LIMIT + 1))

    def test_ivx2_header_and_entry_in_fourth_page(self):
        source = "# wide task\n.IVX2\t9 ; data pages\n.entry start\nearly: ret\n"
        source += "mov r8,0\n" * 1636 + "nop\nnop\nstart: ret\n"
        image = assemble_source(source)
        self.assertEqual(len(image), IVX2_IMAGE_LIMIT)
        self.assertEqual(IVX2_HEADER.unpack_from(image), (b"IVX2", 2, len(image), len(image) - 1, 9))
        self.assertEqual(image[IVX2_HEADER.size], 0xc3)
        self.assertEqual(image[-1], 0xc3)
        with self.assertRaisesRegex(AssemblyError, "IVX2 executable exceeds 16384 bytes"):
            assemble_source(source + "nop\n")

    def test_ivx2_requires_one_leading_directive(self):
        for value in ("", "0", "10", "01", "+3", "1 2", "７"):
            with self.subTest(value=value), self.assertRaisesRegex(AssemblyError, "data page count"):
                assemble_source(f".ivx2 {value}\n" + task("ret"))
        for misplaced in (".entry start\n.ivx2 1\nstart: ret", ".ivx2 1\n.ivx2 2\n" + task("ret")):
            with self.subTest(source=misplaced), self.assertRaisesRegex(AssemblyError, "first directive"):
                assemble_source(misplaced)
        with self.assertRaisesRegex(AssemblyError, "standalone executable"):
            assemble_object(".ivx2 1\n" + task("ret"))

    def test_zero_data_advances_labels_and_checks_bounds(self):
        source = ".equ Count, 8\n.entry start\nstart: jmp after\n.zero (Count * 2) - 1\nafter: ret\n"
        image = assemble_source(source)
        self.assertEqual(image[HEADER.size:], b"\xe9\x0f\0\0\0" + bytes(15) + b"\xc3")
        count = IVX2_IMAGE_LIMIT - IVX2_HEADER.size - 1
        padded = assemble_source(f".ivx2 6\n.entry start\n.zero {count}\nstart: ret\n")
        self.assertEqual(IVX2_HEADER.unpack_from(padded), (b"IVX2", 2, IVX2_IMAGE_LIMIT, IVX2_IMAGE_LIMIT - 1, 6))
        self.assertEqual(padded[IVX2_HEADER.size:-1], bytes(count))
        for expression in ("-1", "999999999", "Before", "2 junk"):
            with self.subTest(expression=expression), self.assertRaises(AssemblyError):
                assemble_source(task(f".zero {expression}\nret"))
        with self.assertRaisesRegex(AssemblyError, "standalone executable"):
            assemble_object(task(".zero 1\nret"))
        with self.assertRaisesRegex(AssemblyError, "end of the image"):
            assemble_source(task("ret\nend: .zero 0"))

    def test_ivx2_preserves_relative_branch_encodings(self):
        source = task("call worker\nret\nworker: jmp start\n")
        legacy = assemble_source(source)
        extended = assemble_source(".ivx2 1\n" + source)
        self.assertEqual(extended[IVX2_HEADER.size:], legacy[HEADER.size:])

    def test_standalone_initialized_data_and_local_address_differences(self):
        image = assemble_source("""
            .ivx2 1
            .equ Small, 7
            .equ Large, 11
            .entry start
            start: ret
            .Ltable: .long later - .Ltable, start-.Ltable, Large - Small
            .Byte 1, -128, 255
            .word -32768, 65535
            .short Small * Large
            .long -1, 4294967295
            .quad -9223372036854775808, 9223372036854775807
            later: ret
        """)
        data = (
            b"\x01\x80\xff" + b"\x00\x80\xff\xff\x4d\x00"
            + b"\xff" * 8
            + b"\x00" * 7 + b"\x80" + b"\xff" * 7 + b"\x7f"
        )
        self.assertEqual(
            image[IVX2_HEADER.size:],
            b"\xc3" + (12 + len(data)).to_bytes(4, "little")
            + b"\xff" * 4 + b"\x04\0\0\0" + data + b"\xc3",
        )

    def test_initialized_data_rejects_bad_operands_and_image_overflow(self):
        for directive in (
            ".byte", ".byte ,1", ".word 1,", ".long 1,,2", ".short 1 2",
            ".byte 256", ".byte -129", ".word 65536", ".short -32769",
            ".long 4294967296", ".long -2147483649", ".quad 9223372036854775808",
            ".quad start - start", ".long missing - start", ".long start - .Lmissing",
            ".long start - start + 1",
        ):
            with self.subTest(directive=directive), self.assertRaises(AssemblyError):
                assemble_source(task("ret\n" + directive))
        with self.assertRaisesRegex(AssemblyError, "exceeds the 4096-byte image limit"):
            assemble_source(task("ret\n.zero 4077\n.long 0"))
        with self.assertRaisesRegex(AssemblyError, "standalone executable"):
            assemble_object(task("ret\n.byte 0"))
        with self.assertRaisesRegex(AssemblyError, "signed 64-bit range"):
            assemble_source("""
                .equ High, 9223372036854775807
                .equ Low, -1
                .entry High
                High: ret
                Low: ret
                .long High - Low
            """)

    def test_quoted_ascii_data_preserves_punctuation_and_string_boundaries(self):
        image = assemble_source(r'''
            .entry start
            start: jmp after
            message: .ASCII "Usage: #; , \"quoted\"", "", "\\" # outside comment
            words: .asciz "", "hi\n\r\b\t\f", "end" ; outside comment
            after: ret
        ''')
        data = b'Usage: #; , "quoted"\\\0hi\n\r\b\t\f\0end\0'
        self.assertEqual(image[HEADER.size:],
                         b"\xe9" + len(data).to_bytes(4, "little") + data + b"\xc3")

    def test_string_data_rejects_invalid_literals_and_overflow(self):
        for directive in (
            '.ascii', '.ascii "open', '.ascii "dangling\\', '.ascii "one" "two"',
            '.asciz , "a"', '.asciz "a",', '.ascii "a",,"b"', '.ascii "a" stray',
            r'.ascii "\0"', r'.asciz "\a"', r'.asciz "\v"', r'.asciz "\z"',
            '.ascii "raw\tcontrol"', '.ascii "raw\0control"',
            '.ascii "café"', '.ascii\u00a0"one"', '.ascii "one"\u00a0',
            '.ascii "one"\v.ascii "two"',
        ):
            with self.subTest(directive=directive), self.assertRaises(AssemblyError):
                assemble_source(task("ret\n" + directive))
        with self.assertRaisesRegex(AssemblyError, "standalone executable"):
            assemble_object(task('ret\n.asciz "a"'))

        payload = "x" * (IMAGE_LIMIT - HEADER.size - 1)
        self.assertEqual(len(assemble_source(task(f'ret\n.ascii "{payload}"'))), IMAGE_LIMIT)
        with self.assertRaisesRegex(AssemblyError, "exceeds the 4096-byte image limit"):
            assemble_source(task(f'ret\n.asciz "{payload}"'))

    def test_cli_output_is_atomic_and_sample_is_reproducible(self):
        language = Path(__file__).resolve().parents[1] / "language"
        sample = language / "examples" / "status.asm"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.asm"
            output = Path(directory) / "task.ivx"
            source.write_bytes(sample.read_bytes())
            command = [sys.executable, str(language / "assembler.py"), str(source), str(output)]
            subprocess.run(command, check=True)
            image = output.read_bytes()
            self.assertEqual(image, assemble_source(sample.read_text(encoding="utf-8")))
            source.write_text(task("mov rax, invalid"), encoding="utf-8")
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(": 3: expected a register or integer literal", result.stderr)
            self.assertEqual(output.read_bytes(), image)

    def test_include_splices_one_explicit_dependency_and_preserves_labels(self):
        source = (
            '.ivx2 1\n.entry start\nstart: call .Lworker\nret\n'
            '.INCLUDE "lib/common.inc" # comment\n.Lfinish: ret\n'
        )
        dependency = ".equ Value, 73\n.Lworker: mov edi,Value\njmp .Lfinish"
        joined = source.replace('.INCLUDE "lib/common.inc" # comment', dependency)
        self.assertEqual(
            assemble_source(source, include_file=("/lib/common.inc", dependency)),
            assemble_source(joined),
        )
        object_source = '.include "/lib/common.inc"\n.global worker\n'
        self.assertEqual(
            assemble_object(object_source, include_file=("lib/common.inc", "worker: ret")),
            assemble_object("worker: ret\n.global worker\n"),
        )

    def test_include_rejects_ungranted_paths_and_duplicate_or_nested_directives(self):
        dependency = ("lib/common.inc", "ret")
        for path in ("other/common.inc", "lib/../common.inc", "lib//common.inc",
                     "lib/Common.inc", "lib\\common.inc", "lib/", "a" * 32):
            with self.subTest(path=path), self.assertRaises(AssemblyError):
                assemble_source(task(f'.include "{path}"\nret'), include_file=dependency)
        source = '.entry start\nstart: ret\n.include "lib/common.inc"\n'
        with self.assertRaisesRegex(AssemblyError, "no source granted"):
            assemble_source(source)
        with self.assertRaisesRegex(AssemblyError, "only one"):
            assemble_source(source + '.include "/lib/common.inc"', include_file=dependency)
        with self.assertRaisesRegex(AssemblyError, r"/lib/common\.inc:1: nested"):
            assemble_source(source, include_file=(dependency[0], '.include "other.inc"'))
        with self.assertRaisesRegex(AssemblyError, "first directive"):
            assemble_source('.include "lib/common.inc"\n.ivx2 1\n' + task("ret"),
                            include_file=(dependency[0], ""))
        header, suffix = ".entry start\n", "start: ret\n"
        source = header + '.include "lib/common.inc"\r\n' + suffix
        filler = "x" * (SOURCE_LIMIT - len(header + suffix) - 2)
        self.assertEqual(assemble_source(source, include_file=(dependency[0], "#" + filler + "\n")),
                         assemble_source(task("ret")))
        with self.assertRaisesRegex(AssemblyError, "expanded source exceeds"):
            assemble_source(source, include_file=(dependency[0], "#" + filler + "x\n"))

    def test_cli_include_reads_only_explicit_local_file(self):
        assembler = Path(__file__).resolve().parents[1] / "language" / "assembler.py"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, dependency, output = (root / name for name in ("main.asm", "local.inc", "task.ivx"))
            source.write_text('.entry start\n.include "boot/part.inc"\n', encoding="ascii")
            dependency.write_text("start: ret", encoding="ascii")
            command = [sys.executable, str(assembler), str(source), str(output)]
            subprocess.run([*command, "--include", "/boot/part.inc", str(dependency)], check=True)
            original = output.read_bytes()
            self.assertEqual(original, assemble_source(task("ret")))
            rejected = subprocess.run([*command, "--include", "/other/part.inc", str(dependency)],
                                      capture_output=True, check=False)
            self.assertEqual(rejected.returncode, 1)
            self.assertIn(b"no source granted", rejected.stderr)
            self.assertEqual(output.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
