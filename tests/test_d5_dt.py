# SPDX-License-Identifier: Apache-2.0
"""Host-only synthetic DT checks. No stock image or build output is opened."""
import importlib.util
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
        swapped = dt.entries(dt.swapped_table(data))
        self.assertEqual(original[0],swapped[1])
        self.assertEqual(original[1],swapped[0])
        with self.assertRaisesRegex(ValueError, "order at entry 0"):
            dt.compare(swapped,spec,"dtbo",inputs)


if __name__=="__main__":
    unittest.main()
