import unittest

from language.assembler import AssemblyError, assemble_source
from language.include_pack import ENTRY, HEADER, PACK_LIMIT, decode_include_pack, encode_include_pack


class IncludePackTests(unittest.TestCase):
    def test_canonical_pack_is_order_independent_and_preserves_bytes(self):
        sources = {"/bin/b.inc": b"", "bin/a.inc": b"nop\r\n"}
        image = encode_include_pack(sources)
        self.assertEqual(image, encode_include_pack(dict(reversed(list(sources.items())))))
        self.assertEqual(list(decode_include_pack(image).items()),
                         [("/bin/a.inc", b"nop\r\n"), ("/bin/b.inc", b"")])

    def test_maximum_pack_size(self):
        limit = PACK_LIMIT - HEADER.size - ENTRY.size - len("/a")
        pack = encode_include_pack({"/a": b"x" * limit})
        self.assertEqual(len(pack), PACK_LIMIT)
        self.assertEqual(decode_include_pack(pack), {"/a": b"x" * limit})
        with self.assertRaisesRegex(ValueError, "exceeds"):
            encode_include_pack({"/a": b"x" * (limit + 1)})

    def test_invalid_names_and_duplicate_aliases(self):
        for path in ("../a", "//a", "a/./b", "a\\b", "a b", "é", "/"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "invalid typed"):
                encode_include_pack({path: b""})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            encode_include_pack({"a": b"", "/a": b""})

    def test_rejects_duplicate_record_and_noncanonical_range(self):
        pack = encode_include_pack({"/a": b"", "/b": b"ret"})
        second_path, size, text, text_size = ENTRY.unpack_from(pack, HEADER.size + ENTRY.size)
        duplicate = pack[:second_path] + b"/a" + pack[text:]
        with self.assertRaisesRegex(ValueError, "sorted"):
            decode_include_pack(duplicate)
        offset = HEADER.size + ENTRY.size
        bad_entry = ENTRY.pack(second_path, size, text + 1, text_size - 1)
        with self.assertRaisesRegex(ValueError, "range"):
            decode_include_pack(pack[:offset] + bad_entry + pack[offset + ENTRY.size:])

    def test_pack_expansion_count_and_main_mode(self):
        empty = encode_include_pack({"/a": b".include \"/b\"", "/b": b""})
        instruction = ".entry start\nstart: ret\n"
        include = '.include "a"\n'
        self.assertEqual(assemble_source(include * 64 + instruction, include_pack=empty),
                         assemble_source(instruction))
        with self.assertRaisesRegex(AssemblyError, "expansion limit"):
            assemble_source(include * 65 + instruction, include_pack=empty)
        with self.assertRaisesRegex(AssemblyError, "first directive"):
            assemble_source(include + ".ivx2 1\n" + instruction, include_pack=empty)
