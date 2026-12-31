# SPDX-License-Identifier: Apache-2.0
"""Check the J706F module load rule and its file label before building."""
from pathlib import Path
import importlib.util
import re
import unittest
import xml.etree.ElementTree as ET

DEVICE = Path(__file__).resolve().parents[1]
POLICY = DEVICE / "sepolicy/vendor"
WLAN_TYPE = "vendor_j706f_wlan_module"


def tool(name):
    spec = importlib.util.spec_from_file_location(name, DEVICE / "tools/d5" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wifi = tool("wifi")


class WifiPolicyTest(unittest.TestCase):
    def test_wlan_wake_attribution(self):
        path = DEVICE / "overlay/frameworks/base/core/res/res/xml/irq_device_map.xml"
        mapping = ET.parse(path).getroot()
        self.assertEqual(mapping.tag, "irq-device-map")
        wake = mapping.findall("./device[@name='WLAN_CE_2']")
        self.assertEqual(len(wake), 1)
        self.assertEqual([s.text for s in wake[0].findall("subsystem")], ["Wifi"])

    def test_wifi_board_config(self):
        board = (DEVICE / "BoardConfig.mk").read_text()
        self.assertEqual(board.count("BOARD_VENDOR_SEPOLICY_DIRS += $(DEVICE_PATH)/sepolicy/vendor"), 1)
        self.assertIn("include $(TARGET_KERNEL_SOURCE)/scripts/tb-j706f/lineage24/BoardConfigBpf.mk", board)
        wifi = (DEVICE / "configs/wifi/BoardConfigWifi.mk").read_text()
        self.assertIn('WIFI_DRIVER_MODULE_NAME := "wlan"', wifi)
        self.assertIn('WIFI_DRIVER_MODULE_PATH := "/vendor/lib/modules/wlan.ko"', wifi)

    def test_only_wlan_matches(self):
        patterns = []
        for line in (POLICY / "file_contexts").read_text().splitlines():
            if line.endswith(f"u:object_r:{WLAN_TYPE}:s0"):
                patterns.append(re.compile(line.split()[0]))
        self.assertEqual(len(patterns), 1)
        for root in ("/vendor", "/system/vendor"):
            self.assertIsNotNone(patterns[0].fullmatch(root + "/lib/modules/wlan.ko"))
            for wrong in ("wlan.ko.old", "wlanXko", "wlan", "sub/wlan.ko", "modules.dep",
                          "wil6210.ko", "wcd_core_dlkm.ko"):
                self.assertIsNone(patterns[0].fullmatch(root + "/lib/modules/" + wrong))

    def test_context_order_and_type_selectors(self):
        text = (POLICY / "file_contexts").read_text()
        wifi.check_label(text)
        wrong = "u:object_r:vendor_file:s0"
        for path in (r"/vendor/lib/modules/wlan\.ko",
                     r"/system/vendor/lib/modules/wlan\.ko"):
            with self.assertRaises(ValueError):
                wifi.check_label(text + f"{path} {wrong}\n")
            wifi.check_label(f"{path} {wrong}\n" + text)
        with self.assertRaises(ValueError):
            wifi.check_label(text + r"/vendor/lib/modules/.* " + wrong + "\n")
        wifi.check_label(text + r"/vendor/lib/modules/wlan\.ko -d " + wrong + "\n")
        with self.assertRaises(ValueError):
            wifi.check_label(text + r"/vendor/lib/modules/wlan\.ko -- " + wrong + "\n")
        line = r"/(vendor|system/vendor)/lib/modules/wlan\.ko"
        expected = f"u:object_r:{WLAN_TYPE}:s0"
        wifi.check_label(f"{line} -- {expected}\n")
        with self.assertRaisesRegex(ValueError, "only label"):
            wifi.check_label(f"/vendor/lib/modules/.* {expected}\n" + text)
        with self.assertRaises(ValueError):
            wifi.check_label(f"{line} -d {expected}\n")

    def test_module_permissions(self):
        rules = (POLICY / "hal_wifi_default_wlan.te").read_text()
        rules = [s.split("#", 1)[0].strip() for s in rules.splitlines()]
        self.assertCountEqual(filter(bool, rules), [
            f"type {WLAN_TYPE}, vendor_file_type, file_type;",
            f"allow hal_wifi_default {WLAN_TYPE}:file {{ getattr open read }};",
            f"allow hal_wifi_default {WLAN_TYPE}:system module_load;",
        ])
