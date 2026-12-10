"""Execute the hosted V2 relocation and mixed-version compatibility checks."""

from dataclasses import replace
from struct import pack_into, unpack_from
import unittest

from language.objectfile import OBJECT_HEADER, ObjectModule, encode_object

from language.kernel_linker import (
    BUNDLE_HEADER, BUNDLE_RECORD, HEADER_TEMPLATE, IMAGE_HEADER, V2_RELOCATION,
    KernelObject, Kind, LinkError, Relocation, decode_bundle, decode_ivko,
    encode_bundle, encode_ivko, link_ivko,
)


NEAR_CALL = b"\xe8\0\0\0\0"
LEA_RAX = b"\x48\x8d\x05\0\0\0\0"
LEA_R9 = b"\x4c\x8d\x0d\0\0\0\0"
RET = b"\xc3"


def signed(image, offset):
    return unpack_from("<i", image, offset)[0]


def legacy_object(code, *, exports=(), imports=(), calls=()):
    return b"IVKO" + encode_object(ObjectModule(code, None, exports, imports, calls))[4:]


class KernelLinkerV2Tests(unittest.TestCase):
    def test_mixed_bundle_links_lea_calls_and_signed_differences(self):
        data = bytes(4 * 4)
        head = KernelObject(
            HEADER_TEMPLATE + LEA_RAX + LEA_R9 + NEAR_CALL + RET + data, 16,
            (("image_start", 0), ("probe", 16)), imports=("worker", "worker_end"),
            relocations=(
                Relocation(19, Kind.LEA32, "worker"),
                Relocation(26, Kind.LEA32, "worker_end"),
                Relocation(31, Kind.CALL32, "worker"),
                Relocation(36, Kind.DIFF32, "worker", 0),
                Relocation(40, Kind.DIFF32, 0, "worker"),
                Relocation(44, Kind.DIFF32, "worker_end", "worker"),
                Relocation(48, Kind.DIFF32, "worker", "worker_end"),
            ),
        )
        legacy = legacy_object(NEAR_CALL + RET, exports=(("peer", 0),),
                               imports=("probe",), calls=((1, "probe"),))
        worker = KernelObject(
            LEA_RAX + RET,
            exports=(("worker", 0), ("worker_end", 8)), imports=("image_start",),
            relocations=(Relocation(3, Kind.LEA32, "image_start"),),
        )
        first, newest = map(encode_ivko, (head, worker))
        archive = encode_bundle([legacy, newest])
        self.assertEqual(decode_ivko(first), head)
        self.assertEqual(decode_bundle(archive), (decode_ivko(legacy), worker))
        image = link_ivko(first, archive)
        base, end = len(head.code) + len(NEAR_CALL + RET), len(image)
        self.assertEqual(IMAGE_HEADER.unpack_from(image), (b"IVK1", 1, end, 16))
        self.assertEqual(23 + signed(image, 19), base)
        self.assertEqual(30 + signed(image, 26), end)
        self.assertEqual(35 + signed(image, 31), base)
        self.assertEqual(tuple(signed(image, field) for field in (36, 40, 44, 48)), (base, -base, 8, -8))
        self.assertEqual(len(head.code) + 5 + signed(image, len(head.code) + 1), 16)
        self.assertEqual(base + 7 + signed(image, base + 3), 0)

    def test_signed_diff_straddles_the_page_seam_at_maximum_image_size(self):
        seam = 4094
        head = KernelObject(HEADER_TEMPLATE + RET + bytes(seam + 4 - 17), 16, imports=("tail",),
                            relocations=(Relocation(seam, Kind.DIFF32, 0, "tail"),))
        tail = KernelObject(bytes(65536 - len(head.code)), exports=(("tail", 0),))
        first, second = map(encode_ivko, (head, tail))
        image = link_ivko(first, second)
        self.assertEqual(len(image), 65536)
        self.assertEqual(image[4094:4098], (-4098).to_bytes(4, "little", signed=True))
        self.assertEqual(image[4093], 0)
        self.assertEqual(image[4098], 0)
        with self.assertRaisesRegex(LinkError, "output limit"):
            link_ivko(first, encode_ivko(replace(tail, code=tail.code + bytes(1))))

    def test_table_kind_flags_reference_range_and_exact_length(self):
        module = KernelObject(bytes(6), imports=("target",), relocations=(Relocation(2, Kind.DIFF32, "target", 6),))
        raw = encode_ivko(module)
        record = len(raw) - V2_RELOCATION.size
        changes = (
            (record + 2, "B", 7, "unknown"),
            (record + 3, "B", 0, "DIFF32 requires"),
            (record + 3, "B", 5, "DIFF32 requires"),
            (record + 4, "<H", 1, "import index"),
            (record + 6, "<H", 7, "local offset"),
            (OBJECT_HEADER.size + 2, "B", 1, "nonzero"),
            (4, "<I", 3, "unsupported"),
            (12, "<I", 6, "entry"),
        )
        for offset, wire_type, value, reason in changes:
            with self.subTest(reason=reason, offset=offset):
                mutant = bytearray(raw)
                pack_into(wire_type, mutant, offset, value)
                with self.assertRaisesRegex(LinkError, reason):
                    decode_ivko(bytes(mutant))
        for mutant in (raw[:-1], raw + bytes(1)):
            with self.assertRaisesRegex(LinkError, "relocation table size"):
                decode_ivko(mutant)

    def test_instruction_prefix_metadata_and_disjoint_ranges(self):
        call = KernelObject(NEAR_CALL, imports=("target",), relocations=(Relocation(1, Kind.CALL32, "target"),))
        lea = KernelObject(LEA_RAX, imports=("target",), relocations=(Relocation(3, Kind.LEA32, "target"),))
        for module, position, replacement, reason in (
            (call, 0, 0xe9, "near call"), (lea, 0, 0x40, "RIP-relative"),
            (lea, 1, 0x8b, "RIP-relative"), (lea, 2, 0x85, "RIP-relative"),
        ):
            with self.subTest(position=position, replacement=replacement):
                mutant = bytearray(encode_ivko(module))
                mutant[OBJECT_HEADER.size + position] = replacement
                with self.assertRaisesRegex(LinkError, reason):
                    decode_ivko(bytes(mutant))
        raw = bytearray(encode_ivko(call))
        raw[-2] = 1
        with self.assertRaisesRegex(LinkError, "canonical"):
            decode_ivko(bytes(raw))

        diffs = KernelObject(bytes(8), imports=("target",), relocations=(
            Relocation(0, Kind.DIFF32, "target", 0), Relocation(4, Kind.DIFF32, 0, "target"),
        ))
        raw = bytearray(encode_ivko(diffs))
        pack_into("<H", raw, len(raw) - V2_RELOCATION.size, 2)
        with self.assertRaisesRegex(LinkError, "disjoint"):
            decode_ivko(bytes(raw))

    def test_external_jump_kinds_preserve_opcodes_and_reach_executable_targets(self):
        jump = b"\xe9" + bytes(4)
        conditionals = tuple(bytes((0x0f, 0x80 + condition)) + bytes(4) for condition in range(16))
        head = KernelObject(HEADER_TEMPLATE + jump, 16, exports=(("entry", 16),),
                            imports=("tail",), relocations=(Relocation(17, Kind.JMP32, "tail"),))
        peer = KernelObject(b"".join(conditionals), exports=(("tail", 0),), imports=("entry",),
                            relocations=tuple(Relocation(index * 6 + 2, Kind.JCC32, "entry")
                                              for index in range(16)))
        first, second = map(encode_ivko, (head, peer))
        image = link_ivko(first, second)
        base = len(head.code)
        self.assertEqual(image[16], 0xe9)
        self.assertEqual(21 + signed(image, 17), base)
        for index, instruction in enumerate(conditionals):
            offset = base + 6 * index
            self.assertEqual(image[offset:offset + 2], instruction[:2])
            self.assertEqual(offset + 6 + signed(image, offset + 2), 16)

        with self.assertRaisesRegex(LinkError, "address-only boundary"):
            link_ivko(first, encode_ivko(replace(peer, exports=(("tail", len(peer.code)),))))
        with self.assertRaisesRegex(LinkError, "address-only boundary"):
            link_ivko(encode_ivko(replace(head, exports=(("entry", 0),))), second)

    def test_external_jump_rejects_invalid_wire_encoding(self):
        cases = ((Kind.JMP32, b"\xe9", 0xe8, "near jump"),
                 (Kind.JCC32, b"\x0f\x85", 0x7f, "near conditional jump"))
        for kind, opcode, invalid_opcode, reason in cases:
            with self.subTest(kind=kind):
                module = KernelObject(opcode + bytes(4), imports=("target",),
                                      relocations=(Relocation(len(opcode), kind, "target"),))
                raw = encode_ivko(module)
                for index, replacement, expected in (
                    (OBJECT_HEADER.size + len(opcode) - 1, invalid_opcode, reason),
                    (len(raw) - 5, 1, "canonical"),
                    (len(raw) - 2, 1, "canonical"),
                ):
                    mutant = bytearray(raw)
                    mutant[index] = replacement
                    with self.assertRaisesRegex(LinkError, expected):
                        decode_ivko(bytes(mutant))

    def test_header_and_both_boundary_call_targets_fail_closed(self):
        head = KernelObject(HEADER_TEMPLATE + RET, 16, (("image_start", 0),))
        header_patch = replace(head, imports=("tail",),
                               relocations=(Relocation(8, Kind.DIFF32, "tail", 0),))
        tail = KernelObject(RET, exports=(("tail", 1),))
        with self.assertRaisesRegex(LinkError, "overlaps the IVK1 header"):
            link_ivko(encode_ivko(header_patch), encode_ivko(tail))
        with self.assertRaisesRegex(LinkError, "inside the IVK1 header"):
            link_ivko(encode_ivko(replace(head, exports=(("header_inner", 2),))), encode_ivko(tail))

        call = legacy_object(NEAR_CALL + RET, imports=("image_start",), calls=((1, "image_start"),))
        with self.assertRaisesRegex(LinkError, "address-only boundary"):
            link_ivko(encode_ivko(head), call)
        calling_head = KernelObject(HEADER_TEMPLATE + NEAR_CALL + RET, 16, imports=("tail",),
                                    relocations=(Relocation(17, Kind.CALL32, "tail"),))
        with self.assertRaisesRegex(LinkError, "address-only boundary"):
            link_ivko(encode_ivko(calling_head), encode_ivko(tail))

    def test_declaration_bounds_and_bundle_canonicality(self):
        members = (encode_ivko(KernelObject(RET)), legacy_object(RET))
        bundle = encode_bundle(members)
        for position, value, reason in (
            (8, 6, "header"),
            (BUNDLE_HEADER.size + BUNDLE_RECORD.size, 7, "member extent"),
        ):
            with self.subTest(position=position):
                mutant = bytearray(bundle)
                pack_into("<I", mutant, position, value)
                with self.assertRaisesRegex(LinkError, reason):
                    decode_bundle(bytes(mutant))
        with self.assertRaisesRegex(LinkError, "declare entries"):
            encode_bundle([encode_ivko(KernelObject(RET, 0))])
        exports = tuple((f"symbol_{index}", 0) for index in range(28))
        self.assertEqual(decode_ivko(encode_ivko(KernelObject(RET, exports=exports))).exports, exports)
        with self.assertRaisesRegex(LinkError, "declared symbols"):
            encode_ivko(KernelObject(RET, exports=exports + (("symbol_extra", 0),)))
