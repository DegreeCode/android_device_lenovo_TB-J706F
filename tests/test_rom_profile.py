# SPDX-License-Identifier: Apache-2.0
"""Product selection and boot payload tests with no Android build or device."""
import gzip
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

DEVICE = Path(__file__).resolve().parents[1]


class RomProfile(unittest.TestCase):
    def test_non_gki_defaults(self):
        board = (DEVICE / "configs/kernel/BoardConfigKernel.mk").read_text().splitlines()
        self.assertEqual(board.count("TARGET_KERNEL_MIXED_MODE := false"), 1)
        product = (DEVICE / "device.mk").read_text().splitlines()
        self.assertEqual(product.count("PRODUCT_ENABLE_UFFD_GC := true"), 1)

    def test_module_loader_before_board_config(self):
        # Android evaluates product packages before reading BoardConfig.
        script = f"""
include {DEVICE}/configs/audio/audio.mk
all:
	@echo $(PRODUCT_PACKAGES)
	@echo $(PRODUCT_COPY_FILES)
"""
        proc = subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-"],
                              input=script, capture_output=True, text=True, check=True)
        packages, files = proc.stdout.splitlines()
        self.assertIn("toolbox_vendor", packages.split())
        self.assertEqual(files.count("/etc/init/init.j706f-audio-modules.rc"), 1)

    def test_module_startup(self):
        script = f"""
DEVICE_PATH := {DEVICE}
include $(DEVICE_PATH)/configs/wifi/BoardConfigWifi.mk
include $(DEVICE_PATH)/configs/audio/BoardConfigAudio.mk
all:
	@echo $(WIFI_DRIVER_MODULE_PATH)
	@echo $(BOARD_VENDOR_KERNEL_MODULES_LOAD)
"""
        proc = subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-"],
                              input=script, capture_output=True, text=True, check=True)
        wlan, names = proc.stdout.splitlines()
        self.assertEqual(wlan, "/vendor/lib/modules/wlan.ko")
        modules = names.split()
        self.assertEqual(len(modules), 32)
        self.assertEqual(len(set(modules)), 32)
        self.assertEqual(modules[:2], ["cirrus_wm_adsp.ko", "cirrus_cs35l41.ko"])
        self.assertEqual(modules[-1], "machine_dlkm.ko")
        self.assertNotIn("wlan.ko", modules)
        self.assertNotIn("mmc_test.ko", modules)

    def test_packaging_preserves_kbuild_and_last_good_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image, output = root / "Image.gz", root / "boot/Image.gz"
            image.write_bytes(gzip.compress(b"raw kernel"))
            (root / "phase4.py").write_text(
                "def package_image(boot, dest):\n"
                "    dest.write_bytes((boot / 'Image.gz').read_bytes())\n"
                "    if (boot / 'fail').exists(): raise ValueError('invalid')\n")
            cmd = [sys.executable, "-IB", DEVICE / "configs/kernel/package_image.py", root, image]
            subprocess.run([*cmd, output], check=True)
            self.assertEqual(output.read_bytes(), image.read_bytes())
            original = output.read_bytes()
            image.write_bytes(b"bad")
            (root / "fail").touch()
            for path in (output, image):
                result = subprocess.run([*cmd, path], capture_output=True)
                self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(image.read_bytes(), b"bad")
