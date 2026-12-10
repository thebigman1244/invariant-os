from dataclasses import replace
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from language.assembler import AssemblyError, assemble_object, assemble_source
from language.compiler import HEADER, IMAGE_LIMIT
from language.linker import LinkError, MODULE_LIMIT, link_objects
from language.objectfile import (
    CODE_LIMIT, NO_ENTRY, OBJECT_HEADER, OBJECT_LIMIT, OBJECT_MAGIC, OBJECT_VERSION, SYMBOL_LIMIT,
    ObjectModule, decode_object, encode_object,
)


def task(body):
    return ".entry start\nstart:\n" + body


def module(code, *, entry=0, exports=(), imports=(), relocations=()):
    return encode_object(ObjectModule(code, entry, exports, imports, relocations))


class ModuleAssemblerTests(unittest.TestCase):
    def test_object_records_explicit_symbols_and_only_unresolved_fixups(self):
        source = """.entry start
.global entry_alias
.extern external
early: ret
entry_alias:
start: je external
       jmp early
"""
        raw = assemble_object(source)
        obj = decode_object(raw)
        self.assertEqual(OBJECT_HEADER.unpack_from(raw),
                         (OBJECT_MAGIC, OBJECT_VERSION, 12, 1, 1, 1, 1))
        self.assertEqual(obj.exports, (("entry_alias", 1),))
        self.assertEqual(obj.imports, ("external",))
        self.assertEqual(obj.relocations, ((3, "external"),))
        self.assertEqual(obj.code, bytes.fromhex("c3 0f 84 00000000 e9 f4ffffff"))
        self.assertEqual(encode_object(obj), raw)
        self.assertEqual(OBJECT_HEADER.unpack_from(assemble_object("ret"))[3], NO_ENTRY)

    def test_symbol_declaration_errors(self):
        cases = {
            ".global absent\nret": "undefined global label",
            ".extern inside\ninside: ret": "is locally defined",
            ".global item\n.extern item\nitem: ret": "duplicate symbol declaration",
            ".extern foo\n.extern foo\nret": "duplicate symbol declaration",
            ".global rAx\nret": "invalid object symbol",
            ".extern " + "a" * 64 + "\nret": "invalid object symbol",
            ".extern foo, bar\nret": "expects 1 operand",
            "call absent": "undefined branch label",
            ".extern foo": "object has no instructions",
            ".entry absent\nret": "undefined entry label",
            ".entry yes\n.entry yes\nyes: ret": "duplicate .entry",
        }
        for source, pattern in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(AssemblyError, pattern):
                assemble_object(source)
        with self.assertRaisesRegex(AssemblyError, "unknown instruction"):
            assemble_source(".global start\n" + task("ret"))

    def test_symbol_count_bound(self):
        source = "\n".join(f".extern name{i}" for i in range(SYMBOL_LIMIT + 1)) + "\nret"
        with self.assertRaisesRegex(AssemblyError, "exceeds 256 declarations"):
            assemble_object(source)


