# SPDX-License-Identifier: Apache-2.0
"""Product selection and boot payload tests with no Android build or device."""
import gzip
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

DEVICE = Path(__file__).resolve().parents[1]


def make(script):
    return subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-"],
                          input=script, capture_output=True, text=True, check=True).stdout


class RomProfile(unittest.TestCase):
    def test_module_loader_before_board_config(self):
        # Android evaluates product packages before reading BoardConfig.
        packages, files = make(f"""
include {DEVICE}/configs/audio/audio.mk
all:
\t@echo $(PRODUCT_PACKAGES)
\t@echo $(PRODUCT_COPY_FILES)
""").splitlines()
        self.assertIn("toolbox_vendor", packages.split())
        self.assertEqual(files.count("/etc/init/init.j706f-audio-modules.rc"), 1)

    def test_module_startup(self):
        wlan, names = make(f"""
DEVICE_PATH := {DEVICE}
include $(DEVICE_PATH)/configs/wifi/BoardConfigWifi.mk
include $(DEVICE_PATH)/configs/audio/BoardConfigAudio.mk
all:
\t@echo $(WIFI_DRIVER_MODULE_PATH)
\t@echo $(BOARD_VENDOR_KERNEL_MODULES_LOAD)
""").splitlines()
        self.assertEqual(wlan, "/vendor/lib/modules/wlan.ko")
        modules = names.split()
        self.assertEqual(len(modules), 32)
        self.assertEqual(len(set(modules)), 32)
        self.assertEqual(modules[:2], ["cirrus_wm_adsp.ko", "cirrus_cs35l41.ko"])
        self.assertEqual(modules[-1], "machine_dlkm.ko")
        self.assertFalse({"wlan.ko", "mmc_test.ko"} & set(modules))

    def test_packaging_preserves_kbuild_and_last_good_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image, output = root / "Image.gz", root / "boot/Image.gz"
            image.write_bytes(gzip.compress(b"raw kernel"))
            (root / "phase4.py").write_text(
                "def package_image(boot, dest):\n    dest.write_bytes((boot / 'Image.gz').read_bytes())\n"
                "    if (boot / 'fail').exists(): raise ValueError('invalid')\n")
            cmd = [sys.executable, "-IB", DEVICE / "configs/kernel/package_image.py", root, image]
            subprocess.run([*cmd, output], check=True)
            self.assertEqual(output.read_bytes(), image.read_bytes())
            original = output.read_bytes()
            image.write_bytes(b"bad")
            (root / "fail").touch()
            for path in (output, image):
                self.assertNotEqual(subprocess.run([*cmd, path], capture_output=True).returncode, 0)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(image.read_bytes(), b"bad")
