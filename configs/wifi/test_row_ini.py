# SPDX-License-Identifier: Apache-2.0
"""Synthetic offline tests for the ROW WLAN configuration filter."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from row_ini import sanitize, tune_power_save


class RowIniTest(unittest.TestCase):
    keys = [f"Intf{i}MacAddress".encode("ascii") for i in range(4)]
    control = b"gEnableMacAddrSpoof=1"
    rows = [k + b"=placeholder" for k in keys]

    def test_preserves_unrelated_bytes_and_line_endings(self):
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                header = [b"# ROW test", b"  ", b"gOther=1 # note"]
                tail = [self.control, b"END"]
                data = newline.join(header + self.rows + tail)
                self.assertEqual(sanitize(data), newline.join(header + tail))

    def test_invalid_assignment_sets(self):
        for rows in [
            self.rows[:-1],
            self.rows + self.rows[:1],
            self.rows[1:] + [self.keys[0] + b"=  # empty"],
            self.rows + [b"Intf4MacAddress=extra"],
            self.rows + [b"mac_addr=extra"],
            self.rows + [b"invalid\0field"],
        ]:
            with self.assertRaises(ValueError):
                sanitize(b"\n".join(rows + [self.control]))

    def test_power_settings_precede_end_without_duplicates(self):
        for nl in (b"\n", b"\r\n"):
            before = [b"# gEnableWoW=0", self.control, b"gEnableGreenAp=0 # AP"]
            after = [b"END", b"", b"# footer"]
            clean = sanitize(nl.join(self.rows + before + after))
            expected = before[:2] + [
                b"gEnableGreenAp=1 # AP", b"gEnableModulatedDTIM=3",
                b"enable_mod_dtim_on_system_suspend=1", b"gEnableWoW=3",
                b"gActiveModeOffload=1",
            ] + after
            self.assertEqual(tune_power_save(clean), nl.join(expected))

    def test_rejects_ambiguous_power_save_layout(self):
        green = b"gEnableGreenAp=0\n"
        for data in (green, b"END", b"END\n" + green, green * 2 + b"END",
                     green + b"END\nEND", b"gEnableGreenAp=1\nEND",
                     green + b"  gEnableWoW = 0\nEND"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                tune_power_save(data)

    def test_requires_one_control(self):
        for control in ([], [self.control] * 2, [b"gEnableMacAddrSpoof="]):
            with self.assertRaises(ValueError):
                sanitize(b"\n".join(self.rows + control))

    def test_rejects_residual_literals_without_echoing_input(self):
        # Generated solely in memory. No real device value or dump is used.
        text = bytes(range(6)).hex().encode("ascii")
        for sep, width in ((b"", 2), (b":", 2), (b"-", 2), (b".", 4)):
            candidate = sep.join(text[i:i + width] for i in range(0, len(text), width))
            for prefix in (b"# comment ", b"unknown="):
                data = b"\n".join(self.rows + [self.control, prefix + candidate])
                with self.assertRaisesRegex(ValueError, "^Residual address in ROW WLAN configuration$"):
                    sanitize(data)


if __name__ == "__main__":
    unittest.main()
