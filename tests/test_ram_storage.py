# SPDX-License-Identifier: Apache-2.0
"""Offline tests for redirecting stock storage paths to volatile files."""

import hashlib
import importlib.util
from pathlib import Path
import unittest
from unittest import mock

MODULE_PATH = Path(__file__).resolve().parents[1] / "configs" / "wifi" / "ram_storage.py"
_spec = importlib.util.spec_from_file_location("ram_storage", MODULE_PATH)
ram_storage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ram_storage)

SOURCE_1 = b"/dev/block/platform/msm_sdcc.%d/by-name/%s"
SOURCE_2 = b"/dev/block/bootdevice/by-name/%s"
SOURCE_3 = b"/dev/block/bootdevice/by-name"
TARGET_1 = b"/dev/j706f-rmt/unused%d/%s"
TARGET_2 = b"/dev/j706f-rmt/%s"
TARGET_3 = b"/dev/j706f-rmt"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


class RamStorageRedirectTest(unittest.TestCase):
    def _payload(self):
        # Fabricated bytes only, with one NUL-terminated instance of each path.
        return b"HEAD" + SOURCE_1 + b"\0MID" + SOURCE_2 + b"\0MORE" + SOURCE_3 + b"\0TAIL"

    def _expected(self):
        return (
            b"HEAD"
            + TARGET_1.ljust(len(SOURCE_1) + 1, b"\0")
            + b"MID"
            + TARGET_2.ljust(len(SOURCE_2) + 1, b"\0")
            + b"MORE"
            + TARGET_3.ljust(len(SOURCE_3) + 1, b"\0")
            + b"TAIL"
        )

    def test_exact_retargeting_and_unchanged_length(self):
        data, expected = self._payload(), self._expected()
        with mock.patch.object(ram_storage, "ROW", _digest(data)), \
                mock.patch.object(ram_storage, "RESULT", _digest(expected)):
            result = ram_storage.redirect(data)
        self.assertEqual(result, expected)
        self.assertEqual(len(result), len(data))

    def test_unknown_input_rejected(self):
        data = b"fabricated unknown input\0"
        with mock.patch.object(ram_storage, "ROW", _digest(b"different payload")), \
                mock.patch.object(ram_storage, "RESULT", _digest(data)):
            with self.assertRaisesRegex(ValueError, "^Unknown remote storage executable$"):
                ram_storage.redirect(data)

    def test_ambiguous_source_rejected(self):
        for source in (SOURCE_1, SOURCE_2, SOURCE_3):
            with self.subTest(source=source):
                data = self._payload() + source + b"\0"
                with mock.patch.object(ram_storage, "ROW", _digest(data)), \
                        mock.patch.object(ram_storage, "RESULT", _digest(b"unused")):
                    with self.assertRaisesRegex(
                            ValueError, "^Missing or ambiguous device path$"):
                        ram_storage.redirect(data)

    def test_pinned_output_failure(self):
        data = self._payload()
        transformed = self._expected()
        bad_pin = _digest(transformed + b"mismatch")
        self.assertNotEqual(bad_pin, _digest(transformed))
        with mock.patch.object(ram_storage, "ROW", _digest(data)), \
                mock.patch.object(ram_storage, "RESULT", bad_pin):
            with self.assertRaisesRegex(ValueError, "^Bad remote storage redirect$"):
                ram_storage.redirect(data)


if __name__ == "__main__":
    unittest.main()
