# SPDX-License-Identifier: Apache-2.0
"""Exercise the ROW edits with synthetic data at S630601 file offsets."""
import hashlib
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

TREE = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(TREE), *sys.path]):
    from configs.peripherals import row_elf
    from configs.power import hvdcp_storage


def digest(data):
    return hashlib.sha256(data).hexdigest()


class RowFixups(unittest.TestCase):
    def test_pins(self):
        lines = (TREE / "row-files.sha256").read_text().splitlines()
        pins = {name: sha for sha, name in (line.split() for line in lines)}
        self.assertEqual(row_elf.GOODIX, pins["vendor/lib64/libgoodixhwfingerprint.so"])
        self.assertEqual(row_elf.DMS, pins["vendor/lib64/libdlbdsservice.so"])
        self.assertEqual(row_elf.FINGERPRINT_HAL, pins["vendor/lib64/hw/fingerprint.default.so"])
        self.assertEqual(row_elf.WIDEVINE, pins["vendor/lib64/libwvhidl.so"])
        self.assertEqual(row_elf.BOKEH, pins["vendor/lib64/libBokeh.so"])
        self.assertEqual(row_elf.FNVFB, pins["vendor/lib64/libFNVfbEngineHAL.so"])
        self.assertEqual(hvdcp_storage.ROW, pins["vendor/bin/hvdcp_opti"])
        self.assertEqual(row_elf.GOODIX_RESULT,
                         "279422151bd4a310fcc37e3db8fc8c8fd960eec7bce444b383ccd95e54b80e66")
        self.assertEqual(row_elf.FINGERPRINT_HAL_RESULT,
                         "ede573a191fd08e83a7ba6d9f0fe291a6a67001f24739a474f078af0a9536efe")
        self.assertEqual(row_elf.WIDEVINE_RESULT,
                         "693779f0f819456c8c023ce2d844a40b839c12ba926be4201234f6b253a25f25")
        self.assertEqual(row_elf.BOKEH_RESULT,
                         "62148cdd582c7030d859518ad55d5ac800b9ffe8563fe936c8cf437fa758dbf0")
        self.assertEqual(row_elf.FNVFB_RESULT,
                         "ad72a7a740f5da9f0c1733fd3553560c79432bd96672267c73ef775aec6c04e2")
        self.assertEqual(hvdcp_storage.RESULT,
                         "42585b8a59b55cfd3883eb29f8564296caae96b2e2ba311537c7c536c9896909")

    def check_edit(self, module, transform, raw_pin, output_pin, raw, expected):
        self.assertEqual(len(raw), len(expected))
        with patch.object(module, output_pin, digest(expected)):
            with self.assertRaises(ValueError):
                transform(raw)
        with patch.object(module, raw_pin, digest(raw)):
            with self.assertRaises(ValueError):
                transform(raw)
            with patch.object(module, output_pin, digest(expected)):
                self.assertEqual(transform(raw), expected)
                with self.assertRaises(ValueError):
                    transform(expected)

    def test_goodix_compacts_dynamic_table_without_rewriting_strings(self):
        def table(values):
            return b"".join(struct.pack("<QQ", *pair) for pair in values)

        data = bytearray(0x47900)
        for index, name in [(0x5418, b"libhwbinder.so"),
                            (0x5447, b"libvendor.goodix.hardware.biometrics.fingerprint@2.1.so")]:
            pos = 0x3F10 + index
            data[pos:pos + len(name)] = name
        entries = [(1, index) for index in (0x5418, 0x5427, 0x5433, 0x5447)]
        entries.extend((i, i * 16) for i in range(5, 32))
        data[0x476A8:0x47898] = table(entries)
        data[-4:] = b"tail"
        expected = entries[1:3] + [(1, 0x544A)] + entries[4:] + [(0, 0)]
        self.check_edit(row_elf, row_elf.fix_goodix, "GOODIX", "GOODIX_RESULT", bytes(data),
                        bytes(data[:0x476A8]) + table(expected) + data[0x47898:])
        for pos in (0x476A8, 0x476D8, 0x47898):
            bad = data.copy()
            bad[pos] ^= 1
            with patch.object(row_elf, "GOODIX", digest(bad)), self.assertRaisesRegex(ValueError, "DT_"):
                row_elf.fix_goodix(bytes(bad))

    def test_dms_replaces_only_direct_foundation_dependency(self):
        data = bytearray(0x68A60)
        old = b"libstagefright_foundation.so"
        new = b"libstagefright_dms_legacy.so"
        data[0x1744E:0x1744E + len(old)] = old
        data[0x21000:0x21000 + len(old)] = old
        struct.pack_into("<QQ", data, 0x68A40, 1, 0x1744E - 0x7FE4)
        self.check_edit(row_elf, row_elf.fix_dms, "DMS", "DMS_RESULT",
                        bytes(data), bytes(data).replace(old, new, 1))
        for pos in (0x1744E, 0x68A40, 0x68A48):
            bad = data.copy()
            bad[pos] ^= 1
            with patch.object(row_elf, "DMS", digest(bad)), self.assertRaisesRegex(ValueError, "DT_NEEDED"):
                row_elf.fix_dms(bytes(bad))

    def test_widevine_replaces_only_direct_dependency(self):
        data = bytearray(0x1B6400)
        old = b"android.hidl.memory@1.0.so"
        data[0x65524:0x65524 + len(old)] = old
        data[-len(old):] = old
        struct.pack_into("<QQ", data, 0x1B6300, 1, 0x46D68)
        self.check_edit(row_elf, row_elf.fix_widevine, "WIDEVINE", "WIDEVINE_RESULT",
                        bytes(data), bytes(data).replace(old, b"libcrypto_j706f_wv_shim.so", 1))
        data[0x1B6300] = 2
        with patch.object(row_elf, "WIDEVINE", digest(data)), self.assertRaisesRegex(ValueError, "DT_NEEDED"):
            row_elf.fix_widevine(bytes(data))

    def test_hvdcp_unique_path_and_padding(self):
        old = b"/mnt/vendor/persist/hvdcp_opti/soh_info.txt\0"
        new = b"/data/vendor/hvdcp_opti/soh_info.txt" + bytes(8)
        start = bytes(0x611F)
        raw = start + old + b"tail"
        self.check_edit(hvdcp_storage, hvdcp_storage.redirect, "ROW", "RESULT",
                        raw, start + new + b"tail")
        for bad in (raw + old, raw[1:], start + old[:-1] + b"x"):
            with patch.object(hvdcp_storage, "ROW", digest(bad)), self.assertRaisesRegex(ValueError, "path"):
                hvdcp_storage.redirect(bad)

    def test_fingerprint_hal_fixes_soname_in_place(self):
        data = bytearray(0x1E00)
        name = b"libfingerprint.default.so"
        data[0x5D8 + 0x1E7:0x5D8 + 0x1E7 + len(name)] = name
        struct.pack_into("<QQ", data, 0x1DA0, 14, 0x1E7)
        expected = bytearray(data)
        struct.pack_into("<QQ", expected, 0x1DA0, 14, 0x1EA)
        self.check_edit(row_elf, row_elf.fix_fingerprint_hal, "FINGERPRINT_HAL",
                        "FINGERPRINT_HAL_RESULT", bytes(data), bytes(expected))

    def test_bokeh_and_fnvfb_clear_nativewindow_versions(self):
        for fn, raw_pin, out_pin, dynsym, dynstr, versym, old_ver, symbols in (
            (row_elf.fix_bokeh, "BOKEH", "BOKEH_RESULT", 0x330, 0x191C, 0x1668, 4, (
                (39, b"AHardwareBuffer_lockPlanes"), (40, b"AHardwareBuffer_unlock"),
                (88, b"AHardwareBuffer_allocate"), (89, b"AHardwareBuffer_describe"),
                (90, b"AHardwareBuffer_lock"), (91, b"AHardwareBuffer_release"),
            )),
            (row_elf.fix_fnvfb, "FNVFB", "FNVFB_RESULT", 0xED8, 0x4640, 0x6EF8, 5, (
                (30, b"AHardwareBuffer_unlock"), (49, b"AHardwareBuffer_describe"),
                (130, b"AHardwareBuffer_lock"), (165, b"AHardwareBuffer_release"),
                (174, b"AHardwareBuffer_allocate"),
            )),
        ):
            data = bytearray(0x7400)
            cursor = 16
            for idx, sym in symbols:
                struct.pack_into("<I", data, dynsym + idx * 24, cursor)
                data[dynstr + cursor:dynstr + cursor + len(sym)] = sym
                cursor += len(sym) + 1
                struct.pack_into("<H", data, versym + idx * 2, old_ver)
            expected = bytearray(data)
            for idx, _ in symbols:
                struct.pack_into("<H", expected, versym + idx * 2, 1)
            self.check_edit(row_elf, fn, raw_pin, out_pin, bytes(data), bytes(expected))
