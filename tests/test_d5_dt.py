# SPDX-License-Identifier: Apache-2.0
"""Host-only synthetic DT checks. No stock image or build output is opened."""
import importlib.util
import json
from pathlib import Path
import struct
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SPEC = importlib.util.spec_from_file_location("verify", ROOT / "tools/d5/dt.py")
dt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dt)


def tiny(msm, board=0):
    text = b"qcom,msm-id\0qcom,board-id\0"
    props = struct.pack(">II", 1, 0)
    props += struct.pack(">IIIII", 3, 8, 0, msm, 0)
    props += struct.pack(">IIIII", 3, 8, text.index(b"qcom,board"), board, 0)
    props += struct.pack(">II", 2, 9)
    header = struct.pack(">10I", dt.FDT, 56 + len(props) + len(text), 56, 56 + len(props), 40,
                         17, 16, 0, len(text), len(props))
    return header + bytes(16) + props + text


def raw_table():
    data = [tiny(n) for n in range(32)]
    index = b"".join(struct.pack(">8I", len(b), 1056+i*len(b), 0, 0, 0, 0, 0, 0) for i, b in enumerate(data))
    return struct.pack(">8I", dt.TABLE, 1056+sum(map(len, data)), 32, 32, 32, 32, 4096, 0) + index + b"".join(data)


def swapped_table(raw):
    """Swap the first two blobs on a copy, keeping valid offsets and lengths."""
    blocks = dt.entries(raw)
    blocks[0], blocks[1] = blocks[1], blocks[0]
    changed = bytearray(raw)
    pos = 32 + len(blocks) * 32
    for i, blob in enumerate(blocks):
        struct.pack_into(">II", changed, 32 + i*32, len(blob), pos)
        changed[pos:pos+len(blob)] = blob
        pos += len(blob)
    return bytes(changed)


class Ordering(unittest.TestCase):
    def test_root_props(self):
        for name, code in dt.MSM.items():
            blob = tiny(code)
            pair = dict(name=name, bytes=len(blob), sha256=dt.digest(blob))
            output = dt.compare([blob], [pair], "dtb", {name: blob})
            self.assertEqual(output[0]["selectors"]["qcom,msm-id"], [code, 0])
            bad = tiny(code, 1)
            pair["sha256"] = dt.digest(bad)
            with self.assertRaisesRegex(ValueError, "unexpected selectors"):
                dt.compare([bad], [pair], "dtb", {name: bad})

    def test_fdt_bounds(self):
        blob = tiny(365)
        for bad in (b"", blob[:-1], b"\x00"*4+blob[4:], blob[:8]+b"\xff"*4+blob[12:]):
            with self.assertRaises(ValueError):
                dt.selectors(bad)

    def test_excludes_rtic(self):
        blob = b"".join(tiny(i) for i in range(15))
        self.assertEqual(len(dt.bases(blob)),15)
        with self.assertRaises(ValueError):
            dt.bases(blob + tiny(123))

    def test_bad_table_metadata(self):
        for offset in (0, 4, 12, 16, 24, 28, 32, 36, 40, 48):
            data = bytearray(raw_table())
            data[offset] ^= 1
            with self.assertRaises(ValueError):
                dt.entries(data)

    def test_reordered_valid_blobs(self):
        data = raw_table()
        original = dt.entries(data)
        inputs = {str(i):v for i,v in enumerate(original)}
        spec = [dict(name=n, sha256=dt.digest(b), bytes=len(b)) for n,b in inputs.items()]
        self.assertEqual(len(dt.compare(original,spec,"dtbo",inputs)),32)
        swapped = dt.entries(swapped_table(data))
        self.assertEqual(original[0],swapped[1])
        self.assertEqual(original[1],swapped[0])
        with self.assertRaisesRegex(ValueError, "order at entry 0"):
            dt.compare(swapped,spec,"dtbo",inputs)

    def test_unpinned_noncore_base(self):
        blob = tiny(123)
        pair = dict(name="apq8016-sbc")
        output = dt.compare([blob], [pair], "dtb", {"apq8016-sbc": blob})
        self.assertIsNone(output[0]["matches_row"])
        for code in dt.MSM.values():
            conflict = tiny(code)
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, "ambiguous ROW selector"):
                dt.compare([conflict], [pair], "dtb", {pair["name"]: conflict})
        self.assertEqual(output[0]["sha256"], dt.digest(blob))
        self.assertEqual(output[0]["bytes"], len(blob))
        self.assertEqual(output[0]["selectors"]["qcom,msm-id"], [123, 0])
        with self.assertRaisesRegex(ValueError, "order at entry 0"):
            dt.compare([blob], [dict(name="qcs410")], "dtb", {"qcs410": tiny(124)})
        for bad in (dict(name="qcs410", bytes=len(blob)),
                    dict(name="qcs410", sha256=dt.digest(blob))):
            with self.assertRaisesRegex(ValueError, "incomplete ROW pin"):
                dt.compare([blob], [bad], "dtb", {"qcs410": blob})
        with self.assertRaisesRegex(ValueError, "missing ROW pin"):
            dt.compare([blob], [dict(name="sm6150")], "dtb", {"sm6150": blob})

    def test_spec_keeps_core_row_pins_but_not_noncore_pins(self):
        spec = json.loads((ROOT / "tools/d5/s630601.json").read_text())
        self.assertNotIn("build_sources", spec)
        self.assertEqual(spec["core"], list(dt.MSM))
        self.assertEqual(len(spec["bases"]), 15)
        for base in spec["bases"]:
            if base["name"] in dt.MSM:
                self.assertEqual(set(base), {"name", "bytes", "sha256"})
            else:
                self.assertEqual(set(base), {"name"})
        self.assertEqual(len(spec["overlays"]), 32)
        for overlay in spec["overlays"]:
            self.assertEqual(set(overlay), {"name", "bytes", "sha256"})
        for key in ("row_py", "rtic_excluded", "table_sha256"):
            self.assertIn(key, spec)


if __name__=="__main__":
    unittest.main()
