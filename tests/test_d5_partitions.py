# SPDX-License-Identifier: Apache-2.0
"""Offline AVB policy and liblp boundary tests using only synthetic data."""

import json
import importlib.util
import io
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "partitions", Path(__file__).resolve().parents[1] / "tools/d5/partitions.py")
part = importlib.util.module_from_spec(spec)
spec.loader.exec_module(part)


class PartitionTest(unittest.TestCase):
    def setUp(self):
        self.sizes = {base + "_" + slot: 4096 for base in part.LOGICAL for slot in "ab"}
        self.layout = {name: [((i + 1) * part.ALIGN, 4096)] for i, name in enumerate(self.sizes)}

    def dump(self, change=None, **device):
        # --json carries geometry and budgets. Text carries read-only flags and linear extents.
        data = {"block_devices": [dict({"name": "super", "size": str(part.SUPER),
                                        "alignment": str(part.ALIGN), "block_size": "4096"}, **device)],
                "groups": [{"name": "default"}] + [
                    {"name": "qti_dynamic_partitions_" + slot, "maximum_size": str(part.GROUP)}
                    for slot in "ab"]}
        text = ("Metadata version: 10.2\nMetadata size: 1072 bytes\nMetadata max size: 65536 bytes\n"
                "Metadata slot count: 3\nHeader flags: none\nPartition table:\n------------------------\n")
        for name, ranges in self.layout.items():
            text += (f"  Name: {name}\n  Group: qti_dynamic_partitions_{name[-1]}\n"
                     "  Attributes: readonly\n  Extents:\n")
            first = 0
            for offset, size in ranges:
                last = first + size // 512 - 1
                text += f"    {first} .. {last} linear super {offset // 512}\n"
                first = last + 1
            text += "------------------------\n"
        text += "Super partition layout:\nBlock device table:\n  First sector: 2048\n" + "  Flags: none\n" * 4
        if change:
            text = text.replace(*change, 1)
        with patch.object(part.subprocess, "run", side_effect=[
                SimpleNamespace(stdout=text), SimpleNamespace(stdout=json.dumps(data))]) as run:
            result = part.lp_layout(Path("packed.lp"), self.sizes)
            self.assertEqual(run.call_args.args[0], ["lpdump", "--json", Path("packed.lp")])
            return result

    def test_header_flags_only_disable_hashtrees_at_root(self):
        for name in (*part.META, *part.PHYSICAL, *part.LOGICAL):
            expected = 1 if name == "vbmeta" else 0
            self.assertEqual(part.header_flags(name), expected)
            image = SimpleNamespace(image_size=part.PHYSICAL.get(name, 4096))
            av = SimpleNamespace(lookup_algorithm_by_type=lambda _: (part.META.get(name, "NONE"),))
            for flags in {0, 1, 2, 3} - {expected}:
                header = SimpleNamespace(algorithm_type=0, flags=flags)
                with self.subTest(name=name, flags=flags), self.assertRaisesRegex(part.Invalid, "flags"):
                    part.inspect_image(av, Path(name + ".img"), image, {}, parsed=(None, header, [], b""))

    def test_full_audit_rejects_non_row_index(self):
        args = SimpleNamespace(avbtool=None, boot_only=False, release_spl=None, root_key_sha256="a" * 64,
                               system_key_sha256="b" * 64)
        with patch.object(part, "load_avbtool"):
            for index in (None, 0, 1691193599, 1796083200):
                args.system_rollback = index
                with self.subTest(index=index), self.assertRaisesRegex(part.Invalid, "S630601"):
                    part.audit(args)

    def test_release_spl_requires_separate_keys(self):
        self.assertEqual(part.release_index("2026-01-01", "a" * 64, "b" * 64), 1767225600)
        for key in (*part.DEVELOPMENT_KEYS, "a" * 64, "", "placeholder"):
            with self.assertRaisesRegex(part.Invalid, "release AVB keys"):
                part.release_index("2026-01-01", "a" * 64, key)
        for date in ("2023-08-05", "2026-01", "2026-01-32"):
            with self.assertRaises(ValueError):
                part.release_index(date, "a" * 64, "b" * 64)

    def test_compact_and_packed_metadata(self):
        geometry = b"g" * 4096
        metadata = b"m" * 65536
        raw = bytearray(4096) + 2 * geometry + 6 * metadata
        image = io.BytesIO(raw)
        image.image_size = part.SUPER
        self.assertEqual(part.take_metadata(image), geometry + metadata)
        for offset in (8192, 12288 + 5 * 65536):
            with self.subTest(offset=offset):
                changed = io.BytesIO(raw)
                changed.image_size = part.SUPER
                changed.seek(offset)
                changed.write(b"X")
                with self.assertRaisesRegex(part.Invalid, "copies"):
                    part.take_metadata(changed)

    def test_lpdump_incompatible_metadata(self):
        self.assertEqual(self.dump(), self.layout)
        for change in (("10.2", "11.0"), ("1072", "1096"), ("65536", "32768"), ("count: 3", "count: 2"),
                       ("readonly", "none"), ("linear super", "zero"), ("0 ..", "1 .."),
                       ("system_a", "system_b"), ("Flags: none", "Flags: slot-suffixed")):
            with self.subTest(change=change), self.assertRaises(part.Invalid):
                self.dump(change)
        with self.assertRaisesRegex(part.Invalid, "alignment"):
            self.dump(alignment="4096")
        # A liblp checksum or geometry rejection must stop before reading JSON.
        with patch.object(part.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "lpdump")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                part.lp_layout(Path("broken.lp"), self.sizes)
            self.assertTrue(run.call_args.kwargs["check"])
            run.assert_called_once()

    def test_empty_slot_and_split_extents(self):
        self.sizes["vendor_b"] = 0
        self.layout["vendor_b"] = []
        self.sizes["system_a"] += 4096
        self.layout["system_a"].append((10 * part.ALIGN, 4096))
        self.assertEqual(self.dump(), self.layout)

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
            self.sizes["vendor_a"] = 8192
            self.dump()
        del self.layout["product_b"]
        with self.assertRaisesRegex(part.Invalid, "partition set"):
            part.check_allocations(self.layout, self.sizes)

    def test_sparse_limits_and_output_size(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(part.subprocess, "run") as run:
            path, dest = Path(tmp) / "sparse.img", Path(tmp) / "raw.img"
            path.write_bytes(b"\x3a\xff\x26\xed")
            with self.assertRaisesRegex(part.Invalid, "truncated"):
                part.expand_image(path, dest, 4096)
            path.write_bytes(path.read_bytes() + bytes(8) + (4096).to_bytes(4, "little")
                             + (2).to_bytes(4, "little") + bytes(8))
            with self.assertRaisesRegex(part.Invalid, "oversized"):
                part.expand_image(path, dest, 4096)
            run.assert_not_called()
            run.side_effect = lambda *args, **kwargs: dest.write_bytes(bytes(4096))
            with self.assertRaisesRegex(part.Invalid, "expansion size"):
                part.expand_image(path, dest, 8192)

    def test_sparse_converter_failure_is_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "boot.img"
            image.write_bytes(bytes.fromhex("3aff26ed") + bytes(8) +
                              (4096).to_bytes(4, "little") + (1).to_bytes(4, "little") + bytes(8))
            with patch.object(part.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "simg2img")):
                with self.assertRaises(subprocess.CalledProcessError), part.opened_image(image):
                    self.fail("opened failed expansion")

    def inspect_logical(self, name, free, magic=0xEF53):
        # Keep the packed input distinct so only the expanded image has a superblock.
        raw = bytearray(4 * 4096)  # filesystem, hashtree, vbmeta, footer
        struct.pack_into("<I", raw, 1024, 100000)
        struct.pack_into("<I", raw, 1024 + 16, free)
        struct.pack_into("<H", raw, 1024 + 56, magic)
        image = io.BytesIO(raw)
        image.image_size = len(raw)
        footer = SimpleNamespace(version_major=1, version_minor=0, original_image_size=4096,
                                 vbmeta_size=896, vbmeta_offset=8192)
        desc = SimpleNamespace(partition_name=name, flags=0, encode=lambda: b"descriptor",
                               image_size=4096, root_digest=b"root", tree_size=4096, tree_offset=4096,
                               data_block_size=4096, hash_block_size=4096, dm_verity_version=1,
                               fec_num_roots=0, fec_offset=0, fec_size=0)
        header = SimpleNamespace(SIZE=256, authentication_data_block_size=0, auxiliary_data_block_size=640,
                                 algorithm_type=0, public_key_size=0, rollback_index=0,
                                 rollback_index_location=0, flags=0)
        av = SimpleNamespace(lookup_algorithm_by_type=lambda _: ("NONE",), AvbHashtreeDescriptor=SimpleNamespace,
                             AvbPropertyDescriptor=str, AvbKernelCmdlineDescriptor=bytes)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / (name + ".img")
            path.write_bytes(b"packed")
            return part.inspect_image(av, path, image, {}, parsed=(footer, header, [desc], bytes(896)))

    def test_reserved_ext4_inodes(self):
        for name, minimum in (("product", 2048), ("system_ext", 512), ("system", 512)):
            with self.subTest(name=name):
                result = self.inspect_logical(name, minimum)
                self.assertEqual(result["inodes_total"], 100000)
                self.assertEqual(result["inodes_free"], minimum)
                for free in (0, minimum - 1):
                    with self.assertRaisesRegex(part.Invalid, f"{name} has {free} free inodes"):
                        self.inspect_logical(name, free)
                with self.assertRaisesRegex(part.Invalid, "ext4 magic"):
                    self.inspect_logical(name, minimum, magic=0x53EF)
                with self.assertRaisesRegex(part.Invalid, "inode counts"):
                    self.inspect_logical(name, 100001)

    def test_vendor_skips_inode_check(self):
        result = self.inspect_logical("vendor", 0, magic=0)
        self.assertNotIn("inodes_total", result)
        self.assertNotIn("inodes_free", result)

    def test_footer_capacity_and_truncation(self):
        capacity = part.PHYSICAL["dtbo"]
        footer = SimpleNamespace(version_major=1, version_minor=0, original_image_size=4095,
                                 vbmeta_size=896, vbmeta_offset=4096)
        desc = SimpleNamespace(image_size=4095, hash_algorithm="sha256", digest=bytes(32))
        part.check_capacity("dtbo", capacity)
        part.check_footer("dtbo", capacity, footer, 896, desc)
        # A valid leaf must expose its header flags to the package verifier.
        desc.partition_name, desc.flags, desc.encode = "dtbo", 0, lambda: b"descriptor"
        header = SimpleNamespace(SIZE=256, authentication_data_block_size=0, auxiliary_data_block_size=640,
                                 algorithm_type=0, public_key_size=0, rollback_index=0,
                                 rollback_index_location=0, flags=0)
        av = SimpleNamespace(lookup_algorithm_by_type=lambda _: ("NONE",), AvbHashDescriptor=SimpleNamespace,
                             AvbPropertyDescriptor=str, AvbKernelCmdlineDescriptor=bytes)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dtbo.img"
            path.write_bytes(b"synthetic")
            image = SimpleNamespace(image_size=capacity, name=str(path))
            result = part.inspect_image(av, path, image, {}, parsed=(footer, header, [desc], bytes(896)))
            self.assertEqual(result["flags"], 0)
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
        header.signature_size = 0
        with self.assertRaisesRegex(part.Invalid, "missing signature"):
            part.check_signature(av, "vbmeta", header, raw, pin, 0)

    def test_final_images_are_used_to_build_super(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "target.zip"
            with zipfile.ZipFile(path, "w") as archive:
                for name in (*part.PHYSICAL, *part.LOGICAL, *part.META):
                    archive.writestr(f"IMAGES/{name}.img", name)
                archive.writestr("PREBUILT_IMAGES/dtbo.img", "resalted")

            def check(args):
                self.assertEqual((args.images / "dtbo.img").read_text(), "dtbo")
                return {}

            args = SimpleNamespace(target_files=path)
            with patch.object(part.subprocess, "run") as build, patch.object(part, "audit", check):
                result = part.audit_target(args)
            self.assertEqual(build.call_args.args[0][:2], ["build_super_image", path])
            self.assertEqual(result["target_files_sha256"], part.file_digest(path))
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("IMAGES/boot.img", "boot")
                archive.writestr("IMAGES/recovery.img", "recovery")
                archive.writestr("PREBUILT_IMAGES/dtbo.img", "dtbo")
            with self.assertRaisesRegex(part.Invalid, "missing IMAGES/dtbo"):
                part.audit_target(args)


if __name__ == "__main__":
    unittest.main()
