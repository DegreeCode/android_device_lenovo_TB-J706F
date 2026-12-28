# SPDX-License-Identifier: Apache-2.0
"""Separate native Connectivity checks from installed APEX verification."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "j706f_connectivity", Path(__file__).resolve().parents[1] / "tools/d5/verify_connectivity.py")
c = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(c)


class ConnectivityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.product = self.out / "target/product/J706F"
        self.system = self.product / "system"
        self.root = self.product / "apex" / c.APEX
        self.loader = self.root / "bin/netbpfload"
        for name, tokens in c.CLIENTS.items():
            elf = self.root / name
            elf.parent.mkdir(parents=True)
            elf.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\0" + b"\0".join(tokens))

    def test_native_client_abi_and_checks(self):
        c.check_clients(self.root)
        raw = self.loader.read_bytes()
        for bad in (raw[:18] + b"\x3e\0" + raw[20:], raw[:-4], raw[1:]):
            with self.subTest(header=bad[:20]), self.assertRaises(ValueError):
                self.loader.write_bytes(bad)
                c.check_clients(self.root)

    def test_no_linked_loader(self):
        target = self.loader.rename(self.out / "outside")
        self.loader.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "linked"):
            c.check_clients(self.root)

    def test_staging_cannot_replace_installed_package(self):
        with patch.object(c, "payload") as inspect:
            c.verify(self.out, True)
            inspect.assert_called_once_with(self.root, self.system, False)
            with self.assertRaisesRegex(ValueError, "one installed"):
                c.verify(self.out, False)
            inspect.assert_called_once()

    def test_ambiguous_and_mismatched_packages(self):
        folder = self.system / "apex"
        folder.mkdir(parents=True)
        for suffix in (".apex", ".capex"):
            (folder / (c.APEX + suffix)).write_bytes(b"package")
        with self.assertRaisesRegex(ValueError, "one installed"):
            c.verify(self.out, False)
        (folder / (c.APEX + ".apex")).unlink()
        with self.assertRaisesRegex(ValueError, "differs"):
            c.verify(self.out, False)
