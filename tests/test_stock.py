# SPDX-License-Identifier: Apache-2.0
"""Offline tests for the S630601 reference files."""

import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "stock", Path(__file__).resolve().parents[1] / "tools/d5/stock.py")
stock = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stock)


class StockTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "stock.zip"
        self.archive.write_bytes(b"archive")
        self.pins = {name: hashlib.sha256(name.encode()).hexdigest() for name in stock.IMAGES}
        for name in self.pins:
            (self.root / name).write_text(name)
        self.enterContext(patch.object(stock, "ARCHIVE", hashlib.sha256(b"archive").hexdigest()))
        self.enterContext(patch.object(stock, "IMAGES", self.pins))

    def test_scope(self):
        self.assertEqual(stock.verify(self.archive)["images_checked"], 0)
        report = stock.verify(self.archive, self.root)
        self.assertEqual(report["images_checked"], 9)
        self.assertFalse(report["device_checked"])
        self.assertFalse(report["relock_verified"])

    def test_reject_mixed_build(self):
        (self.root / "recovery.img").write_bytes(b"custom recovery")
        with self.assertRaisesRegex(ValueError, "recovery.img"):
            stock.verify(self.archive, self.root)
        self.archive.write_bytes(b"other release")
        with self.assertRaisesRegex(ValueError, "stock.zip"):
            stock.verify(self.archive)

    def test_missing_or_linked_file(self):
        boot = self.root / "boot.img"
        boot.unlink()
        with self.assertRaises(FileNotFoundError):
            stock.verify(self.archive, self.root)
        boot.symlink_to(self.archive)
        with self.assertRaisesRegex(ValueError, "regular file"):
            stock.verify(self.archive, self.root)
