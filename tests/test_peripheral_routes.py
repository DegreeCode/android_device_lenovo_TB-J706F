# SPDX-License-Identifier: Apache-2.0
"""Cross-check the device-side contracts used by the S630601 peripheral services."""
from pathlib import Path
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PERIPHERALS = ROOT / "configs/peripherals"
PINS = {line.split()[1] for line in (ROOT / "row-files.sha256").read_text().splitlines()}


def commands(name):
    return [row.split() for line in name.read_text().splitlines()
            if (row := line.partition("#")[0].strip())]


def make_values(name, variable):
    # Let make evaluate assignments, substitutions and continuation lines.
    script = f"""TARGET_COPY_OUT_VENDOR := vendor
include {name}
all:
\t@printf '%s\\n' '$({variable})'
"""
    return subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-"],
                          input=script, text=True, capture_output=True, check=True).stdout.split()


class PeripheralRoutes(unittest.TestCase):
    def test_gadget_and_port_have_separate_owners(self):
        product = make_values(PERIPHERALS / "peripherals.mk", "PRODUCT_PACKAGES")
        properties = make_values(PERIPHERALS / "peripherals.mk", "PRODUCT_VENDOR_PROPERTIES")
        udc, = re.findall(r"androidboot\.usbcontroller=(\S+)", (ROOT / "BoardConfig.mk").read_text())
        self.assertIn("vendor.usb.controller=" + udc, properties)
        usb_providers = {name for name in product if name.startswith("android.hardware.usb")}
        self.assertEqual(usb_providers, {"android.hardware.usb.gadget-service.qti",
                                         "android.hardware.usb@1.3-service.dual_role_usb"})
        actions = commands(PERIPHERALS / "init.j706f.usb.rc")
        self.assertEqual([row for row in actions if row[0] == "setprop"],
                         [["setprop", "sys.usb.configfs", "2"]])
        self.assertFalse(any(row[0] in ("start", "symlink") or
                             (row[0] == "write" and row[1].endswith("/UDC")) for row in actions))

    def test_android_feature_xml_copies(self):
        paths = make_values(PERIPHERALS / "peripherals.mk", "PRODUCT_COPY_FILES")
        for feature in ("usb.accessory", "usb.host", "bluetooth", "bluetooth_le"):
            name = f"android.hardware.{feature}.xml"
            self.assertEqual(paths.count(f"frameworks/native/data/etc/{name}:vendor/etc/permissions/{name}"), 1)

    def test_ffs_mounts_match_instances(self):
        rows = commands(PERIPHERALS / "init.j706f.usb.rc")
        endpoints = [row for row in rows if row[:2] == ["mount", "functionfs"]]
        self.assertCountEqual([row[2] for row in endpoints], ["adb", "mtp", "ptp"])
        for mount in endpoints:
            _, _, name, path, parameters = mount
            with self.subTest(function=name):
                self.assertEqual(path, "/dev/usb-ffs/" + name)
                dirs = {r[1] for r in rows[:rows.index(mount)] if r[0] == "mkdir"}
                self.assertIn(path, dirs)
                self.assertIn("/config/usb_gadget/g1/functions/ffs." + name, dirs)
                opts = dict(opt.split("=") for opt in parameters.split(","))
                self.assertEqual(opts["uid"], "2000" if name == "adb" else "1024")
                self.assertEqual(int(opts["fmode"], 8) & 0o007, 0)

    def test_bluetooth_transport_and_providers(self):
        platform = (ROOT / "BoardConfig.mk").read_text()
        self.assertIn("configs/peripherals/bluetooth.xml", platform)
        names = set()
        bluetooth_versions = []
        for hal in ET.parse(PERIPHERALS / "bluetooth.xml").findall("hal"):
            name = hal.findtext("name")
            version, interface = hal.findtext("fqname").split("::")
            self.assertTrue(interface.endswith("/default"))
            self.assertEqual(hal.findtext("transport"), "hwbinder")
            suffix = "-impl-qti.so" if name == "android.hardware.bluetooth" else "-impl.so"
            self.assertIn("vendor/lib64/hw/" + name + version + suffix, PINS)
            if name == "android.hardware.bluetooth":
                bluetooth_versions.append(version)
            names.add(name)
        version, = bluetooth_versions
        self.assertIn(f"vendor/bin/hw/android.hardware.bluetooth{version}-service-qti", PINS)
        self.assertIn(f"vendor/etc/init/android.hardware.bluetooth{version}-service-qti.rc", PINS)
        self.assertTrue({"android.hardware.bluetooth", "vendor.qti.hardware.bluetooth_sar",
                         "vendor.qti.hardware.btconfigstore", "vendor.qti.hardware.fm",
                         "com.dsi.ant"} <= names)
        audio = ROOT / "configs/audio/audio.mk"
        packages = make_values(audio, "PRODUCT_PACKAGES")
        policy = ET.parse(ROOT / "configs/audio/audio_policy_configuration.xml")
        self.assertIn("audio.bluetooth.default", packages)
        self.assertIn("android.hardware.bluetooth.audio-impl", packages)
        includes = [x.get("href") for x in policy.findall("./modules/{http://www.w3.org/2001/XInclude}include")]
        bt, = [path for path in includes if path.startswith("bluetooth_")]
        self.assertIn("vendor/etc/" + bt, [e.split(":")[1] for e in make_values(audio, "PRODUCT_COPY_FILES")])

    def test_board_nodes_and_wifi_owner(self):
        nodes = {r[0]: r[1:] for r in commands(ROOT / "rootdir/etc/ueventd.rc")}
        for node in ("/dev/ttyHS0", "/dev/btpower"):
            self.assertEqual(nodes[node][:2], ["0660", "bluetooth"])
        self.assertNotIn("/dev/subsys_modem", nodes)
        rows = commands(ROOT / "configs/wifi/init.J706F.wifi.rc")
        index, daemon = next((i, row) for i, row in enumerate(rows)
                             if row[0] == "service" and row[2].endswith("/cnss-daemon"))
        self.assertIn(daemon[2].lstrip("/"), PINS)
        directives = []
        for row in rows[index + 1:]:
            if row[0] in ("service", "on", "import"):
                break
            directives.append(row)
        self.assertIn(["class", "main"], directives)
        self.assertIn(["user", "system"], directives)
        self.assertIn(["disabled"], directives)
        self.assertEqual(nodes["/dev/wlan"], ["0660", "wifi", "wifi"])
        self.assertEqual(make_values(ROOT / "configs/wifi/BoardConfigWifi.mk",
                                     "WIFI_DRIVER_STATE_CTRL_PARAM"), ['"/dev/wlan"'])
        combinations = make_values(ROOT / "configs/wifi/BoardConfigWifi.mk",
                                   "WIFI_HAL_INTERFACE_COMBINATIONS")
        self.assertEqual(" ".join(combinations), "{{{STA}, 1}, {{P2P}, 1}}, {{{AP}, 1}}")
        config = commands(ROOT / "configs/wifi/module.config")
        self.assertIn(["CONFIG_QCA_CLD_WLAN=m"], config)
        self.assertNotIn(["CONFIG_QCA_CLD_WLAN_AUTOSTART=y"], config)
        gated = []
        for rc in ROOT.rglob("*.rc"):
            trigger = None
            for row in commands(rc):
                if row[0] in ("on", "service"):
                    trigger = row
                if row[:2] == ["start", "vendor.rmt_storage"]:
                    self.assertEqual(trigger, ["on", "property:vendor.j706f.radio.staged=1", "&&",
                                               "property:init.svc.vendor.qrtr-ns=running"])
                if (row[:2] in (["start", "cnss-daemon"], ["start", "vendor.per_mgr"])
                        or "/dev/subsys_modem" in row):
                    required = ["property:vendor.j706f.radio.ready=1", "&&",
                                "property:init.svc.vendor.rmt_storage=running"]
                    if row[:2] == ["start", "cnss-daemon"]:
                        required = ["property:init.svc.vendor.per_mgr=running", "&&", *required]
                    self.assertEqual(trigger, ["on", *required])
                    gated.append(row)
                if any(Path(token).name in ("insmod", "modprobe") for token in row):
                    self.assertFalse(any(Path(token).name in ("wlan", "wlan.ko") for token in row),
                                     f"{rc} inserts wlan.ko directly")
        self.assertEqual(gated, [["chown", "system", "system", "/dev/subsys_modem"],
                                 ["chmod", "0640", "/dev/subsys_modem"],
                                 ["start", "vendor.per_mgr"],
                                 ["start", "cnss-daemon"]])

    def test_station_overlay_keeps_wlan0_out_of_p2p_management(self):
        wifi = ROOT / "configs/wifi"
        overlay = wifi / "wpa_supplicant_overlay.conf"
        copies = make_values(wifi / "wifi.mk", "PRODUCT_COPY_FILES")
        self.assertIn("device/lenovo/J706F/configs/wifi/" + overlay.name +
                      ":vendor/etc/wifi/" + overlay.name, copies)
        self.assertEqual(commands(overlay), [["p2p_disabled=1"], ["disable_scan_offload=1"]])
        self.assertFalse(any(c.endswith("/p2p_supplicant_overlay.conf") for c in copies))
