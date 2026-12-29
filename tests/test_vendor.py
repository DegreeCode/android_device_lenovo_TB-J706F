# SPDX-License-Identifier: Apache-2.0
"""Host-only checks for ROW extraction and service ownership."""
import collections
import hashlib
import importlib.util
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("extract_j706f", TREE / "extract-files.py")
extract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class VendorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_input_set(self):
        pins = extract.read_manifest(TREE)
        self.assertIn("vendor/firmware/goodix_cfg_group.bin", pins)
        self.assertNotIn("vendor/firmware/goodix_firmware.bin", pins)
        self.assertNotIn("vendor/firmware/wlan/qca_cld/wlan_mac.bin", pins)
        for bits in ("lib", "lib64"):
            for file in ("egl/libEGL_adreno.so", "egl/eglSubDriverAndroid.so",
                         "libgsl.so", "libC2D2.so", "hw/vulkan.adreno.so"):
                self.assertIn(f"vendor/{bits}/{file}", pins)
        self.assertTrue(all(not p.endswith(".ko") for p in pins))

    def test_display_and_speaker_inputs(self):
        pins = extract.read_manifest(TREE)
        for abi in ("lib", "lib64"):
            self.assertIn(f"vendor/{abi}/libsdedrm.so", pins)
        firmware = {"cs35l41-dsp1-spk-prot.wmfw"}
        for speaker in range(1, 5):
            firmware.add(f"cs35l41-dsp1-spk-prot{speaker}.bin")
            firmware.update(f"spk{speaker}_fast_switch{n}.txt" for n in range(1, 4))
        actual = {Path(p).name for p in pins if p.startswith(
            ("vendor/firmware/cs35l41-", "vendor/firmware/spk"))}
        self.assertEqual(actual, firmware)

    def test_bq27541_supply_label(self):
        lines = (TREE / "sepolicy/vendor/genfs_contexts").read_text().splitlines()
        gauge = "/devices/platform/soc/a8c000.i2c/i2c-2/2-0055/power_supply/bq27541-0"
        self.assertIn(["genfscon", "sysfs", gauge, "u:object_r:sysfs_batteryinfo:s0"],
                      [line.split() for line in lines])

    def test_deny_extraction_overrides(self):
        for unsupported in ("vendor/bin/../hidden", "vendor/bin/image;DISABLE_DEPS",
                            "vendor/lib/modules/wlan.ko", "vendor/firmware/goodix_firmware.bin",
                            "vendor/etc/wlan_mac.bin", "vendor/bin/a:vendor/bin/b", "/vendor/bin/absolute"):
            with self.subTest(unsupported=unsupported):
                self.write_manifest([extract.WLAN_INI, unsupported])
                with self.assertRaises(ValueError):
                    extract.read_manifest(self.root)
        self.write_manifest([extract.WLAN_INI] * 2)
        with self.assertRaises(ValueError):
            extract.read_manifest(self.root)

    def write_manifest(self, names):
        (self.root / "row-files.sha256").write_text(
            "".join(f"{digest(b'fixture')}  {name}\n" for name in names))
        (self.root / "proprietary-files.txt").write_text("\n".join(names) + "\n")

    def test_wrong_or_duplicate_build_identity(self):
        props = self.root / "vendor/build.prop"
        props.parent.mkdir()
        valid = "".join(f"{k}={v}\n" for k, v in extract.SOURCE_ID.items())
        props.write_text(valid)
        extract.verify_dump(self.root, {})
        for altered in (valid + "ro.product.vendor.device=other\n", valid.replace("S630601", "other")):
            props.write_text(altered)
            with self.assertRaises(ValueError):
                extract.verify_dump(self.root, {})

    def test_changed_missing_extra_linked(self):
        name = extract.WLAN_INI
        ini = self.root / name
        ini.parent.mkdir(parents=True)
        pins = {name: digest(b"fixture")}
        with self.assertRaises(ValueError):
            extract.verify_output(self.root, pins)
        ini.write_bytes(b"modified")
        with self.assertRaises(ValueError):
            extract.verify_output(self.root, pins)
        ini.write_bytes(b"fixture")
        extra = self.root / "unexpected"
        extra.write_bytes(b"unexpected")
        with self.assertRaises(ValueError):
            extract.verify_output(self.root, pins)
        ini.unlink()
        ini.symlink_to(extra)
        with self.assertRaises(ValueError):
            extract.regular_file(self.root, name)
        with self.assertRaises(ValueError):
            extract.verify_output(self.root, pins)

    def test_filter_requires_both_hashes(self):
        ini = self.root / extract.WLAN_INI
        ini.parent.mkdir(parents=True)
        kept = b"# fixture\ngEnableMacAddrSpoof=1\n"
        original = kept + b"".join(f"Intf{i}MacAddress=placeholder\n".encode() for i in range(4))
        pins = {extract.WLAN_INI: digest(original)}
        ini.write_bytes(original)
        with patch.object(sys, "path", [str(TREE), *sys.path]):
            with self.assertRaises(ValueError):
                extract.verify_output(self.root, pins)
            self.assertEqual(ini.read_bytes(), original)
            with patch.object(extract, "WLAN_RESULT", digest(kept)):
                extract.verify_output(self.root, pins)
            self.assertEqual(ini.read_bytes(), kept)

    def test_hidl_instances_and_services(self):
        pins = extract.read_manifest(TREE)
        ownership = collections.Counter()
        for xml in TREE.glob("configs/*/*.xml"):
            doc = ET.parse(xml).getroot()
            if doc.tag != "manifest":
                continue
            for hal in doc.findall("hal"):
                for name in hal.findall("fqname"):
                    ownership[hal.findtext("name"), name.text.partition("::")[2]] += 1
        self.assertIn(("android.hardware.keymaster", "IKeymasterDevice/default"), ownership)
        self.assertIn(("android.hardware.gatekeeper", "IGatekeeper/default"), ownership)
        self.assertTrue(all(n == 1 for n in ownership.values()))
        rc = "\n".join(p.read_text() for p in TREE.rglob("*.rc"))
        self.assertNotRegex(rc, r"(?m)^\s*(?:insmod|modprobe)\s+.*wlan")
        self.assertNotRegex(rc, r"(?m)^\s*(?:write|chmod|chown|mount).*?/dev/block/")
        services = re.findall(r"(?m)^service\s+(\S+)\s+(/vendor/bin/\S+)", rc)
        self.assertEqual(len(services), len({s for s, _ in services}))
        board = TREE / "configs/board/Android.bp"
        built = set(re.findall(r'cc_binary\s*\{\s*name: "(j706f-[a-z-]+)"', board.read_text()))
        self.assertEqual(built, {"j706f-speaker", "j706f-registry",
                                 "j706f-radio-stage", "j706f-radio-ready"})
        for _, executable in services:
            if executable in {"/vendor/bin/" + b for b in built}:
                self.assertIn(Path(executable).name, (TREE / "device.mk").read_text().split())
            else:
                self.assertIn(executable.lstrip("/"), pins)

    def test_security_and_firmware_routes(self):
        uevent = (TREE / "rootdir/etc/ueventd.rc").read_text().splitlines()
        rows = [l.split() for l in uevent if l.startswith("/dev/")]
        self.assertEqual(len(rows), len({r[0] for r in rows}))
        self.assertIn("firmware_directories /vendor/firmware_mnt/image/", uevent)
        for device in ("qseecom", "smcinvoke"):
            self.assertIn([f"/dev/{device}", "0660", "system", "drmrpc"], rows)
        self.assertIn(["/dev/ion", "0664", "system", "system"], rows)
        for rpc in ("adsprpc-smd", "adsprpc-smd-secure"):
            self.assertIn([f"/dev/{rpc}", "0640", "system", "media"], rows)
        self.assertIn("soong_config_set_bool,libion,legacy_impl,true", (TREE / "device.mk").read_text())
        self.assertIn("include device/lineage/sepolicy/libion/sepolicy.mk",
                      (TREE / "BoardConfig.mk").read_text())
        self.assertFalse(any(r[0].startswith("/dev/block") for r in rows))
        mac = (TREE / "configs/wifi/Android.bp").read_text()
        self.assertIn('symlink_target: "/mnt/vendor/persist/wlan_mac.bin"', mac)


if __name__ == "__main__":
    unittest.main()