class LinkerTests(unittest.TestCase):
    def test_cross_module_call_in_both_directions_and_nonfirst_entry(self):
        main = assemble_object(".extern calculate\n" + task("call calculate\nret"))
        helper = assemble_object(".global calculate\ncalculate: mov edi, 73\nret")
        forward = link_objects((main, helper))
        reverse = link_objects((helper, main))
        self.assertEqual(HEADER.unpack_from(forward), (b"IVX1", 1, len(forward), HEADER.size))
        self.assertEqual(HEADER.unpack_from(reverse), (b"IVX1", 1, len(reverse), HEADER.size + 6))
        self.assertEqual(forward[HEADER.size:], bytes.fromhex("e801000000 c3 bf49000000 c3"))
        self.assertEqual(reverse[HEADER.size:], bytes.fromhex("bf49000000 c3 e8f5ffffff c3"))

    def test_cross_module_rip_references_relocate_in_both_orders(self):
        source = ".extern shared\n" + task("lea r11, [rip + shared]\ncmp eax, [rip + shared]\nret")
        main = assemble_object(source)
        helper = assemble_object(".global shared\nshared: ret")
        self.assertEqual(decode_object(main).relocations, ((3, "shared"), (9, "shared")))
        forward = link_objects((main, helper))
        reverse = link_objects((helper, main))
        self.assertEqual(forward[HEADER.size:], bytes.fromhex("4c 8d 1d 07000000 3b 05 01000000 c3 c3"))
        self.assertEqual(reverse[HEADER.size:], bytes.fromhex("c3 4c 8d 1d f8ffffff 3b 05 f2ffffff c3"))
        self.assertEqual(HEADER.unpack_from(reverse)[3], HEADER.size + 1)
        with self.assertRaisesRegex(LinkError, "unresolved external symbol 'shared'"):
            link_objects((main,))

    def test_rip_immediate_relocations_use_instruction_end_in_both_orders(self):
        source = ".extern shared\n" + task("""cmp byte ptr [rip + shared], 0xc3
test word ptr [rip + shared], 0x101
mov dword ptr [rip + shared], 0x78
cmp qword ptr [rip + shared], 127
ret
""")
        main = assemble_object(source)
        helper = assemble_object(".global shared\nshared: ret")
        obj = decode_object(main)
        fields = ((2, 7), (10, 16), (18, 26), (29, 34))
        self.assertEqual(obj.relocations, tuple((offset, "shared") for offset, _ in fields))
        for offset, _ in fields:
            self.assertEqual(obj.code[offset:offset + 4], bytes(4))
        for objects, main_base, target in (((main, helper), 0, 35), ((helper, main), 1, 0)):
            with self.subTest(main_base=main_base):
                linked = link_objects(objects)[HEADER.size:]
                expected = bytearray(obj.code)
                for offset, end in fields:
                    struct.pack_into("<i", expected, offset, target - (main_base + end))
                self.assertEqual(linked[main_base:main_base + len(expected)], expected)

    def test_rip_immediate_relocation_cannot_name_the_suffix(self):
        main = decode_object(assemble_object(".extern shared\n" + task(
            "mov dword ptr [rip + shared], 0\nret"
        )))
        helper = assemble_object(".global shared\nshared: ret")
        cases = (
            (encode_object(replace(main, relocations=((6, "shared"),))), "outside a branch operand"),
            (encode_object(replace(main, code=bytes.fromhex("c7 05 01000000 00000000 c3"))),
             "nonzero placeholder"),
            (module(bytes.fromhex("83 3d 01000000 01 c3")), "leaves its instruction layout"),
            (module(bytes.fromhex("66 f7 05 00000000 01")), "truncated instruction"),
        )
        for invalid, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(LinkError, reason):
                link_objects((invalid, helper))

    def test_rip_relative_relocations_require_exact_fields_and_targets(self):
        valid = decode_object(assemble_object(".extern shared\n" + task("lea rax, [rip + shared]\nret")))
        helper = assemble_object(".global shared\nshared: ret")
        cases = (
            (module(bytes.fromhex("49 8d 05 00000000 c3")), "invalid prefix on RIP-relative"),
            (module(bytes.fromhex("4a 8d 05 00000000 c3")), "invalid prefix on RIP-relative"),
            (module(bytes.fromhex("48 8d 05 faffffff c3")), "reference.*leaves its instruction layout"),
            (module(bytes.fromhex("48 8d 05 0000")), "truncated instruction"),
            (encode_object(replace(valid, relocations=((4, "shared"),))), "outside a branch operand"),
            (encode_object(replace(valid, code=bytes.fromhex("48 8d 05 01000000 c3"))), "nonzero placeholder"),
        )
        for obj, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(LinkError, pattern):
                link_objects((obj, helper))

    def test_own_module_links_to_direct_bytes_with_all_supported_opcode_classes(self):
        body = """mov r15, -1
mov r9d, 4
mov r9, r15
add rax, r9
sub r9d, esi
xor rbx, rbx
cmp r9, r15
test edi, edi
push r8
pop r15
nop
int 128
ud2
ret
"""
        for op in ("jmp", "call", "je", "jne", "jl", "jle", "jg", "jge",
                   "jb", "jbe", "ja", "jae", "jo", "jno"):
            body += f"{op} start\n"
        source = task(body)
        self.assertEqual(link_objects([assemble_object(source)]), assemble_source(source))

    def test_link_requires_exactly_one_entry_and_explicit_resolved_symbols(self):
        entry = assemble_object(task("ret"))
        library = assemble_object(".global named\nnamed: ret")
        duplicate = assemble_object(".global named\nnamed: nop")
        different_case = assemble_object(".extern Named\nret")
        missing = assemble_object(".extern absent\nret")
        cases = (
            ([], "requires at least one object"),
            ([library], "no entry declaration"),
            ([entry, entry], "multiple entry declarations"),
            ([entry, library, duplicate], "duplicate global symbol"),
            ([entry, library, different_case], "unresolved external symbol 'Named'"),
            ([entry, missing], "unresolved external symbol 'absent'"),
        )
        for objects, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(LinkError, pattern):
                link_objects(objects)

    def test_object_and_aggregate_fit_one_page(self):
        first = assemble_object(task("nop\n" * (CODE_LIMIT - 2) + "ret"))
        one_byte = assemble_object("ret")
        self.assertEqual(len(link_objects([first, one_byte])), IMAGE_LIMIT)
        with self.assertRaisesRegex(LinkError, "linked executable exceeds"):
            link_objects([first, one_byte, one_byte])
        with self.assertRaisesRegex(LinkError, "at most"):
            link_objects([assemble_object(task("ret"))] + [one_byte] * MODULE_LIMIT)
        with self.assertRaisesRegex(LinkError, "outside the supported bounds"):
            link_objects([bytes(OBJECT_LIMIT + 1)])

    def test_bad_records_and_instruction_boundaries_are_rejected(self):
        entry = assemble_object(task("ret"))
        exporting = assemble_object(".global x\n" + task("x: ret"))
        malformed = (
            (entry[:-1], "invalid object code size"),
            (entry + b"\0", "trailing bytes"),
            (b"IVX1" + entry[4:], "unsupported object format"),
            (exporting[:-1], "truncated object record"),
            (exporting[:-2] + b"\0x", "invalid object symbol length"),
            (exporting[:-1] + b"\xff", "non-ASCII object symbol"),
            (module(b"\xb8\0\0\0\0\xc3", entry=1), "entry does not identify"),
            (module(b"\xb8\0\0\0\0\xc3", exports=(("hidden", 1),)), "invalid export"),
            (module(b"\xc3", exports=(("rax", 0),)), "invalid export"),
            (module(b"\xc3", imports=("R8",)), "invalid import"),
            (module(b"\x48", entry=0), "invalid register prefix"),
            (module(b"\xe9\1\0\0\0\xc3"), "local branch"),
            (module(b"\x0f\x88\0\0\0\0"), "unsupported instruction"),
            (module(b"\x48\xb8\0\0"), "truncated instruction"),
            (module(b"\xc3", exports=(("x", 0),), imports=("x",)), "duplicate object symbol"),
        )
        for image, pattern in malformed:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(LinkError, pattern):
                link_objects([image])

    def test_malformed_relocations_are_rejected_before_linking(self):
        source = assemble_object(".extern outside\n" + task("call outside\nret"))
        obj = decode_object(source)
        cases = (
            (replace(obj, relocations=((1, "outside"), (1, "outside"))), "duplicate relocation"),
            (replace(obj, relocations=((2, "outside"),)), "outside a branch operand"),
            (replace(obj, relocations=((8, "outside"),)), "invalid relocation offset"),
            (replace(obj, code=b"\xe8\x01\x00\x00\x00\xc3"), "nonzero placeholder"),
            (ObjectModule(bytes.fromhex("48b8e800000000000000c3"), 0,
                          (), ("outside",), ((3, "outside"),)), "outside a branch operand"),
        )
        for item, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(LinkError, pattern):
                link_objects([encode_object(item)])
        with self.assertRaisesRegex(LinkError, "invalid relocation offset or import index"):
            link_objects([source[:-4] + struct.pack("<I", 1)])

    def test_cli_reports_failure_without_replacing_existing_output(self):
        language = Path(__file__).resolve().parents[1] / "language"
        with TemporaryDirectory() as temp:
            scratch = Path(temp)
            source = scratch / "task.asm"
            obj = scratch / "task.ivo"
            output = scratch / "task.ivx"
            source.write_text(task("ret"), encoding="utf-8")
            subprocess.run([sys.executable, str(language / "assembler.py"), "--object",
                            str(source), str(obj)], check=True)
            command = [sys.executable, str(language / "linker.py"), "-o", str(output), str(obj)]
            subprocess.run(command, check=True)
            previous = output.read_bytes()
            obj.write_bytes(b"invalid")
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("object 1", result.stderr)
            self.assertEqual(output.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
