# SPDX-License-Identifier: Apache-2.0
"""Synthetic checks for the ROW vendor module verifier."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "configs/kernel"))
import verify_modules as modules


class RomModulesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_autoload_contract_and_rule_order(self):
        order = modules.audio_load_rule()
        self.assertEqual(len(order), 32)
        self.assertEqual(order[:2], ["cirrus_wm_adsp", "cirrus_cs35l41"])
        self.assertNotIn("wlan", order)
        device = self.root / "configs/kernel"
        (self.root / "configs/audio").mkdir(parents=True)
        rule = " \\\n    ".join(
            [order[0] + ".ko " + order[1] + ".ko"] +
            [" ".join(x + ".ko" for x in order[i:i + 6])
             for i in range(2, len(order), 6)])
        (self.root / "configs/audio/BoardConfigAudio.mk").write_text(
            "# comment\nBOARD_VENDOR_KERNEL_MODULES_LOAD := " + rule + "\n")
        modules_dir = self.root / "modules"
        modules_dir.mkdir()
        (modules_dir / "modules.load").write_text(
            "\n".join(order) + "\n")
        audio = set(order)
        with patch.object(modules, "HERE", device):
            self.assertEqual(
                modules.check_load(modules_dir, "m", audio, order),
                order)
            (modules_dir / "modules.load").write_text("wlan\n")
            with self.assertRaises(ValueError):
                modules.check_load(modules_dir, "m", audio, order)
            (self.root / "configs/audio/BoardConfigAudio.mk").write_text(
                "BOARD_VENDOR_KERNEL_MODULES_LOAD := " +
                " ".join(x + ".ko" for x in reversed(order)) + "\n")
            with self.assertRaisesRegex(ValueError, "order"):
                modules.check_load(
                    modules_dir, "m", audio, order)

    def test_lto_owners_and_metadata_indexes(self):
        self.assertEqual(modules.module_owner("drivers/char/rdbg.lto"),
                         "drivers/char/rdbg")
        self.assertEqual(modules.module_owner("net/bridge/br_netfilter.ko"),
                         "net/bridge/br_netfilter")
        directory = self.root / "modules"
        directory.mkdir()
        (directory / "modules.alias").write_text(
            "# header\nalias test cirrus_cs35l41\n")
        (directory / "modules.softdep").write_text(
            "# header\nsoftdep cirrus_cs35l41 pre: cirrus_wm_adsp\n")
        modules.check_indexes(directory, {
            "modules.alias": ["alias test cirrus_cs35l41"],
            "modules.softdep": ["softdep cirrus_cs35l41 pre: cirrus_wm_adsp"],
        })
        (directory / "modules.alias").write_text(
            "alias stale cirrus_cs35l41\n")
        with self.assertRaisesRegex(ValueError, "Stale modules.alias"):
            modules.check_indexes(directory, {
                "modules.alias": ["alias test cirrus_cs35l41"]})

    def test_embedded_certificate_and_cms_policy(self):
        cert_pem = self.root / "cert.pem"
        key_pem = self.root / "key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", str(key_pem), "-out", str(cert_pem), "-days", "1",
             "-subj", "/CN=module-test"], check=True, capture_output=True)
        der = subprocess.check_output(
            ["openssl", "x509", "-in", str(cert_pem), "-outform", "DER"])
        obj = self.root / "obj"
        (obj / "certs").mkdir(parents=True)
        (obj / "arch/arm64/boot").mkdir(parents=True)
        (obj / "certs/signing_key.x509").write_bytes(der)
        (obj / "arch/arm64/boot/Image").write_bytes(b"ARM\x64" + der)
        tmp = self.root / "tmp"
        tmp.mkdir()
        pem, digest = modules.public_certificate(obj, tmp)
        self.assertEqual(digest, sha256(der).hexdigest())
        content = b"module-payload"
        (self.root / "content").write_bytes(content)
        for digest_name in ("sha512", "sha256"):
            subprocess.run(
                ["openssl", "cms", "-sign", "-binary",
                 "-in", str(self.root / "content"), "-signer", str(cert_pem),
                 "-inkey", str(key_pem), "-outform", "DER", "-md", digest_name,
                 "-nosmimecap", "-noattr", "-out", str(self.root / "sig.der")],
                check=True, capture_output=True)
            signature = (self.root / "sig.der").read_bytes()
            self.assertEqual(
                modules.signature_ok(pem, content, signature),
                digest_name == "sha512")
            if digest_name == "sha512":
                good = signature
        self.assertFalse(modules.signature_ok(
            pem, b"X" + content[1:], good))
        (obj / "arch/arm64/boot/Image").write_bytes(b"ARM\x64")
        with self.assertRaisesRegex(ValueError, "absent from Image"):
            modules.public_certificate(obj, tmp)


if __name__ == "__main__":
    unittest.main()
