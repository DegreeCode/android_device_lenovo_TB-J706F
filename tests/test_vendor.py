# SPDX-License-Identifier: Apache-2.0
"""Host-only checks for ROW extraction and service ownership."""
import collections
import hashlib
import importlib.util
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("extract_j706f", TREE / "extract-files.py")
extract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract)
with patch.object(sys, "path", [str(TREE), *sys.path]):
    from configs.peripherals import row_gnss

# ROW gps.conf contains non-UTF-8 punctuation in comments.
GPS = (b"# \x92\n# GNSS_DEPLOYMENT = 0\nCAPABILITIES=0x17\nLPP_PROFILE = 2\n"
       b"A_GLONASS_POS_PROTOCOL_SELECT = 0\nDEBUG_LEVEL = 3\n"
       b"PROXY_APP_PACKAGE_NAME = com.google.android.carrierlocation\n")
IZAT = (b"# PROCESS_STATE=ENABLED\nFREE_WIFI_SCAN_INJECT=BASIC\nSUPL_WIFI=BASIC\n"
        b"WIFI_SUPPLICANT_INFO=BASIC\n" +
        b"".join(b"PROCESS_NAME=" + name + b"\nPROCESS_ARGUMENT=\nPROCESS_STATE=ENABLED\n"
                 for name in (b"lowi-server", b"xtwifi-inet-agent", b"xtwifi-client",
                              b"slim_daemon", b"xtra-daemon")) +
        b"PROCESS_NAME=engine-service\nPROCESS_STATE=DISABLED\n" * 2)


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
        self.assertFalse(any("cryptfshw" in path for path in pins))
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

    def test_dax3_row_inputs(self):
        pins = extract.read_manifest(TREE)
        dms = "vendor.dolby.hardware.dms@2.0"
        expected = {
            f"vendor/bin/hw/{dms}-service", f"vendor/etc/init/{dms}-service.rc",
            "vendor/etc/dolby/dax-default.xml", "vendor/lib/soundfx/libswdap.so",
            # The service links the implementation directly from lib64.
            f"vendor/lib64/{dms}-impl.so", "vendor/lib64/libdlbdsservice.so",
        }
        for abi in ("lib", "lib64"):
            expected.update({f"vendor/{abi}/{dms}.so", f"vendor/{abi}/libdapparamstorage.so"})
        markers = ("dolby", "libdapparamstorage", "libdlbdsservice", "libswdap")
        actual = {name for name in pins if any(part in name for part in markers)}
        self.assertEqual(actual, expected)
        self.assertNotIn("vendor/etc/audio_effects.xml", pins)
        self.assertNotIn("vendor/lib64/libsqlite.so", pins)

    def test_dolby_service_owns_data_directory(self):
        # Verify the post-fs-data action against the exact RC pin without a ROW dump.
        service = "vendor.dolby.hardware.dms@2.0-service"
        rc = (f"service dms-hal-2-0 /vendor/bin/hw/{service}\n"
              "    class hal\n"
              "    user media\n"
              "    group audio media\n"
              "on post-fs-data\n"
              "    mkdir /data/vendor/dolby 0770 media media\n")
        self.assertEqual(extract.read_manifest(TREE)[f"vendor/etc/init/{service}.rc"], digest(rc.encode()))
        for path in TREE.rglob("*.rc"):
            self.assertNotRegex(path.read_text(), r"(?m)^\s*mkdir\s+/data/vendor/dolby/?(?:\s|$)")

    def test_bq27541_supply_label(self):
        lines = (TREE / "sepolicy/vendor/genfs_contexts").read_text().splitlines()
        gauge = "/devices/platform/soc/a8c000.i2c/i2c-2/2-0055/power_supply/bq27541-0"
        self.assertIn(["genfscon", "sysfs", gauge, "u:object_r:sysfs_batteryinfo:s0"],
                      [line.split() for line in lines])

    def test_deny_extraction_overrides(self):
        required = [extract.WLAN_INI, extract.GPS_CONF, extract.IZAT_CONF]
        self.write_manifest(required)
        self.assertEqual(set(extract.read_manifest(self.root)), set(required))
        for missing in required:
            self.write_manifest([name for name in required if name != missing])
            with self.assertRaises(ValueError):
                extract.read_manifest(self.root)
        for unsupported in ("vendor/bin/../hidden", "vendor/bin/image;DISABLE_DEPS",
                            "vendor/lib/modules/wlan.ko", "vendor/firmware/goodix_firmware.bin",
                            "vendor/etc/wlan_mac.bin", "vendor/bin/a:vendor/bin/b", "/vendor/bin/absolute"):
            with self.subTest(unsupported=unsupported):
                self.write_manifest(required + [unsupported])
                with self.assertRaises(ValueError):
                    extract.read_manifest(self.root)
        self.write_manifest(required + [extract.WLAN_INI])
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

    def test_filter_requires_stock_sanitized_and_tuned_hashes(self):
        ini = self.root / extract.WLAN_INI
        ini.parent.mkdir(parents=True)
        header = b"# fixture\ngEnableMacAddrSpoof=1\n"
        kept = header + b"gEnableGreenAp=0\nEND\n"
        tuned = (header + b"gEnableGreenAp=1\ngEnableModulatedDTIM=3\n"
                 b"enable_mod_dtim_on_system_suspend=1\ngEnableWoW=3\n"
                 b"gActiveModeOffload=1\nEND\n")
        original = kept + b"".join(f"Intf{i}MacAddress=placeholder\n".encode() for i in range(4))
        pins = {extract.WLAN_INI: digest(original)}
        ini.write_bytes(original)
        with patch.object(sys, "path", [str(TREE), *sys.path]):
            with self.assertRaisesRegex(ValueError, "Unexpected filtered"):
                extract.verify_output(self.root, pins)
            self.assertEqual(ini.read_bytes(), original)
            with patch.object(extract, "WLAN_RESULT", digest(kept)):
                with self.assertRaisesRegex(ValueError, "Unexpected tuned"):
                    extract.verify_output(self.root, pins)
                self.assertEqual(ini.read_bytes(), original)
                with patch.object(extract, "WLAN_POWER_RESULT", digest(tuned)):
                    with self.assertRaisesRegex(ValueError, "Unexpected S630601"):
                        extract.verify_output(self.root, {extract.WLAN_INI: digest(kept)})
                    extract.verify_output(self.root, pins)
            self.assertEqual(ini.read_bytes(), tuned)

    def assert_row_pins(self, paths, expected):
        # Fingerprint the sorted S630601 sha256sum records, including paths.
        pins = extract.read_manifest(TREE)
        self.assertFalse(set(paths) - pins.keys())
        records = "".join(f"{pins[name]}  {name}\n" for name in sorted(paths))
        self.assertEqual(digest(records.encode()), expected)

    def test_display_color_row_pins(self):
        service = "vendor.display.color@1.0-service"
        paths = [f"vendor/bin/hw/{service}", f"vendor/etc/init/{service}.rc",
                 "vendor/bin/qdcmss", "vendor/etc/init/qdcmss.rc"]
        for panel, mode in (("rm692e6", "cmd"), ("rm69380", "cmd"), ("rm69380", "video")):
            paths.append(f"vendor/etc/qdcm_calib_data_{panel}_amoled_wqxga_{mode}_mode_dsi_edo_panel.xml")
        paths.extend(f"vendor/lib64/vendor.display.color@1.{minor}.so" for minor in range(4))
        paths.extend(f"vendor/lib64/{name}.so" for name in (
            "vendor.display.postproc@1.0", "libsdm-disp-vndapis", "libsdm-color",
            "libtinyxml2_1", "libhdr_tm", "libsdmextension", "libdisplayqos",
            "libsdm-colormgr-algo", "libsdm-diag", "libqseed3"))
        self.assert_row_pins(paths, "8e5e5b30936025734dabda29a6e76ad38de367d3d6cd2d2f2d576d9adb76e704")

    def test_clearkey_row_pins(self):
        service = "android.hardware.drm@1.3-service.clearkey"
        paths = [f"vendor/bin/hw/{service}", f"vendor/etc/init/{service}.rc",
                 "vendor/lib64/mediadrm/libdrmclearkeyplugin.so"]
        self.assert_row_pins(paths, "aab398ab71bb4b4598f6f69261a4cce717e34e7c6aa0189aafbcfe4e9a67799d")

    def test_platform_owns_legacy_clearkey_plugin(self):
        bp = self.root / "Android.bp"
        other = 'cc_prebuilt_library_shared {\n    name: "libdiag",\n}\n'
        plugin = """cc_prebuilt_library_shared {
    name: "libdrmclearkeyplugin",
    target: {
        android_arm64: {
            srcs: ["proprietary/vendor/lib64/mediadrm/libdrmclearkeyplugin.so"],
        },
    },
}
"""
        service = 'cc_prebuilt_binary {\n    name: "android.hardware.drm@1.3-service.clearkey",\n}\n'
        bp.write_text(other + plugin + service)
        extract.use_platform_clearkey(bp)
        self.assertEqual(bp.read_text(), other + service)
        for bad in ("", plugin * 2, plugin.replace("lib64/", "lib/"),
                    plugin.replace('name: "lib', 'name: "other_lib')):
            bp.write_text(other + bad + service)
            with self.assertRaises(ValueError):
                extract.use_platform_clearkey(bp)
            self.assertEqual(bp.read_text(), other + bad + service)

    def test_camx_extension_row_pins(self):
        paths = ["vendor/etc/camera/VfbTuningInterface.xml", "vendor/etc/camera/nn/matting.dlc"]
        paths.extend(f"vendor/etc/camera/nn/body_segmentation_model_{mode}.dlc"
                     for mode in ("still", "video"))
        paths.extend(f"vendor/lib64/camera/components/com.{name}.so" for name in (
            "qti.hvx.addconstant", "qti.hvx.binning", "qti.node.dummyrtb",
            "qti.node.dummysat", "xperi.node.bokeh", "xperi.node.vsfb"))
        paths.extend(f"vendor/lib64/{name}.so" for name in (
            "libBokeh", "libSNPE", "libc++_shared", "libFNVfbEngineHAL", "unnhal-acc-hvx", "libvpphvx"))
        self.assert_row_pins(paths, "6c551c22a55c6dad251f296bf835bbf3b41fb2fb96d4bd2191d7424bb936bb76")

    def test_hvx_runtime_row_pins(self):
        paths = ["vendor/lib64/libhexagon_nn_stub.so"]
        paths.extend(f"vendor/lib/rfsa/adsp/{name}.so" for name in (
            "libdsp_streamer_add_constant", "libdsp_streamer_binning", "libdsp_streamer_skel",
            "libhexagon_nn_skel", "libhexagon_nn_skel_secondary"))
        self.assert_row_pins(paths, "92e8aca5c27892dd913a3bf923320c23db5ed7749fd54593e5f08f9928d60228")

    def test_gnss_row_pins(self):
        pins = extract.read_manifest(TREE)
        service = "android.hardware.gnss@2.1-service-qti"
        paths = [f"vendor/bin/hw/{service}", "vendor/bin/loc_launcher",
                 f"vendor/etc/init/{service}.rc", "vendor/etc/flp.conf",
                 "vendor/etc/gnss_antenna_info.conf", extract.GPS_CONF, extract.IZAT_CONF,
                 "vendor/lib64/hw/android.hardware.gnss@2.1-impl-qti.so"]
        paths.extend(f"vendor/lib64/lib{name}.so" for name in (
            "batching", "geofencing", "gnss", "gps.utils", "loc_api_v02",
            "loc_core", "loc_socket", "location_api"))
        # Fingerprint of the sorted 16 S630601 sha256sum records.
        records = "".join(f"{pins[name]}  {name}\n" for name in sorted(paths))
        self.assertEqual(digest(records.encode()),
                         "45edd4339bf749fe1ba89f49bb6ac34fd366640b56737bc2afc652ac751c76a4")

    def test_fingerprint_widevine_charging_pins(self):
        pins = extract.read_manifest(TREE)
        fp = "android.hardware.biometrics.fingerprint@2.1-service"
        paths = [f"vendor/bin/hw/{fp}",
                 "vendor/lib64/hw/fingerprint.default.so",
                 "vendor/bin/hw/android.hardware.drm@1.3-service.widevine",
                 "vendor/bin/hvdcp_opti"]
        libraries = ("goodixhwfingerprint", "gf_hal", "gf_ca", "wvhidl", "oemcrypto",
                     "cpion", "minkdescriptor", "minksocket", "trustedapploader")
        paths.extend(f"vendor/lib64/lib{name}.so" for name in libraries)
        self.assert_row_pins(paths, "3dfa4d5d047cb018e59ac4693596ad4a095bdf886deb579b5f732f7578e714f3")
        for name in pins.keys() - set(paths):
            self.assertNotRegex(name.lower(), r"hvdcp_opti|fingerprint|goodix_firmware\.bin|widevine|wvdrmengine")
            self.assertNotIn(Path(name).name, {f"lib{lib}.so" for lib in libraries})

    def test_standalone_gps(self):
        self.assertEqual(row_gnss.sanitize_gps(GPS), (
            b"# \x92\n# GNSS_DEPLOYMENT = 0\nCAPABILITIES=0x11\nLPP_PROFILE=0\n"
            b"A_GLONASS_POS_PROTOCOL_SELECT=0\nDEBUG_LEVEL = 3\nGNSS_DEPLOYMENT=0\n"))
        for bad in (GPS + b"GNSS_DEPLOYMENT=1\n", GPS + b"LPP_PROFILE=2\n",
                    GPS.replace(b"0x17", b"0xff"), GPS.split(b"PROXY_APP")[0], GPS + b"\0\n"):
            with self.assertRaises(ValueError):
                row_gnss.sanitize_gps(bad)

    def test_standalone_izat(self):
        expected = IZAT.replace(b"=BASIC", b"=DISABLED").replace(
            b"\nPROCESS_STATE=ENABLED", b"\nPROCESS_STATE=DISABLED")
        self.assertEqual(row_gnss.sanitize_izat(IZAT), expected)
        for bad in (IZAT.replace(b"lowi-server", b"other"), IZAT.replace(b"SUPL_WIFI=BASIC\n", b""),
                    IZAT + b"SUPL_WIFI=BASIC\n", IZAT + b"PROCESS_STATE=ENABLED\n",
                    IZAT.replace(b"=DISABLED", b"=ENABLED"), IZAT + b"PROCESS_NAME=unknown\n"):
            with self.assertRaises(ValueError):
                row_gnss.sanitize_izat(bad)

    def test_gnss_raw_and_filtered_hashes_before_replacement(self):
        originals = {extract.GPS_CONF: GPS, extract.IZAT_CONF: IZAT}
        pins = {name: digest(data) for name, data in originals.items()}
        for name, data in originals.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        gps = row_gnss.sanitize_gps(GPS)
        izat = row_gnss.sanitize_izat(IZAT)
        with patch.object(sys, "path", [str(TREE), *sys.path]):
            with patch.object(row_gnss, "sanitize_gps") as transform:
                with self.assertRaisesRegex(ValueError, "Unexpected S630601"):
                    extract.verify_output(self.root, {**pins, extract.IZAT_CONF: digest(b"wrong")})
                transform.assert_not_called()
            with self.assertRaisesRegex(ValueError, "filtered .*gps.conf"):
                extract.verify_output(self.root, pins)
            with patch.object(extract, "GPS_RESULT", digest(gps)):
                with self.assertRaisesRegex(ValueError, "filtered .*izat.conf"):
                    extract.verify_output(self.root, pins)
                for name, data in originals.items():
                    self.assertEqual((self.root / name).read_bytes(), data)
                with patch.object(extract, "IZAT_RESULT", digest(izat)):
                    extract.verify_output(self.root, pins)
        self.assertEqual((self.root / extract.GPS_CONF).read_bytes(), gps)
        self.assertEqual((self.root / extract.IZAT_CONF).read_bytes(), izat)

    def test_hidl_instances_and_services(self):
        pins = extract.read_manifest(TREE)
        ownership = collections.Counter()
        for xml in TREE.glob("configs/*/*.xml"):
            doc = ET.parse(xml).getroot()
            if doc.tag != "manifest":
                continue
            for hal in doc.findall("hal"):
                for name in hal.findall("fqname"):
                    version, instance = name.text.split("::")
                    ownership[hal.findtext("name"), version, instance] += 1
        self.assertIn(("android.hardware.keymaster", "@4.0", "IKeymasterDevice/default"), ownership)
        self.assertIn(("android.hardware.gatekeeper", "@1.0", "IGatekeeper/default"), ownership)
        self.assertTrue(all(n == 1 for n in ownership.values()))
        rc = "\n".join(p.read_text() for p in TREE.rglob("*.rc"))
        self.assertNotRegex(rc, r"(?m)^\s*(?:insmod|modprobe)\s+.*wlan")
        self.assertNotRegex(rc, r"(?m)^\s*(?:write|chmod|chown|mount).*?/dev/block/")
        services = re.findall(r"(?m)^service\s+(\S+)\s+(/vendor/bin/\S+)", rc)
        self.assertEqual(len(services), len({s for s, _ in services}))
        board = TREE / "configs/board/Android.bp"
        built = set(re.findall(r'cc_binary\s*\{\s*name: "(j706f-[a-z-]+)"', board.read_text()))
        self.assertEqual(built, {"j706f-speaker", "j706f-registry",
                                 "j706f-radio-stage", "j706f-radio-ready", "j706f-battery-protect"})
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
        mac = (TREE / "configs/wifi/Android.bp").read_text()
        self.assertIn('symlink_target: "/mnt/vendor/persist/wlan_mac.bin"', mac)

    def test_oem_unlock_frp_partition(self):
        script = f"""include {TREE}/device.mk
all:
\t@echo $(filter ro.frp.pst=% ro.oem_unlock_supported=%,$(PRODUCT_VENDOR_PROPERTIES))
\t@echo $(filter ro.frp.pst=% ro.oem_unlock_supported=%,$(PRODUCT_SYSTEM_EXT_PROPERTIES))
"""
        props = subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-"],
                               input=script, capture_output=True, text=True, check=True).stdout
        self.assertEqual(props.splitlines(), ["ro.frp.pst=/dev/block/bootdevice/by-name/frp",
                                             "ro.oem_unlock_supported=1"])
        ufs = "/dev/block/platform/soc/1d84000.ufshc"
        root = TREE / "rootdir/etc"
        self.assertIn(["symlink", ufs, "/dev/block/bootdevice"],
                      [line.split() for line in (root / "init.qcom.rc").read_text().splitlines()])
        # No other block device may receive a device-specific permission override.
        rows = [line.partition("#")[0].split() for line in (root / "ueventd.rc").read_text().splitlines()]
        self.assertEqual([row for row in rows if row and row[0].startswith("/dev/block")],
                         [[ufs + "/by-name/frp", "0660", "system", "system"]])


if __name__ == "__main__":
    unittest.main()
