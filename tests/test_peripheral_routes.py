# SPDX-License-Identifier: Apache-2.0
"""Cross-check the device-side contracts used by the S630601 peripheral services."""
import ctypes
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

if __package__:
    from .replay_vendor import android_root
else:
    from replay_vendor import android_root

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
        for config, features in (
                ("peripherals", ("usb.accessory", "usb.host", "bluetooth", "bluetooth_le", "fingerprint")),
                ("audio", ("audio.low_latency", "audio.pro")),
                ("wifi", ("wifi.direct", "wifi.passpoint"))):
            copies = make_values(ROOT / "configs" / config / f"{config}.mk", "PRODUCT_COPY_FILES")
            for feature in features:
                name = f"android.hardware.{feature}.xml"
                dest = f"vendor/etc/permissions/{name}"
                self.assertEqual([c for c in copies if c.endswith(":" + dest)],
                                 [f"frameworks/native/data/etc/{name}:{dest}"])

    def test_android_feature_xml_sources(self):
        root = android_root()
        if root is None:
            self.skipTest("Set ANDROID_BUILD_TOP or install at device/lenovo/J706F")
        for path in [ROOT / "device.mk", *ROOT.glob("configs/*/*.mk")]:
            for src in re.findall(r"(frameworks/native/data/etc/[^:\s]+\.xml):", path.read_text()):
                self.assertTrue((root / src).is_file(), src)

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

    def test_relay_hfp_registration_and_sco_ports(self):
        peripherals = PERIPHERALS / "peripherals.mk"
        props = make_values(peripherals, "PRODUCT_VENDOR_PROPERTIES")
        self.assertCountEqual([p for p in props if p.startswith("bluetooth.profile.hfp.")],
                              ["bluetooth.profile.hfp.hf.enabled=true",
                               "bluetooth.profile.hfp.ag.enabled=true"])
        self.assertIn("bluetooth.headset_client.initial_audio_route.enabled=false",
                      make_values(peripherals, "PRODUCT_SYSTEM_PROPERTIES"))
        audio = ROOT / "configs/audio"
        self.assertIn("libhfp", make_values(audio / "audio.mk", "PRODUCT_PACKAGES"))
        self.assertIn("vendor.audio.feature.hfp.enable=false",
                      make_values(audio / "audio.mk", "PRODUCT_VENDOR_PROPERTIES"))
        policy = ET.parse(audio / "audio_policy_configuration.xml")
        primary, = policy.findall("modules/module[@name='primary']")
        ports = [(p.get("tagName"), p.get("type"), p.get("role"))
                 for p in primary.findall("devicePorts/devicePort") if "SCO" in p.get("type")]
        self.assertCountEqual(ports, [
            ("BT SCO", "AUDIO_DEVICE_OUT_BLUETOOTH_SCO", "sink"),
            ("BT SCO Headset", "AUDIO_DEVICE_OUT_BLUETOOTH_SCO_HEADSET", "sink"),
            ("BT SCO Car Kit", "AUDIO_DEVICE_OUT_BLUETOOTH_SCO_CARKIT", "sink"),
            ("BT SCO Headset Mic", "AUDIO_DEVICE_IN_BLUETOOTH_SCO_HEADSET", "source"),
        ])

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

    def test_wifi_direct_uses_separate_p2p0_overlay(self):
        wifi = ROOT / "configs/wifi"
        props = make_values(wifi / "wifi.mk", "PRODUCT_VENDOR_PROPERTIES")
        for key, iface in (("wifi.interface", "wlan0"), ("wifi.direct.interface", "p2p0")):
            self.assertEqual([p for p in props if p.startswith(key + "=")], [f"{key}={iface}"])
        copies = make_values(wifi / "wifi.mk", "PRODUCT_COPY_FILES")
        for name, settings in (
                ("wpa_supplicant_overlay.conf", ["p2p_disabled=1", "disable_scan_offload=1",
                                                 "wowlan_triggers=magic_pkt"]),
                ("p2p_supplicant_overlay.conf", ["disable_scan_offload=1", "p2p_no_group_iface=1",
                                                 "persistent_reconnect=1", "bss_max_count=400"])):
            dest = ":vendor/etc/wifi/" + name
            self.assertEqual([c for c in copies if c.endswith(dest)],
                             ["device/lenovo/J706F/configs/wifi/" + name + dest])
            self.assertEqual(commands(wifi / name), [[setting] for setting in settings])
        for unsupported in ("aware", "rtt"):
            self.assertFalse(any(c.endswith(f"/android.hardware.wifi.{unsupported}.xml") for c in copies))

    def assert_hidl_fragment(self, path, expected):
        board = (ROOT / "BoardConfig.mk").read_text().replace("\\\n", " ")
        fragments, = re.findall(r"(?m)^DEVICE_MANIFEST_FILE\s*:=\s*(.+)$", board)
        self.assertEqual(fragments.split().count("$(DEVICE_PATH)/configs/" + path), 1)
        root = ET.parse(ROOT / "configs" / path).getroot()
        self.assertEqual((root.tag, root.get("type")), ("manifest", "device"))
        hals = root.findall("hal")
        self.assertCountEqual([hal.findtext("name") for hal in hals], expected.keys())
        for hal in hals:
            self.assertEqual(hal.get("format"), "hidl")
            self.assertEqual(hal.findtext("transport"), "hwbinder")
            self.assertCountEqual([node.text for node in hal.findall("fqname")],
                                  expected[hal.findtext("name")])

    def test_dms_registration(self):
        dms = "vendor.dolby.hardware.dms"
        self.assert_hidl_fragment("audio/dolby.xml", {dms: ["@2.0::IDms/default"]})
        matrix = ET.parse(ROOT / "configs/vintf/framework_compatibility_matrix.xml")
        hal, = matrix.findall(f"hal[name='{dms}']")
        self.assertEqual((hal.get("format"), hal.get("optional")), ("hidl", "true"))
        self.assertEqual(hal.findtext("version"), "2.0")
        interface, = hal.findall("interface")
        self.assertEqual((interface.findtext("name"), interface.findtext("instance")), ("IDms", "default"))

    def test_dap_and_platform_effects(self):
        audio = ROOT / "configs/audio/audio.mk"
        self.assertEqual(make_values(audio, "PRODUCT_PACKAGES").count("libsqlite.vendor"), 1)
        self.assertNotIn("use_aosp_audio_effects_config", audio.read_text())
        self.assertNotIn("aosp_audio_effects.xml", audio.read_text())
        copies = make_values(audio, "PRODUCT_COPY_FILES")
        dest = ":vendor/etc/audio_effects.xml"
        self.assertEqual([c for c in copies if c.endswith(dest)],
                         ["device/lenovo/J706F/configs/audio/audio_effects.xml" + dest])
        root = ET.parse(audio.with_name("audio_effects.xml")).getroot()
        ns = "{http://schemas.android.com/audio/audio_effects_conf/v2_0}"
        self.assertEqual((root.tag, root.get("version")), (ns + "audio_effects_conf", "2.0"))
        libraries = root.findall(f"{ns}libraries/{ns}library")
        effects = root.findall(f"{ns}effects/{ns}effect")
        self.assertCountEqual([e.get("name") for e in effects], [
            "bassboost", "virtualizer", "equalizer", "volume", "reverb_env_aux", "reverb_env_ins",
            "reverb_pre_aux", "reverb_pre_ins", "visualizer", "downmix", "loudness_enhancer",
            "dynamics_processing", "haptic_generator", "dap",
        ])
        self.assertCountEqual([lib.get("name") for lib in libraries], {e.get("library") for e in effects})
        dap, = [lib for lib in libraries if lib.get("name") == "dap"]
        self.assertEqual(dap.get("path"), "libswdap.so")
        effect, = [e for e in effects if e.get("library") == "dap"]
        self.assertEqual((effect.get("name"), effect.get("uuid")),
                         ("dap", "9d4921da-8225-4f29-aefa-39537a04bcaa"))
        # ROW registers DAP without forcing it on a stream.
        self.assertEqual(root.findall(f".//{ns}apply[@effect='dap']"), [])

    def test_dms_policy(self):
        policy = ROOT / "sepolicy/vendor"
        self.assertIn(["vendor.dolby.hardware.dms::IDms", "u:object_r:hal_dms_hwservice:s0"],
                      commands(policy / "hwservice_contexts"))
        contexts = commands(policy / "file_contexts")
        for path, label in (
                ("/vendor/bin/hw/vendor.dolby.hardware.dms@2.0-service", "hal_dms_default_exec"),
                ("/data/vendor/dolby", "vendor_dolby_data_file"),
                ("/data/vendor/dolby/dax_sqlite3.db", "vendor_dolby_data_file")):
            self.assertEqual([row[-1] for row in contexts if re.fullmatch(row[0], path)],
                             [f"u:object_r:{label}:s0"])
        rules = [" ".join(row) for row in commands(policy / "hal_dms.te")]
        for rule in ("hal_attribute(dms)", "init_daemon_domain(hal_dms_default)",
                     "hal_server_domain(hal_dms_default, hal_dms)",
                     "hal_attribute_hwservice(hal_dms, hal_dms_hwservice)",
                     "hal_client_domain(hal_audio_default, hal_dms)",
                     "binder_call(hal_dms_client, hal_dms_server)",
                     "binder_call(hal_dms_server, hal_dms_client)"):
            self.assertIn(rule, rules)
        self.assertCountEqual([r.split()[1:3] for r in rules if r.startswith("allow ")], [
            ["vendor_init", "vendor_dolby_data_file:dir"],
            ["hal_dms_default", "vendor_dolby_data_file:dir"],
            ["hal_dms_default", "vendor_dolby_data_file:file"],
        ])

    def test_row_board_services(self):
        expected = {"vendor/bin/msm_irqbalance", "vendor/etc/msm_irqbalance.conf",
                    "vendor/lib64/libsensorcal.so"}
        for group, hal, interfaces in (
                ("peripherals", "alarm", ["IAlarm"]),
                ("peripherals", "sensorscalibrate", ["ISensorsCalibrate"]),
                ("security", "qteeconnector", ["IAppConnector", "IGPAppConnector"])):
            name = "vendor.qti.hardware." + hal
            self.assert_hidl_fragment(f"{group}/{hal}.xml", {
                name: [f"@1.0::{interface}/default" for interface in interfaces]})
            expected.update({f"vendor/bin/hw/{name}@1.0-service", f"vendor/etc/init/{name}@1.0-service.rc",
                             f"vendor/lib64/{name}@1.0.so", f"vendor/lib64/hw/{name}@1.0-impl.so"})
        self.assertFalse(expected - PINS)
        rc = commands(ROOT / "rootdir/etc/init.qcom.rc")
        self.assertIn(["service", "vendor.msm_irqbalance", "/vendor/bin/msm_irqbalance",
                       "-f", "/vendor/etc/msm_irqbalance.conf"], rc)
        self.assertIn(["start", "vendor.msm_irqbalance"], rc)

    def test_power_off_alarm_is_charger_only(self):
        self.assertIn("vendor/bin/power_off_alarm", PINS)
        service = "vendor.power_off_alarm"
        rows = commands(ROOT / "rootdir/etc/init.qcom.rc")
        start = rows.index(["service", service, "/vendor/bin/power_off_alarm"])
        options = []
        for row in rows[start + 1:]:
            if row[0] in ("service", "on", "import"):
                break
            options.append(row)
        self.assertCountEqual(options, [["class", "charger"], ["user", "root"], ["group", "system"],
                                        ["capabilities", "WAKE_ALARM"], ["disabled"], ["oneshot"]])
        actions = []
        for path in ROOT.rglob("*.rc"):
            trigger = None
            for row in commands(path):
                if row[0] in ("on", "service"):
                    trigger = row
                elif service in row:
                    actions.append((trigger, row))
        self.assertCountEqual(actions, [(["on", "charger"], ["start", service]),
                                       (["on", "property:sys.shutdown.requested=*"], ["stop", service])])

    def test_display_color_manifest(self):
        props = make_values(ROOT / "device.mk", "PRODUCT_SYSTEM_PROPERTIES")
        for key, value in (("has_wide_color_display", "true"), ("has_HDR_display", "true"),
                           ("use_color_management", "true"), ("wcg_composition_dataspace", "143261696"),
                           ("protected_contents", "true"), ("max_frame_buffer_acquired_buffers", "3")):
            self.assertIn(f"ro.surface_flinger.{key}={value}", props)
        self.assertIn("debug.sf.predict_hwc_composition_strategy=1", props)
        vendor = make_values(ROOT / "device.mk", "PRODUCT_VENDOR_PROPERTIES")
        self.assertIn("vendor.gralloc.disable_ubwc=0", vendor)
        self.assertIn("vendor.display.disable_skip_validate=0", vendor)
        self.assert_hidl_fragment("peripherals/display_color.xml", {
            "vendor.display.color": ["@1.3::IDisplayColor/default"],
            "vendor.display.postproc": ["@1.0::IDisplayPostproc/default"],
        })

    def test_fingerprint_registration(self):
        config = ET.parse(ROOT / "overlay/frameworks/base/core/res/res/values/config.xml")
        sensors = config.findall("string-array[@name='config_biometric_sensors']/item")
        self.assertIn("0:2:15", [item.text for item in sensors])
        self.assertEqual(config.findtext("bool[@name='config_is_powerbutton_fps']"), "true")
        goodix = "vendor.goodix.hardware.biometrics.fingerprint"
        android = "android.hardware.biometrics.fingerprint"
        interfaces = ["IGoodixFingerprintDaemon", "IGoodixFingerprintDaemonExt"]
        self.assert_hidl_fragment("peripherals/fingerprint.xml", {
            android: ["@2.1::IBiometricsFingerprint/default"],
            goodix: [f"@2.1::{name}/default" for name in interfaces],
        })
        packages = make_values(PERIPHERALS / "peripherals.mk", "PRODUCT_PACKAGES")
        for module in (android + "@2.1.vendor", goodix + "@2.1.vendor"):
            self.assertEqual(packages.count(module), 1)
        self.assertIn(
            "device/lenovo/J706F/configs/peripherals/init.j706f.fingerprint.rc:"
            "vendor/etc/init/init.j706f.fingerprint.rc",
            make_values(PERIPHERALS / "peripherals.mk", "PRODUCT_COPY_FILES"),
        )
        matrix = "configs/vintf/framework_compatibility_matrix.xml"
        self.assertIn(["DEVICE_FRAMEWORK_COMPATIBILITY_MATRIX_FILE", "+=", "$(DEVICE_PATH)/" + matrix],
                      commands(ROOT / "BoardConfig.mk"))
        doc = ET.parse(ROOT / matrix).getroot()
        self.assertEqual((doc.tag, doc.get("type")), ("compatibility-matrix", "framework"))
        hal, = doc.findall(f"hal[name='{goodix}']")
        self.assertEqual((hal.get("format"), hal.get("optional")), ("hidl", "true"))
        self.assertEqual((hal.findtext("name"), hal.findtext("version")), (goodix, "2.1"))
        self.assertCountEqual([(i.findtext("name"), i.findtext("instance")) for i in hal.findall("interface")],
                              [(name, "default") for name in interfaces])
        contexts = commands(ROOT / "sepolicy/vendor/hwservice_contexts")
        for name in interfaces:
            self.assertIn([goodix + "::" + name, "u:object_r:hal_fingerprint_hwservice:s0"], contexts)

    def test_widevine_service(self):
        self.assert_hidl_fragment("security/drm_widevine.xml", {
            "android.hardware.drm": ["@1.3::ICryptoFactory/widevine", "@1.3::IDrmFactory/widevine"],
        })
        security = ROOT / "configs/security"
        packages = make_values(security / "security.mk", "PRODUCT_PACKAGES")
        self.assertEqual(packages.count("libcrypto_j706f_wv_shim"), 1)
        rows = commands(security / "init.j706f.widevine.rc")
        self.assertEqual(rows[:3], [
            ["on", "post-fs-data"],
            ["mkdir", "/data/vendor/mediadrm", "0770", "media", "mediadrm"],
            ["service", "vendor.drm-widevine-hal-1-3", "/vendor/bin/hw/android.hardware.drm@1.3-service.widevine"],
        ])
        factories = [["interface", f"android.hardware.drm@1.{minor}::{name}", "widevine"]
                     for minor in range(4) for name in ("ICryptoFactory", "IDrmFactory")]
        self.assertCountEqual(rows[3:], factories + [
            ["class", "hal"], ["user", "media"], ["group", "media", "mediadrm", "drmrpc", "system"]])

    def test_cbs_initializer(self):
        shim = ROOT / "configs/security/wv_shim"
        bp = (shim / "Android.bp").read_text()
        for field in ('cc_library_shared {', 'name: "libcrypto_j706f_wv_shim"', 'vendor: true',
                      'compile_multilib: "64"', 'srcs: ["cbs_init.c"]', 'stl: "none"',
                      'cflags: ["-fvisibility=hidden"]'):
            self.assertIn(field, bp)

        class CBS(ctypes.Structure):
            _fields_ = [("data", ctypes.c_void_p), ("len", ctypes.c_size_t)]

        with tempfile.TemporaryDirectory() as tmp:
            so = str(Path(tmp) / "shim.so")
            subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-fvisibility=hidden",
                            str(shim / "cbs_init.c"), "-o", so], check=True)
            init = ctypes.CDLL(so).CBS_init
            init.argtypes = [ctypes.POINTER(CBS), ctypes.c_void_p, ctypes.c_size_t]
            init.restype = None
            cbs = CBS()
            buf = ctypes.create_string_buffer(b"test")
            for address, size in [(ctypes.addressof(buf), 4), (None, 0)]:
                init(ctypes.byref(cbs), address, size)
                self.assertEqual((cbs.data, cbs.len), (address, size))

    def test_charging_and_service_installation(self):
        for folder, service in (("power", "hvdcp"), ("security", "widevine")):
            mk = ROOT / "configs" / folder / (folder + ".mk")
            rc = f"init.j706f.{service}.rc"
            copy = f"device/lenovo/J706F/configs/{folder}/{rc}:vendor/etc/init/{rc}"
            self.assertEqual(make_values(mk, "PRODUCT_COPY_FILES").count(copy), 1)
        power = ROOT / "configs/power"
        properties = make_values(power / "power.mk", "PRODUCT_VENDOR_PROPERTIES")
        self.assertEqual([p for p in properties if p.startswith("persist.vendor.chg.max_volt_mv=")],
                         ["persist.vendor.chg.max_volt_mv=11000"])

    def test_charge_policy_lifecycle(self):
        power = ROOT / "configs/power"
        contexts = commands(ROOT / "sepolicy/vendor/property_contexts")
        for name in ("ready", "present"):
            self.assertIn([f"vendor.j706f.hvdcp.{name}", f"u:object_r:vendor_j706f_hvdcp_{name}_prop:s0",
                           "exact", "bool"], contexts)
        self.assertIn(["init.svc.vendor.hvdcp_opti", "u:object_r:vendor_j706f_hvdcp_status_prop:s0",
                       "exact", "string"], contexts)
        self.assertEqual(commands(power / "init.j706f.hvdcp.rc"), [
            ["on", "post-fs-data"],
            ["mkdir", "/data/vendor/hvdcp_opti", "0700", "system", "system"],
            ["setprop", "vendor.j706f.hvdcp.ready", "1"],
            ["service", "vendor.hvdcp_opti", "/vendor/bin/hvdcp_opti"],
            ["class", "main"], ["disabled"], ["gentle_kill"],
            ["user", "system"], ["group", "system", "wakelock"],
            ["capabilities", "BLOCK_SUSPEND", "WAKE_ALARM"],
            ["on", "property:vendor.j706f.hvdcp.ready=1", "&&", "property:vendor.j706f.hvdcp.present=1"],
            ["start", "vendor.hvdcp_opti"],
            ["on", "property:vendor.j706f.hvdcp.present=0"],
            ["stop", "vendor.hvdcp_opti"],
        ])
        persist, = [r for r in commands(ROOT / "rootdir/etc/fstab.qcom") if r[1] == "/mnt/vendor/persist"]
        self.assertEqual(persist[0], "/dev/block/by-name/persist")
        self.assertTrue({"ro", "noload"} <= set(persist[3].split(",")))
        self.assertNotIn("rw", persist[3].split(","))

    def test_goodix_drm_and_charging_permissions(self):
        nodes = commands(ROOT / "rootdir/etc/ueventd.rc")
        self.assertIn(["/dev/goodix_fp", "0660", "system", "system"], nodes)
        self.assertIn(["/dev/qce", "0660", "system", "drmrpc"], nodes)
        policy = ROOT / "sepolicy/vendor"
        contexts = commands(policy / "file_contexts")
        self.assertIn(["/dev/goodix_fp", "u:object_r:vendor_j706f_goodix_device:s0"], contexts)
        self.assertIn(["/data/vendor/hvdcp_opti(/.*)?", "u:object_r:vendor_j706f_hvdcp_data:s0"], contexts)
        rules = {
            "hal_fingerprint_default": [
                "type vendor_j706f_goodix_device, dev_type;",
                "allow hal_fingerprint_default vendor_j706f_goodix_device:chr_file rw_file_perms;",
                "allow hal_fingerprint_default tee_device:chr_file { getattr ioctl map open read write };",
                "allow hal_fingerprint_default firmware_file:dir { getattr open read search };",
                "allow hal_fingerprint_default firmware_file:file { getattr map open read };",
                "allow hal_fingerprint_default self:netlink_socket create_socket_perms_no_ioctl;",
                "allow hal_fingerprint_default uhid_device:chr_file rw_file_perms;",
                "allow hal_fingerprint_default input_device:dir r_dir_perms;",
                "allow hal_fingerprint_default input_device:chr_file rw_file_perms;",
            ],
            "drm_widevine": [
                "allow vendor_hal_drm_widevine firmware_file:dir { getattr open read search };",
                "allow vendor_hal_drm_widevine firmware_file:file { getattr map open read };",
            ],
            "hvdcp": [
                "type vendor_j706f_hvdcp_data, file_type, data_file_type;",
                "allow vendor_init vendor_j706f_hvdcp_data:dir create_dir_perms;",
                "allow vendor_hvdcp vendor_data_file:dir search;",
                "allow vendor_hvdcp vendor_j706f_hvdcp_data:dir rw_dir_perms;",
                "allow vendor_hvdcp vendor_j706f_hvdcp_data:file create_file_perms;",
                "vendor_internal_prop(vendor_j706f_hvdcp_ready_prop)",
                "vendor_internal_prop(vendor_j706f_hvdcp_present_prop)",
                "vendor_internal_prop(vendor_j706f_hvdcp_status_prop)",
                "set_prop(vendor_init, vendor_j706f_hvdcp_ready_prop)",
                "set_prop(hal_health_default, vendor_j706f_hvdcp_present_prop)",
                "get_prop(hal_health_default, vendor_j706f_hvdcp_status_prop)",
            ],
        }
        for name, expected in rules.items():
            self.assertCountEqual([" ".join(r) for r in commands(policy / (name + ".te"))], expected)
        self.assertIn("# Goodix HAL receives touch IRQs and display blank events over NETLINK_TEST (25).",
                      (policy / "hal_fingerprint_default.te").read_text())

    def test_clearkey_manifest_and_modules(self):
        self.assert_hidl_fragment("security/drm_clearkey.xml", {
            "android.hardware.drm": ["@1.3::ICryptoFactory/clearkey", "@1.3::IDrmFactory/clearkey"],
        })
        security = ROOT / "configs/security/security.mk"
        packages = make_values(security, "PRODUCT_PACKAGES")
        for minor in range(4):
            self.assertEqual(packages.count(f"android.hardware.drm@1.{minor}.vendor"), 1)
        props = make_values(security, "PRODUCT_VENDOR_PROPERTIES")
        self.assertEqual([p for p in props if p.startswith("drm.service.enabled=")],
                         ["drm.service.enabled=true"])

    def test_primary_audio_profiles(self):
        policy = ET.parse(ROOT / "configs/audio/audio_policy_configuration.xml")
        self.assertEqual(policy.getroot().get("version"), "7.0")
        # Route source names still use commas. Profile and mix port lists use whitespace.
        for node in policy.findall(".//profile") + policy.findall(".//mixPort"):
            for key, value in node.attrib.items():
                with self.subTest(tag=node.tag, attribute=key, value=value):
                    self.assertNotRegex(value, r"[,|]")
                    if key in ("samplingRates", "channelMasks", "flags"):
                        self.assertTrue(value.split())
                        self.assertEqual(value, " ".join(value.split()))
        ports = policy.findall("modules/module[@name='primary']/mixPorts/mixPort")
        self.assertCountEqual([port.get("name") for port in ports],
                              ["primary output", "primary input", "deep_buffer", "compressed_offload",
                               "voip_rx", "voip_tx"])
        voice_rates = "8000 16000 32000 48000"
        for name, role, flag, fmt, rates, channels in (
                ("deep_buffer", "source", "OUTPUT_FLAG_DEEP_BUFFER", "24_BIT_PACKED", "44100 48000", "OUT_STEREO"),
                ("voip_rx", "source", "OUTPUT_FLAG_VOIP_RX", "16_BIT", voice_rates, "OUT_STEREO"),
                ("voip_tx", "sink", "INPUT_FLAG_VOIP_TX", "16_BIT", voice_rates, "IN_MONO")):
            port, = [node for node in ports if node.get("name") == name]
            self.assertEqual((port.get("role"), port.get("flags")), (role, "AUDIO_" + flag))
            profile, = port.findall("profile")
            self.assertEqual(profile.attrib, {"name": "", "format": "AUDIO_FORMAT_PCM_" + fmt,
                                              "samplingRates": rates, "channelMasks": "AUDIO_CHANNEL_" + channels})
        mic, = [node for node in ports if node.get("name") == "primary input"]
        self.assertEqual(mic.get("role"), "sink")
        self.assertCountEqual([(p.get("format"), p.get("samplingRates"), p.get("channelMasks"))
                               for p in mic.findall("profile")], [
            ("AUDIO_FORMAT_PCM_16_BIT", "48000", "AUDIO_CHANNEL_IN_MONO"),
            ("AUDIO_FORMAT_PCM_8_24_BIT", "8000 11025 12000 16000 22050 24000 32000 44100 48000",
             "AUDIO_CHANNEL_IN_MONO AUDIO_CHANNEL_IN_STEREO AUDIO_CHANNEL_IN_FRONT_BACK AUDIO_CHANNEL_INDEX_MASK_3")])

    def test_compressed_offload_profiles(self):
        policy = ET.parse(ROOT / "configs/audio/audio_policy_configuration.xml")
        port, = policy.findall("modules/module[@name='primary']/mixPorts/mixPort[@name='compressed_offload']")
        self.assertEqual(port.get("role"), "source")
        self.assertCountEqual(port.get("flags").split(), [
            "AUDIO_OUTPUT_FLAG_DIRECT", "AUDIO_OUTPUT_FLAG_COMPRESS_OFFLOAD", "AUDIO_OUTPUT_FLAG_NON_BLOCKING"])
        self.assertCountEqual([(p.get("format"), p.get("samplingRates"), p.get("channelMasks"))
                               for p in port.findall("profile")],
                              [("AUDIO_FORMAT_" + codec, "44100 48000", "AUDIO_CHANNEL_OUT_STEREO")
                               for codec in ("MP3", "AAC_LC", "AAC_HE_V1", "AAC_HE_V2")])

    def test_displayport_audio_route(self):
        audio = ROOT / "configs/audio"
        policy = ET.parse(audio / "audio_policy_configuration.xml")
        primary, = policy.findall("modules/module[@name='primary']")
        self.assertCountEqual([n.text for n in primary.findall("attachedDevices/item")],
                              ["Speaker", "Built-In Mic"])
        self.assertEqual(primary.findtext("defaultOutputDevice"), "Speaker")
        port, = primary.findall("devicePorts/devicePort[@type='AUDIO_DEVICE_OUT_AUX_DIGITAL']")
        self.assertEqual((port.get("tagName"), port.get("role")), ("DisplayPort", "sink"))
        output, = primary.findall("mixPorts/mixPort[@name='primary output']")
        self.assertEqual(output.get("role"), "source")
        profile, = port.findall("profile")
        self.assertEqual(profile.attrib, {"name": "", "format": "AUDIO_FORMAT_PCM_16_BIT",
                                          "samplingRates": "48000", "channelMasks": "AUDIO_CHANNEL_OUT_STEREO"})
        self.assertIn(profile.attrib, [p.attrib for p in output.findall("profile")])
        routes = [(r.get("type"), r.get("sink"), r.get("sources")) for r in primary.findall("routes/route")]
        self.assertCountEqual(routes, [("mix", "DisplayPort", "primary output,compressed_offload"),
                                       ("mix", "Speaker", "primary output,deep_buffer,compressed_offload,voip_rx"),
                                       ("mix", "BT SCO", "primary output,voip_rx"),
                                       ("mix", "BT SCO Headset", "primary output,voip_rx"),
                                       ("mix", "BT SCO Car Kit", "primary output,voip_rx"),
                                       ("mix", "voip_tx", "Built-In Mic,BT SCO Headset Mic"),
                                       ("mix", "primary input", "Built-In Mic,BT SCO Headset Mic")])
        includes = policy.findall("modules/{http://www.w3.org/2001/XInclude}include")
        self.assertCountEqual([node.get("href") for node in includes], [
            "bluetooth_audio_policy_configuration_7_0.xml", "usb_audio_policy_configuration.xml",
            "r_submix_audio_policy_configuration.xml"])
        props = make_values(audio / "audio.mk", "PRODUCT_VENDOR_PROPERTIES")
        self.assertEqual([p for p in props if p.startswith("vendor.audio.feature.display_port.")],
                         ["vendor.audio.feature.display_port.enable=true"])

    def test_gnss_manifest_and_modules(self):
        board = (ROOT / "BoardConfig.mk").read_text()
        self.assertIn("$(DEVICE_PATH)/configs/peripherals/gnss.xml", board.split())
        hal, = ET.parse(PERIPHERALS / "gnss.xml").findall("hal")
        self.assertEqual(hal.get("format"), "hidl")
        self.assertEqual(hal.findtext("name"), "android.hardware.gnss")
        self.assertEqual(hal.findtext("transport"), "hwbinder")
        self.assertCountEqual([node.text for node in hal.findall("fqname")],
                              ["@1.1::IGnss/default", "@2.1::IGnss/default"])
        packages = make_values(PERIPHERALS / "peripherals.mk", "PRODUCT_PACKAGES")
        for interface, versions in (("gnss", ("1.0", "1.1", "2.0", "2.1")),
                                    ("gnss.measurement_corrections", ("1.0", "1.1")),
                                    ("gnss.visibility_control", ("1.0",)),
                                    ("health", ("1.0", "2.0", "2.1"))):
            for version in versions:
                self.assertEqual(packages.count(f"android.hardware.{interface}@{version}.vendor"), 1)
        copies = make_values(PERIPHERALS / "peripherals.mk", "PRODUCT_COPY_FILES")
        gps = "android.hardware.location.gps.xml"
        self.assertEqual(copies.count(f"frameworks/native/data/etc/{gps}:vendor/etc/permissions/{gps}"), 1)
        for name in ("init.j706f.gnss.rc", "init.j706f.hw-controls.rc"):
            copy = f"device/lenovo/J706F/configs/peripherals/{name}:vendor/etc/init/{name}"
            self.assertEqual(copies.count(copy), 1)

    def test_location_service_and_diag_group(self):
        rows = commands(PERIPHERALS / "init.j706f.gnss.rc")
        dirs = ["/data/vendor/location" + sub for sub in ("", "/mq", "/xtwifi")]
        dirs.extend("/dev/socket/location" + sub for sub in ("", "/mq", "/xtra", "/dgnss"))
        self.assertEqual(rows[0], ["on", "post-fs-data"])
        self.assertEqual(rows[1:8], [["mkdir", path, "0770", "gps", "gps"] for path in dirs])
        self.assertEqual(rows[8:], [
            ["service", "loc_launcher", "/vendor/bin/loc_launcher"],
            ["class", "late_start"], ["user", "gps"], ["group", "gps"],
            ["capabilities", "SETUID", "SETGID"]])
        audio = ROOT / "configs/audio"
        self.assertIn("include $(DEVICE_PATH)/configs/audio/BoardConfigAudio.mk",
                      (ROOT / "BoardConfig.mk").read_text())
        self.assertIn("/configs/audio/config.fs",
                      make_values(audio / "BoardConfigAudio.mk", "TARGET_FS_CONFIG_GEN"))
        self.assertRegex((audio / "config.fs").read_text(), r"(?m)^\[AID_VENDOR_QTI_DIAG\]\nvalue: 2901$")

    def test_hardware_controls_and_labels(self):
        touch = "/devices/platform/goodix_ts.0/"
        panel = "/devices/platform/soc/ae00000.qcom,mdss_mdp/backlight/panel0-backlight/hbm"
        battery = ("/devices/platform/soc/c440000.qcom,spmi/spmi-0/spmi0-00/"
                   "c440000.qcom,spmi:qcom,pm6150@0:qcom,qpnp-smb5/power_supply/battery/")
        supply = "/sys/class/power_supply/battery/"
        routes = {
            "gesture.dclick": ("/sys" + touch + "gesture/enable", touch + "gesture/enable"),
            "hbm.enable": ("/sys/class/backlight/panel0-backlight/hbm", panel),
            "pen.writemode": ("/sys" + touch + "writemode", touch + "writemode"),
            "battery.enable_charge": (supply + "charging_enabled", battery + "charging_enabled"),
            "battery.enable_supply": (supply + "input_suspend", battery + "input_suspend"),
        }
        rows = commands(PERIPHERALS / "init.j706f.hw-controls.rc")
        self.assertEqual(rows[:2], [["on", "boot"], ["write", routes["gesture.dclick"][0], "0"]])
        rows = rows[2:]
        self.assertEqual(len(rows), 4 * len(routes))
        self.assertCountEqual(list(zip(rows[::2], rows[1::2])), [
            (["on", f"property:vendor.j706f.{key}={bit}"], ["write", path, bit])
            for key, (path, _) in routes.items() for bit in ("0", "1")])
        policy = ROOT / "sepolicy/vendor"
        prop = "u:object_r:vendor_j706f_control_prop:s0"
        label = "u:object_r:vendor_j706f_sysfs_control:s0"
        self.assertCountEqual([r for r in commands(policy / "property_contexts") if prop in r],
                              [["vendor.j706f." + key, prop, "exact", "enum", "0", "1"]
                               for key in routes])
        self.assertCountEqual([r for r in commands(policy / "genfs_contexts") if label in r],
                              [["genfscon", "sysfs", path, label] for key, (_, path) in routes.items()
                               if key not in ("gesture.dclick", "battery.enable_charge")])
        charge = "u:object_r:vendor_j706f_sysfs_charging:s0"
        self.assertEqual([r for r in commands(policy / "genfs_contexts") if charge in r],
                         [["genfscon", "sysfs", battery + "charging_enabled", charge],
                          ["genfscon", "sysfs", battery + "fast_charge_mode", charge]])
        pattern, = [r[0] for r in commands(policy / "file_contexts") if label in r]
        self.assertIsNotNone(re.fullmatch(pattern, "/sys" + panel))
        self.assertIsNone(re.fullmatch(pattern, "/sys" + panel.replace("/hbm", "/brightness")))
        rules = (policy / "hw_controls.te").read_text()
        self.assertIn("vendor_internal_prop(vendor_j706f_control_prop)", rules)
        self.assertIn("set_prop(vendor_init, vendor_j706f_control_prop)", rules)
        self.assertIn("type vendor_j706f_sysfs_control, fs_type, sysfs_type;", rules)
        self.assertIn("allow vendor_init vendor_j706f_sysfs_control:file { open write };", rules)
        power_mk = ROOT / "configs/power/power.mk"
        self.assertIn("vendor.lineage.health-service.default",
                      make_values(power_mk, "PRODUCT_PACKAGES"))
        lines = {line.strip() for line in power_mk.read_text().splitlines()}
        for call in (
                "$(call soong_config_set,lineage_health,charging_control_charging_path,/sys/class/power_supply/battery/charging_enabled)",
                "$(call soong_config_set,lineage_health,charging_control_charging_enabled,1)",
                "$(call soong_config_set,lineage_health,charging_control_charging_disabled,0)",
                "$(call soong_config_set_bool,lineage_health,charging_control_supports_bypass,true)",
                "$(call soong_config_set_bool,lineage_health,charging_control_supports_toggle,true)",
                "$(call soong_config_set_bool,lineage_health,charging_control_supports_deadline,false)",
                "$(call soong_config_set_bool,lineage_health,charging_control_supports_limit,false)",
                "$(call soong_config_set,lineage_health,fast_charge_node,/sys/class/power_supply/battery/fast_charge_mode)",
                "$(call soong_config_set,lineage_health,fast_charge_value_none,0)",
                "$(call soong_config_set,lineage_health,fast_charge_value_fast_charge,1)",
                "$(call soong_config_set,lineage_health,fast_charge_value_super_fast_charge,2)"):
            self.assertIn(call, lines)
        power_rc = commands(ROOT / "configs/power/init.j706f.power.rc")
        for path in (supply + "charging_enabled", supply + "fast_charge_mode"):
            self.assertIn(["chown", "system", "system", path], power_rc)
            self.assertIn(["chmod", "0664", path], power_rc)
        te = "\n".join(path.read_text() for path in policy.glob("*.te"))
        self.assertIn("allow hal_lineage_health_default vendor_sysfs_battery_supply:dir search;", te)
        self.assertIn("allow hal_lineage_health_default vendor_j706f_sysfs_charging:file rw_file_perms;",
                      te)

    def test_rotation_and_double_tap(self):
        props = make_values(ROOT / "configs/audio/audio.mk", "PRODUCT_VENDOR_PROPERTIES")
        self.assertEqual(props.count("ro.audio.monitorRotation=true"), 1)
        self.assertIn("vendor.audio.feature.spkr_prot.enable=true", props)
        values = ROOT / "overlay/frameworks/base/core/res/res/values"
        self.assertEqual([node.text for xml in values.glob("*.xml")
                          for node in ET.parse(xml).findall("bool[@name='config_supportDoubleTapWake']")],
                         ["true"])

    def test_wifi_product_overlay(self):
        wifi = ROOT / "configs/wifi"
        rro = wifi / "WifiResJ706F"
        self.assertEqual(make_values(wifi / "wifi.mk", "PRODUCT_PACKAGES").count(rro.name), 1)
        bp = (rro / "Android.bp").read_text()
        self.assertRegex(bp, r'runtime_resource_overlay\s*\{[^}]*name:\s*"WifiResJ706F"')
        self.assertIn("product_specific: true", bp)
        android = "{http://schemas.android.com/apk/res/android}"
        overlay, = ET.parse(rro / "AndroidManifest.xml").findall("overlay")
        self.assertEqual(overlay.get(android + "targetPackage"), "com.android.wifi.resources")
        self.assertEqual(overlay.get(android + "targetName"), "WifiCustomization")
        self.assertEqual(overlay.get(android + "isStatic"), "true")
        names = ("config_wifi5ghzSupport", "config_wifiSoftap5ghzSupported",
                 "config_wifi_softap_acs_supported", "config_wifi_softap_ieee80211ac_supported",
                 "config_wifi_softap_sae_supported", "config_wifiAdjustPollRssiIntervalEnabled")
        entries = ET.parse(rro / "res/values/config.xml").getroot()
        self.assertCountEqual([(e.tag, e.get("name"), e.text) for e in entries],
                              [("bool", name, "true") for name in names])
