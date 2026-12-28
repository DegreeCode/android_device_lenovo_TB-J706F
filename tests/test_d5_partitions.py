# SPDX-License-Identifier: Apache-2.0
"""Offline AVB policy and liblp boundary tests using only synthetic data."""

import hashlib
import importlib.util
import io
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "partitions", Path(__file__).resolve().parents[1] / "tools/d5/partitions.py")
part = importlib.util.module_from_spec(spec)
spec.loader.exec_module(part)


def compact_fixture():
    """A minimal LP 10.0 metadata-only layout. No logical contents are allocated."""
    geometry = bytearray(part.BLOCK)
    struct.pack_into("<II", geometry, 0, 0x616C4467, 52)
    struct.pack_into("<III", geometry, 40, 65536, 3, 4096)
    geometry[8:40] = hashlib.sha256(geometry[:52]).digest()
    groups = b"".join(struct.pack("<36sIQ", name, 0, limit) for name, limit in
                      ((b"default", 0), (b"qti_dynamic_partitions_a", part.GROUP),
                       (b"qti_dynamic_partitions_b", part.GROUP)))
    device = struct.pack("<QIIQ36sI", 2048, part.ALIGN, 0, part.SUPER, b"super", 0)
    partitions = bytearray()
    extents = bytearray()
    for i, base in enumerate(part.LOGICAL):
        for slot, group in (("a", 1), ("b", 2)):
            name = (base + "_" + slot).encode()
            n = 2 * i + group - 1
            partitions.extend(struct.pack("<36s4I", name, 1, n, 1, group))
            extents.extend(struct.pack("<QIQI", 8, 0, 2048 * (n + 1), 0))
    tables = partitions + extents + groups + device
    header = bytearray(128)
    struct.pack_into("<IHHI", header, 0, 0x414C5030, 10, 0, 128)
    struct.pack_into("<I", header, 44, len(tables))
    offset = 0
    for i, (count, width) in enumerate(((8, 52), (8, 24), (3, 48), (1, 64))):
        struct.pack_into("<III", header, 80 + 12 * i, offset, count, width)
        offset += count * width
    header[48:80] = hashlib.sha256(tables).digest()
    header[12:44] = hashlib.sha256(header).digest()
    return geometry + header + tables


