# SPDX-License-Identifier: Apache-2.0
"""Offline checks for the S630601 UFS layout and the product's install inputs."""
from pathlib import Path
import importlib.util
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]
ROOTDIR = TREE / "rootdir/etc"
spec = importlib.util.spec_from_file_location("d5_partitions", TREE / "tools/d5/partitions.py")
part = importlib.util.module_from_spec(spec)
spec.loader.exec_module(part)
LOGICAL, PHYSICAL = set(part.LOGICAL), set(part.PHYSICAL) | set(part.META)


def text(filename):
    return (TREE / filename).read_text()


def fields(filename):
    return dict(re.findall(r"^(\w+) *:= *([^#\n]+)", text(filename).replace("\\\n", " "), re.MULTILINE))


def parse_mounts(source):
    result = {}
    for line in source.splitlines():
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
        product = text("device.mk")
        tablet = "configs/permissions/tablet_core_hardware.xml"
        self.assertIn(f"$(LOCAL_PATH)/{tablet}:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/tablet_core_hardware.xml", product)
        self.assertNotIn("frameworks/native/data/etc/tablet_core_hardware.xml:", product)
        self.assertIn("android.hardware.wifi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.xml", product)
        features = [n.attrib["name"] for n in ET.parse(TREE / tablet).findall("feature")]
        self.assertEqual(len(features), len(set(features)))
        self.assertTrue({"android.hardware.touchscreen", "android.hardware.security.model.compatible"} <= set(features))
        held = tuple("android.hardware." + item for item in ("bluetooth", "camera", "fingerprint", "telephony"))
        self.assertEqual([name for name in features if name.startswith(held)], [])

    def test_physical_ab(self):
        product, board = fields("device.mk"), fields("BoardConfig.mk")
        self.assertEqual(product["AB_OTA_UPDATER"], "true")
        self.assertEqual(product["PRODUCT_USE_DYNAMIC_PARTITIONS"], "true")
        self.assertCountEqual(product["AB_OTA_PARTITIONS"].split(), PHYSICAL | LOGICAL)
        self.assertCountEqual(board["BOARD_QTI_DYNAMIC_PARTITIONS_PARTITION_LIST"].split(), LOGICAL)
        for key, value in (("USES_RECOVERY_AS_BOOT", "false"), ("BOOT_HEADER_VERSION", "2"),
                           ("INCLUDE_RECOVERY_DTBO", "true"), ("INCLUDE_DTB_IN_BOOTIMG", "true")):
            self.assertEqual(board["BOARD_" + key], value)
        for name, key in (("boot", "BOOTIMAGE"), ("recovery", "RECOVERYIMAGE"), ("dtbo", "DTBOIMG")):
            self.assertEqual(int(board[f"BOARD_{key}_PARTITION_SIZE"]), part.PHYSICAL[name])
        self.assertEqual(int(board["BOARD_SUPER_PARTITION_SIZE"]), part.SUPER)
        self.assertEqual(int(board["BOARD_QTI_DYNAMIC_PARTITIONS_SIZE"]), part.GROUP)

    def test_addon_reserves(self):
        board = fields("BoardConfig.mk")
        for image, mib in (("PRODUCT", 1024), ("SYSTEM_EXT", 128), ("SYSTEM", 128)):
            prefix = f"BOARD_{image}IMAGE_"
            self.assertEqual(board[prefix + "FILE_SYSTEM_TYPE"], "ext4")
            self.assertEqual(int(board[prefix + "PARTITION_RESERVED_SIZE"]), mib << 20)
            self.assertEqual(board[prefix + "EXTFS_INODE_COUNT"], "-1")
            self.assertNotIn(prefix + "PARTITION_SIZE", board)

    def test_avb_ownership(self):
        board = fields("BoardConfig.mk")
        self.assertEqual(board["BOARD_AVB_ENABLE"], "true")
        args = re.findall(r"(?m)^(BOARD_AVB_\w+).*?--flags\s+(\S+)", text("BoardConfig.mk"))
        self.assertEqual(args, [("BOARD_AVB_MAKE_VBMETA_IMAGE_ARGS", "1")])
        self.assertIn("POSTINSTALL_PATH_system=system/bin/backuptool_postinstall.sh",
                      text("device.mk").split())
        self.assertEqual(board["BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX_LOCATION"], "2")
        chained = LOGICAL - {"vendor"}
        self.assertCountEqual(board["BOARD_AVB_VBMETA_SYSTEM"].split(), chained)
        for filename in ("fstab.qcom", "recovery.fstab"):
            table = mounts(filename)
            for name in LOGICAL:
                src, fs, opts, flags = table["/" + name]
                self.assertEqual((src, fs), (name, "ext4"))
                self.assertIn("ro", opts)
                self.assertTrue({"logical", "slotselect"} <= flags)
                verity = {f for f in flags if f == "avb" or f.startswith("avb=")}
                self.assertEqual(verity, {"avb=vbmeta_system" if name in chained else "avb"})

    def test_avb_build_variants(self):
        board = text("BoardConfig.mk")
        script = (board[board.index("BOARD_AVB_ENABLE"):board.index("# Service-owned")] + "all:\n\t@echo "
                  "$(BOARD_AVB_KEY_PATH) $(BOARD_AVB_VBMETA_SYSTEM_KEY_PATH) $(BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX)\n")

        def run(variant, *settings):
            return subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-",
                                   "TARGET_BUILD_VARIANT=" + variant, *settings],
                                  input=script, text=True, capture_output=True)

        row, dev_key = str(part.ROW_SYSTEM_INDEX), "external/avb/test/data/testkey_rsa2048.pem"
        root, system = "sign/root.pem", "sign/system.pem"
        custom = (f"J706F_AVB_ROOT_KEY={root}", f"J706F_AVB_SYSTEM_KEY={system}")
        for args, expected in (
            (("userdebug",), [dev_key, row]),
            (("user",), [dev_key, row]),
            (("user", *custom), [root, system, row]),
            (("userdebug", *custom), [root, system, row]),
        ):
            proc = run(*args)
            self.assertEqual((proc.returncode, proc.stdout.split()), (0, expected), proc.stderr)
        for args in (custom[:1], custom[1:], (*custom, f"J706F_AVB_ROOT_KEY={system}"),
                     (*custom, "J706F_AVB_ROOT_KEY=sign/../sign/system.pem")):
            with self.subTest(args=args):
                self.assertNotEqual(run("user", *args).returncode, 0)

    def test_factory_and_user_data(self):
        normal, recovery = mounts("fstab.qcom"), mounts("recovery.fstab")
        self.assertEqual(set(recovery), {"/" + p for p in LOGICAL | PHYSICAL | {"misc", "data", "metadata"}})
        self.assertFalse({"/cache", "/persist"} & set(recovery))
        for src, _, opts, flags in [*normal.values(), *recovery.values()]:
            self.assertTrue({"formattable", "nofail"}.isdisjoint(flags))
            if src.endswith("/persist"):
                self.assertTrue({"ro", "noload"} <= opts)
        common = {"noatime", "nosuid", "nodev"}
        for mp, source, fs, extra in (("/data", "userdata", "f2fs", {"ro", "norecovery"}),
                                      ("/metadata", "metadata", "ext4", {"discard"})):
            self.assertEqual(recovery[mp], (f"/dev/block/by-name/{source}", fs, common | extra, {"wait"}))
        for mp in PHYSICAL | {"misc"}:
            flags = {"defaults"} if mp == "misc" else {"slotselect"}
            self.assertEqual(recovery["/" + mp], (f"/dev/block/by-name/{mp}", "emmc", {"defaults"}, flags))
        _, fs, opts, flags = normal["/data"]
        self.assertEqual(fs, "f2fs")
        self.assertIn("inlinecrypt", opts)
        self.assertNotIn("fsync_mode=nobarrier", opts)
        self.assertEqual(normal["none"], ("/dev/block/zram0", "swap", {"defaults"}, {"zramsize=50%"}))
        self.assertTrue({"fileencryption=ice", "wrappedkey", "latemount", "checkpoint=fs"} <= flags)
        self.assertNotIn("wrappedkey", normal["/metadata"][3])

    def test_mount_duplicates_rejected(self):
        for mount, error in (("/x", "duplicate mount"), ("/y", "duplicate source")):
            with self.assertRaisesRegex(ValueError, error):
                parse_mounts(f"a /x ext4 ro wait\na {mount} ext4 ro wait\n")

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
        sections = dict(re.findall(r"(?m)^on (\S+)\n((?:[ \t]+[^\n]*\n?)*)", init))
        post_fs_data = [line.strip() for line in sections["post-fs-data"].splitlines()]
        self.assertEqual(init.count("mkdir /data/vendor/display "), 1)
        self.assertIn("mkdir /data/vendor/display 0770 system graphics", post_fs_data)
        for processor in ("adsp", "cdsp"):
            trigger = f"write /sys/kernel/boot_{processor}/boot 1"
            self.assertEqual(init.count(trigger), 1)
            self.assertIn(trigger, sections["early-boot"])
            self.assertLess(init.index("mount_all /vendor/etc/fstab.qcom --early"), init.index(trigger))
        # This ICNSS driver has no separate WPSS boot attribute.
        self.assertNotIn("/sys/kernel/icnss/wpss_boot", init)

    def test_boot_control_paths(self):
        product, board = text("device.mk"), text("BoardConfig.mk")
        self.assertEqual(product.count("$(call soong_config_set_bool,QTI_GPT_UTILS,USE_BSG_FRAMEWORK,false)"), 1)
        self.assertIn("init.recovery.qcom.rc:$(TARGET_COPY_OUT_RECOVERY)/root/init.recovery.qcom.rc", product)
        ufs = "/dev/block/platform/" + re.search(r"androidboot\.boot_devices=(\S+)", board).group(1)
        link = f"symlink {ufs} /dev/block/bootdevice"
        normal, recovery = (ROOTDIR / "init.qcom.rc").read_text(), (ROOTDIR / "init.recovery.qcom.rc").read_text()
        for content in (normal, recovery):
            self.assertIn(link, content)
        init = normal.split("on init\n", 1)[1].split("\non ", 1)[0]
        self.assertEqual(normal.count("start vendor.boot-qti"), 1)
        self.assertLess(init.index(link), init.index("wait /dev/block/by-name/misc"))
        self.assertLess(init.index("wait /dev/block/by-name/misc"), init.index("start vendor.boot-qti"))
        self.assertEqual([s for s in map(str.strip, recovery.splitlines()) if s and not s.startswith("#")],
                         ["on init", f"wait {ufs}", link])

    def test_product_and_manifest(self):
        product, board = fields("device.mk"), fields("BoardConfig.mk")
        self.assertEqual(product["PRODUCT_SHIPPING_API_LEVEL"], "29")
        self.assertEqual(board["TARGET_BOARD_PLATFORM"], "sm6150")
        self.assertEqual(board["TARGET_2ND_ARCH"], "arm")
        self.assertIn("common_full_tablet_wifionly.mk", text("lineage_J706F.mk"))
        manifest = ET.parse(TREE / "configs/vintf/manifest.xml").getroot()
        self.assertEqual(manifest.get("target-level"), "7")
        self.assertIsNone(manifest.find("kernel[@target-level]"))
        for xml in TREE.glob("overlay*/**/*.xml"):
            if xml == TREE / "overlay/frameworks/base/core/res/res/xml/power_profile.xml":
                tag = "device"
            elif xml == TREE / "overlay/frameworks/base/core/res/res/xml/irq_device_map.xml":
                tag = "irq-device-map"
            elif xml == (TREE / "overlay-lineage/lineage-sdk/lineage/res/res/xml/"
                                "profile_default.xml"):
                tag = "profiles"
            else:
                tag = "resources"
            self.assertEqual(ET.parse(xml).getroot().tag, tag, xml.name)
