import unittest
from unittest.mock import patch

from language.assembler import AssemblyError, assemble_object, assemble_raw, assemble_source
from language.include_pack import encode_include_pack


HEADER = ".raw\n.entry uefi_entry\nuefi_entry: ret\n"


class BinaryIncludeTests(unittest.TestCase):
    def test_raw_include_preserves_pack_bytes_without_host_reads(self):
        payload = b'\x00\xff\r\n# .include "anything"\x80\x00'
        pack = encode_include_pack({
            "/boot/blob.bin": payload,
            "/boot/empty.bin": b"",
            "/boot/wrapper.inc": b'first: .incbin "boot/blob.bin"\n',
        })
        source = (HEADER + '.include "boot/wrapper.inc"\n'
                  + 'second: .InCbIn "/boot/blob.bin" # Bound from the same pack.\n'
                  + '.incbin "boot/empty.bin"\n.long second - first\n')
        with patch("pathlib.Path.open", side_effect=AssertionError("unexpected host file read")):
            self.assertEqual(assemble_raw(source, include_pack=pack),
                             b"\xc3" + payload * 2 + len(payload).to_bytes(4, "little"))

    def test_incbin_rejects_missing_or_invalid_grant(self):
        directive = '.incbin "boot/blob.bin"\n'
        for kwargs, error in (
            ({}, "explicitly granted include pack"),
            ({"include_file": ("/boot/blob.bin", "borrowed text")}, "explicitly granted include pack"),
            ({"include_pack": b"invalid"}, "invalid include pack"),
            ({"include_pack": encode_include_pack({"/elsewhere": b"x"})}, "no binary pack member granted"),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(AssemblyError, error):
                assemble_raw(HEADER + directive, **kwargs)
        for path in ('""', '"../blob.bin"', '"boot/blob.bin", 1', '"boot/\\blob.bin"'):
            with self.subTest(path=path), self.assertRaisesRegex(AssemblyError, "typed volume"):
                assemble_raw(HEADER + f".incbin {path}\n")

    def test_dormant_incbin_skips_path_and_pack_validation(self):
        source = HEADER + '.if 0\n.incbin bogus text\n.else\n.byte 42\n.endif\n'
        self.assertEqual(assemble_raw(source, include_pack=b"invalid"), b"\xc3\x2a")

    def test_raw_output_limit_and_mode(self):
        pack = encode_include_pack({"one": b"b"})
        source = HEADER + '.zero 16382\n.incbin "one"\n'
        self.assertEqual(len(assemble_raw(source, include_pack=pack)), 16384)
        with self.assertRaisesRegex(AssemblyError, "16384-byte raw text limit"):
            assemble_raw(source + '.incbin "one"\n', include_pack=pack)
        for assemble in (assemble_source, assemble_object):
            with self.subTest(mode=assemble.__name__), self.assertRaisesRegex(AssemblyError, "requires raw output"):
                assemble('.entry start\nstart: ret\n.incbin "one"\n', include_pack=pack)


if __name__ == "__main__":
    unittest.main()
