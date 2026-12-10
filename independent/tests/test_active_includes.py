import unittest

from language.assembler import AssemblyError, assemble_source
from language.include_pack import encode_include_pack


MAIN = ".entry start\nstart: ret\n"


class ActiveIncludesTests(unittest.TestCase):
    def test_inactive_includes_do_not_consume_a_grant_or_validate_a_pack(self):
        source = '.if 0\n.include "missing.inc"\n.include broken\n.endif\n' + MAIN
        expected = assemble_source(MAIN)
        self.assertEqual(assemble_source(source), expected)
        self.assertEqual(assemble_source(source, include_pack=b"invalid unused pack"), expected)
        with self.assertRaisesRegex(AssemblyError, "include pack header"):
            assemble_source(source.replace(".if 0", ".if 1"), include_pack=b"invalid supplied pack")

    def test_active_sources_can_select_later_members(self):
        pack = encode_include_pack({
            "/config.inc": b".equ Installed, 1\n",
            "/worker.inc": MAIN.encode("ascii"),
            "/cycle.inc": b'.include "cycle.inc"\n',
        })
        source = """.include "config.inc"
.if Installed && !0
    .include "worker.inc"
.else
    .include "cycle.inc"
.endif
"""
        self.assertEqual(assemble_source(source, include_pack=pack), assemble_source(MAIN))
        with self.assertRaisesRegex(AssemblyError, "include cycle"):
            assemble_source(source.replace("Installed && !0", "!Installed"), include_pack=pack)

    def test_textual_condition_state_crosses_file_boundaries(self):
        pack = encode_include_pack({"/begin.inc": b".if 1\n" + MAIN.encode("ascii")})
        source = '.include "begin.inc"\n.else\n.include "missing.inc"\n.endif\n'
        self.assertEqual(assemble_source(source, include_pack=pack), assemble_source(MAIN))

    def test_direct_grant_is_consumed_only_by_an_active_include(self):
        dependency = ("/one.inc", '.if 0\n.include "nested.inc"\n.endif\n' + MAIN)
        source = '.if 0\n.include "wrong.inc"\n.endif\n.include "one.inc"\n'
        self.assertEqual(assemble_source(source, include_file=dependency), assemble_source(MAIN))
        with self.assertRaisesRegex(AssemblyError, "only one"):
            assemble_source(source + '.include "one.inc"\n', include_file=dependency)
