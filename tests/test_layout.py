# SPDX-License-Identifier: Apache-2.0
"""Offline checks for the S630601 UFS layout and the product's install inputs."""
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]
ROOTDIR = TREE / "rootdir/etc"
LOGICAL = {"system", "system_ext", "product", "vendor"}
PHYSICAL = {"boot", "recovery", "dtbo", "vbmeta", "vbmeta_system"}


def fields(filename):
    text = (TREE / filename).read_text().replace(chr(92) + "\n", " ")
    return dict(re.findall(r"^(\w+) *:= *([^#\n]+)", text, re.MULTILINE))


def parse_mounts(text):
    result = {}
    for line in text.splitlines():
        row = line.partition("#")[0].split()
        if row:
            src, mount, fs, options, flags = row
            if mount in result:
                raise ValueError(f"duplicate mount {mount}")
            if any(src == entry[0] for entry in result.values()):
                raise ValueError(f"duplicate source {src}")
            result[mount] = (src, fs, set(options.split(",")), set(flags.split(",")))
    return result


def mounts(filename):
    return parse_mounts((ROOTDIR / filename).read_text())


class LayoutTest(unittest.TestCase):
    def test_tablet_features_match_product(self):
        product = (TREE / "device.mk").read_text()
        tablet = "configs/permissions/tablet_core_hardware.xml"
        self.assertIn(f"$(LOCAL_PATH)/{tablet}:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/tablet_core_hardware.xml", product)
        self.assertNotIn("frameworks/native/data/etc/tablet_core_hardware.xml:", product)
        self.assertIn("android.hardware.wifi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.xml", product)
        features = [n.attrib["name"] for n in ET.parse(TREE / tablet).findall("feature")]
        self.assertEqual(len(features), len(set(features)))
        self.assertIn("android.hardware.touchscreen", features)
        self.assertIn("android.hardware.security.model.compatible", features)
        held = ("bluetooth", "camera", "fingerprint", "telephony")
        for name in features:
            self.assertFalse(name.startswith(tuple("android.hardware." + item for item in held)), name)

    def test_physical_ab(self):
        product = fields("device.mk")
        board = fields("BoardConfig.mk")
        self.assertEqual(product["AB_OTA_UPDATER"], "true")
        self.assertEqual(product["PRODUCT_USE_DYNAMIC_PARTITIONS"], "true")
        self.assertCountEqual(product["AB_OTA_PARTITIONS"].split(), PHYSICAL | LOGICAL)
        self.assertCountEqual(board["BOARD_QTI_DYNAMIC_PARTITIONS_PARTITION_LIST"].split(), LOGICAL)
        self.assertEqual(board["BOARD_USES_RECOVERY_AS_BOOT"], "false")
        self.assertEqual(board["BOARD_BOOT_HEADER_VERSION"], "2")
        self.assertEqual(board["BOARD_INCLUDE_RECOVERY_DTBO"], "true")
        self.assertEqual(board["BOARD_INCLUDE_DTB_IN_BOOTIMG"], "true")
        for key, mib in (("BOOTIMAGE", 64), ("RECOVERYIMAGE", 96), ("DTBOIMG", 24), ("SUPER", 12288)):
            self.assertEqual(int(board[f"BOARD_{key}_PARTITION_SIZE"]), mib << 20)
        self.assertEqual(int(board["BOARD_QTI_DYNAMIC_PARTITIONS_SIZE"]), 6438256640)

    def test_avb_ownership(self):
        board = fields("BoardConfig.mk")
        self.assertEqual(board["BOARD_AVB_ENABLE"], "true")
        self.assertEqual(board["BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX"], "1691193600")
        self.assertEqual(board["BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX_LOCATION"], "2")
        chained = LOGICAL - {"vendor"}
        self.assertCountEqual(board["BOARD_AVB_VBMETA_SYSTEM"].split(), chained)
        for name in ("fstab.qcom", "recovery.fstab"):
            table = mounts(name)
            for part in LOGICAL:
                src, fs, opts, flags = table["/" + part]
                self.assertEqual((src, fs), (part, "ext4"))
                self.assertIn("ro", opts)
                self.assertTrue({"logical", "slotselect"} <= flags)
                verity = {f for f in flags if f == "avb" or f.startswith("avb=")}
                self.assertEqual(verity, {"avb=vbmeta_system" if part in chained else "avb"})

    def test_factory_and_user_data(self):
        normal = mounts("fstab.qcom")
        recovery = mounts("recovery.fstab")
        self.assertEqual(set(recovery), {"/" + p for p in LOGICAL | PHYSICAL | {"misc", "data", "metadata"}})
        self.assertNotIn("/cache", recovery)
        self.assertNotIn("/persist", recovery)
        for src, _, opts, flags in [*normal.values(), *recovery.values()]:
            self.assertTrue({"formattable", "nofail"}.isdisjoint(flags))
            if src.endswith("/persist"):
                self.assertTrue({"ro", "noload"} <= opts)
        common = {"noatime", "nosuid", "nodev"}
        self.assertEqual(recovery["/data"], ("/dev/block/by-name/userdata", "f2fs",
                                             common | {"ro", "norecovery"}, {"wait"}))
        self.assertEqual(recovery["/metadata"], ("/dev/block/by-name/metadata", "ext4",
                                                 common | {"discard"}, {"wait"}))
        for mp in PHYSICAL:
            self.assertEqual(recovery["/" + mp], (f"/dev/block/by-name/{mp}", "emmc",
                                                  {"defaults"}, {"slotselect"}))
        self.assertEqual(recovery["/misc"], ("/dev/block/by-name/misc", "emmc", {"defaults"}, {"defaults"}))
        _, fs, opts, flags = normal["/data"]
        self.assertEqual(fs, "f2fs")
        self.assertIn("inlinecrypt", opts)
        self.assertTrue({"fileencryption=ice", "wrappedkey", "latemount", "checkpoint=fs"} <= flags)
        self.assertNotIn("wrappedkey", normal["/metadata"][3])

    def test_mount_duplicates_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate mount"):
            parse_mounts("a /x ext4 ro wait\na /x ext4 ro wait\n")
        with self.assertRaisesRegex(ValueError, "duplicate source"):
            parse_mounts("a /x ext4 ro wait\na /y ext4 ro wait\n")

    def test_mount_stages(self):
        normal = mounts("fstab.qcom")
        for mp in LOGICAL | {"metadata"}:
            self.assertIn("first_stage_mount", normal["/" + mp][3])
        for mp in ("firmware_mnt", "bt_firmware", "dsp"):
            _, _, opts, flags = normal["/vendor/" + mp]
            self.assertIn("ro", opts)
            self.assertIn("slotselect", flags)
        init = (ROOTDIR / "init.qcom.rc").read_text()
        for stage, arg in (("fs", "early"), ("late-fs", "late")):
            self.assertRegex(init, rf"(?m)^on {stage}\n +mount_all /vendor/etc/fstab\.qcom --{arg}$")
        self.assertEqual(init.count("write /sys/kernel/boot_adsp/boot 1"), 1)

    def test_boot_control_paths(self):
        product = (TREE / "device.mk").read_text()
        self.assertEqual(product.count("$(call soong_config_set_bool,QTI_GPT_UTILS,USE_BSG_FRAMEWORK,false)"), 1)
        self.assertIn("init.recovery.qcom.rc:$(TARGET_COPY_OUT_RECOVERY)/root/init.recovery.qcom.rc", product)
        ufs = "/dev/block/platform/soc/1d84000.ufshc"
        for rc in ("init.qcom.rc", "init.recovery.qcom.rc"):
            self.assertIn(f"symlink {ufs} /dev/block/bootdevice", (ROOTDIR / rc).read_text())
        normal = (ROOTDIR / "init.qcom.rc").read_text()
        init = normal.split("on init\n", 1)[1].split("\non ", 1)[0]
        self.assertEqual(normal.count("start vendor.boot-qti"), 1)
        self.assertLess(init.index(f"symlink {ufs} /dev/block/bootdevice"),
                        init.index("wait /dev/block/by-name/misc"))
        self.assertLess(init.index("wait /dev/block/by-name/misc"), init.index("start vendor.boot-qti"))
        recovery = (ROOTDIR / "init.recovery.qcom.rc").read_text()
        self.assertEqual([line.strip() for line in recovery.splitlines()
                          if line.strip() and not line.startswith("#")],
                         ["on init", f"wait {ufs}", f"symlink {ufs} /dev/block/bootdevice"])

    def test_product_and_manifest(self):
        self.assertEqual(fields("device.mk")["PRODUCT_SHIPPING_API_LEVEL"], "29")
        self.assertEqual(fields("BoardConfig.mk")["TARGET_BOARD_PLATFORM"], "sm6150")
        self.assertEqual(fields("BoardConfig.mk")["TARGET_2ND_ARCH"], "arm")
        self.assertIn("common_full_tablet_wifionly.mk", (TREE / "lineage_J706F.mk").read_text())
        manifest = ET.parse(TREE / "configs/vintf/manifest.xml").getroot()
        self.assertEqual(manifest.get("target-level"), "7")
        self.assertIsNone(manifest.find("kernel[@target-level]"))
        for xml in TREE.glob("overlay*/**/*.xml"):
            self.assertEqual(ET.parse(xml).getroot().tag, "resources")


if __name__ == "__main__":
    unittest.main()