class PartitionTest(unittest.TestCase):
    def setUp(self):
        self.compact = compact_fixture()
        self.sizes = {base + "_" + slot: 4096 for base in part.LOGICAL for slot in "ab"}
        self.layout = part.lp_layout(self.compact, self.sizes)

    def test_full_audit_rejects_non_row_index(self):
        args = SimpleNamespace(avbtool=None, boot_only=False, root_key_sha256="a" * 64,
                               system_key_sha256="b" * 64)
        with patch.object(part, "load_avbtool"):
            for index in (None, 0, 1691193599, 1796083200):
                args.system_rollback = index
                with self.subTest(index=index), self.assertRaisesRegex(part.Invalid, "S630601"):
                    part.audit(args)

    def test_compact_and_packed_metadata(self):
        geometry = self.compact[:4096]
        metadata = self.compact[4096:].ljust(65536, b"\0")
        raw = bytearray(4096) + 2 * geometry + 6 * metadata
        image = io.BytesIO(raw)
        image.image_size = part.SUPER
        self.assertEqual(part.lp_layout(part.take_metadata(image), self.sizes), self.layout)
        for offset in (8192, 12288 + 5 * 65536):
            with self.subTest(offset=offset):
                changed = io.BytesIO(raw)
                changed.image_size = part.SUPER
                changed.seek(offset)
                changed.write(b"X")
                with self.assertRaisesRegex(part.Invalid, "copies"):
                    part.take_metadata(changed)

    def test_geometry_header_and_table_changes(self):
        for offset in (8, 4096 + 12, -1):
            with self.subTest(offset=offset):
                altered = self.compact.copy()
                altered[offset] ^= 1
                with self.assertRaisesRegex(part.Invalid, "checksum"):
                    part.lp_layout(altered, self.sizes)

    def test_both_slot_limits(self):
        for start, problem in [(0, "overlap"), (part.ALIGN, "overlap"),
                               (2 * part.ALIGN + 4096, "alignment"), (part.SUPER, "bounds")]:
            with self.subTest(start=start):
                self.layout["system_b"] = [(start, 4096)]
                with self.assertRaisesRegex(part.Invalid, problem):
                    part.check_allocations(self.layout, self.sizes)
        self.layout["system_b"] = [(2 * part.ALIGN, part.GROUP)]
        self.sizes["system_b"] = part.GROUP
        with self.assertRaisesRegex(part.Invalid, "group overflow"):
            part.check_allocations(self.layout, self.sizes)

    def test_expanded_lengths_and_partition_set(self):
        with self.assertRaisesRegex(part.Invalid, "logical size"):
            part.lp_layout(self.compact, dict(self.sizes, vendor_a=8192))
        del self.layout["product_b"]
        with self.assertRaisesRegex(part.Invalid, "partition set"):
            part.check_allocations(self.layout, self.sizes)

    def test_footer_capacity_and_truncation(self):
        capacity = part.PHYSICAL["dtbo"]
        footer = SimpleNamespace(version_major=1, version_minor=0, original_image_size=4095,
                                 vbmeta_size=896, vbmeta_offset=4096)
        desc = SimpleNamespace(image_size=4095, hash_algorithm="sha256", digest=bytes(32))
        part.check_capacity("dtbo", capacity)
        part.check_footer("dtbo", capacity, footer, 896, desc)
        for size in (capacity + 4096, capacity - 4096, capacity + 1):
            with self.assertRaises(part.Invalid):
                part.check_capacity("dtbo", size)
        footer.vbmeta_offset = capacity - 4096
        with self.assertRaisesRegex(part.Invalid, "footer bounds"):
            part.check_footer("dtbo", capacity, footer, 896, desc)

    def test_signed_descriptors_must_match_all_leaves(self):
        reports = {name: {"descriptors": {name: "signed"}} for name in (*part.LOGICAL, *part.PHYSICAL)}
        reports.update({parent: {"descriptors": dict.fromkeys(children, "signed")}
                        for parent, children in part.COVERED.items()})
        part.check_coverage(reports)
        reports["vbmeta_system"]["descriptors"]["product"] = "different"
        with self.assertRaisesRegex(part.Invalid, "descriptor differs"):
            part.check_coverage(reports)
        del reports["vbmeta"]["descriptors"]["recovery"]
        with self.assertRaisesRegex(part.Invalid, "missing descriptors"):
            part.check_coverage(reports)

    def test_signature_result_key_and_rollback_are_all_required(self):
        # Exercise result handling. Actual signatures are checked by Lineage avbtool.
        header = SimpleNamespace(SIZE=256, authentication_data_block_size=64,
                                 public_key_offset=0, public_key_size=6,
                                 signature_offset=32, signature_size=32,
                                 rollback_index=0, rollback_index_location=0)
        raw = bytes(320) + b"public"
        av = SimpleNamespace(verify_vbmeta_signature=lambda h, data: data == raw)
        pin = part.sha(b"public")
        part.check_signature(av, "vbmeta", header, raw, pin, 0)
        for data, key, index, problem in [
                (raw, pin, 1, "rollback"), (raw, part.sha(b"other"), 0, "public key"),
                (bytes(319) + b"xpublic", pin, 0, "invalid signature")]:
            with self.subTest(problem=problem), self.assertRaisesRegex(part.Invalid, problem):
                part.check_signature(av, "vbmeta", header, data, key, index)
        av.verify_vbmeta_signature = lambda *_: True
        with self.assertRaisesRegex(part.Invalid, "damaged signature accepted"):
            part.check_signature(av, "vbmeta", header, raw, pin, 0)


if __name__ == "__main__":
    unittest.main()
