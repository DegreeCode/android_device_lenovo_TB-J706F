# SPDX-License-Identifier: Apache-2.0
"""Check Android 17 product guards without executing any target binaries."""
from pathlib import Path
import importlib.util
import subprocess
import tempfile
import unittest
from unittest.mock import patch

TREE = Path(__file__).resolve().parents[1]


def tool(name):
    spec = importlib.util.spec_from_file_location(name, TREE / "tools/d5" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wifi, fbe = tool("wifi"), tool("fbe")


class WifiHal(unittest.TestCase):
    def test_product_variables(self):
        values = {"DeviceName": "J706F", "DeviceArch": "arm64", "DeviceMaxPageSizeSupported": "4096",
                  "VendorVars": {"wifi": {"driver_module_path": '"/vendor/lib/modules/wlan.ko"',
                                          "driver_module_name": '"wlan"',
                                          "driver_state_ctrl_param": '"/dev/wlan"'},
                                 "j706f": {"bpf_backport": "true"}},
                  "VendorVarTypes": {"j706f": {"bpf_backport": "bool"}}}
        wifi.soong(values)
        for key in values["VendorVars"]["wifi"]:
            with patch.dict(values["VendorVars"]["wifi"], {key: ""}), self.assertRaises(ValueError):
                wifi.soong(values)
        values["VendorVars"]["j706f"].clear()
        with self.assertRaises(ValueError):
            wifi.soong(values)

    def test_hal_markers(self):
        header = b"\x7fELF\x02\x01" + bytes(10) + b"\x03\x00\xb7\x00"
        data = header + b"/dev/wlan\0"
        with self.assertRaises(ValueError):
            wifi.library(data)
        data += b"/vendor/lib/modules/wlan.ko\0/proc/modules\0finit_module return:\0"
        wifi.library(data)
        with self.assertRaises(ValueError):
            wifi.library(data.replace(b"\xb7", b"\x3e"))

    def test_policy_queries(self):
        text = """typeattribute hal_wifi_default domain, hal_wifi_server, halserverdomain;
typeattribute vendor_j706f_wlan_module file_type, vendor_file_type;
typeattribute vendor_file file_type, vendor_file_type;
allow hal_wifi_default self:capability { net_admin net_raw sys_module };
allow hal_wifi_default vendor_j706f_wlan_module:system { module_load };
allow hal_wifi_default vendor_j706f_wlan_module:file { read getattr open };
allow hal_wifi_default proc_modules:file { read getattr open };
allow hal_wifi_default vendor_wlan_device:chr_file { read write };
allow hal_wifi_server wifi_hal_prop:property_service { set };
"""
        wifi.policy_rules(text)
        for item in ("sys_module", "module_load", "set", "getattr", "proc_modules", "write"):
            with self.assertRaises(ValueError):
                wifi.policy_rules(text.replace(item, "other"))
        for target in ("vendor_file", "vendor_file_type"):
            with self.assertRaisesRegex(ValueError, "generic"):
                wifi.policy_rules(text + f"allow domain {target}:system {{ module_load }};")

    def test_modules_must_match(self):
        import json
        data = {"modules_load": ["machine_dlkm"], "release": "test",
                "modules": {"wlan.ko": {"sha256": "digest"}}, "public_cert_sha256": "certificate"}
        with patch.object(wifi.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, json.dumps(data), "")):
            self.assertEqual(wifi.modules(TREE)["wlan_sha256"], "digest")
        data["modules_load"].append("wlan")
        for rc in (0, 1):
            with patch.object(wifi.subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], rc, json.dumps(data), "test")), self.assertRaises(ValueError):
                wifi.modules(TREE)

    def test_context(self):
        text = (TREE / "sepolicy/vendor/file_contexts").read_text()
        wifi.check_label(text)
        for invalid in (text.replace("wlan", ".*"), text + text, ""):
            with self.assertRaises(ValueError):
                wifi.check_label(invalid)


class Encryption(unittest.TestCase):
    def test_product(self):
        self.assertFalse(fbe.verify(TREE)["migration_verified"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def write(name, value):
                f = root / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(value)
                return f
            raw = (TREE / "rootdir/etc/fstab.qcom").read_bytes()
            for path in ("vendor/etc/fstab.qcom", "ramdisk/fstab.default", "ramdisk/fstab.qcom"):
                target = write(path, raw)
            write("vendor/etc/vintf/manifest.xml", (TREE / "configs/security/manifest.xml").read_bytes())
            write("obj/KERNEL_OBJ/.config", "".join(f"CONFIG_{k}=y\n" for k in fbe.REQUIRED_CONFIG).encode())
            write("system/build.prop", (fbe.PROPERTY + "\n").encode())
            self.assertTrue(fbe.verify(TREE, root)["product_checked"])
            target.write_bytes(raw.replace(b"wrappedkey", b""))
            with self.assertRaises(ValueError):
                fbe.verify(TREE, root)

    def test_incompatible_options(self):
        for invalid in ("", "ro.crypto.volume.filenames_mode=aes-256-heh",
                        fbe.PROPERTY + "\nro.crypto.volume.options=other"):
            with self.assertRaises(ValueError):
                fbe.volume_properties(invalid)
        raw = (TREE / "rootdir/etc/fstab.qcom").read_bytes()
        for replacement in (b"formattable", b"wrappedkey_v0", b"wrappedkey,nofail"):
            with self.assertRaises(ValueError):
                fbe.fstab(raw.replace(b"wrappedkey", replacement))

    def test_hidl(self):
        xml = (TREE / "configs/security/manifest.xml").read_text()
        for invalid in (xml.replace("@4.0", "@4.1"), xml.replace("hwbinder", "passthrough")):
            with self.assertRaises(ValueError):
                fbe.interfaces(invalid)
