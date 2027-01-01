# SPDX-License-Identifier: Apache-2.0
"""Contracts for the scoped J706F Lineage 24 feature patches."""
import json
from pathlib import Path
import subprocess
import unittest
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]


def make_values(name, variable):
    script = f"""LOCAL_PATH := device/lenovo/J706F
TARGET_COPY_OUT_VENDOR := vendor
include {name}
all:
\t@printf '%s\\n' '$({variable})'
"""
    return subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-"],
                          input=script, text=True, capture_output=True, check=True).stdout.split()


def points(node):
    return [tuple(map(int, point.text.split(","))) for point in node.findall("point")]


class DevicePatches(unittest.TestCase):
    def test_aperture_aux_camera_overlay(self):
        overlay = (TREE / "overlay-lineage/packages/apps/Aperture/app/src/main/"
                           "res/values/config.xml")
        root = ET.parse(overlay).getroot()
        self.assertEqual(root.tag, "resources")
        self.assertEqual(root.findtext("bool[@name='config_enableAuxCameras']"), "true")
        ignored = root.find("string-array[@name='config_ignoredAuxCameraIds']")
        self.assertEqual(ignored.get("translatable"), "false")
        self.assertEqual([item.text for item in ignored.findall("item")], ["3"])

    def test_systemui_tof_proximity_hysteresis(self):
        root = ET.parse(TREE / "overlay/frameworks/base/packages/SystemUI/res/values/config.xml")
        sensor = root.find("string[@name='proximity_sensor_type']")
        self.assertEqual(sensor.text, "android.sensor.proximity")
        self.assertEqual(sensor.get("translatable"), "false")
        for suffix, cm in (("", 5.0), ("_latch", 8.0)):
            item = root.find(f"item[@name='proximity_sensor_threshold{suffix}']")
            self.assertEqual((item.get("format"), item.get("type"), item.get("translatable")),
                             ("float", "dimen", "false"))
            self.assertEqual(float(item.text), cm)

    def test_systemui_keyguard_avatar_dimens(self):
        for folder in ("values", "values-sw600dp"):
            path = (TREE / "overlay/frameworks/base/packages/SystemUI/res" / folder
                    / "dimens.xml")
            root = ET.parse(path).getroot()
            self.assertEqual(root.tag, "resources")
            self.assertEqual(
                root.findtext("dimen[@name='multi_user_avatar_keyguard_size']"), "24dp")

    def test_haptics_and_long_press_home_overlay(self):
        config = ET.parse(TREE / "overlay/frameworks/base/core/res/res/values/config.xml")
        for name, expected in (
                ("config_virtualKeyVibePattern", ["0", "12"]),
                ("config_longPressVibePattern", ["0", "18"]),
                ("config_keyboardTapVibePattern", ["10"])):
            values = [item.text for item in
                      config.findall(f"integer-array[@name='{name}']/item")]
            self.assertEqual(values, expected)
        for name, tag, expected in (
                ("config_enableHapticTextHandle", "bool", "false"),
                ("config_defaultHapticFeedbackIntensity", "integer", "1"),
                ("config_defaultKeyboardVibrationIntensity", "integer", "1"),
                ("config_longPressOnHomeBehavior", "integer", "2"),
                ("config_searchAllEntrypointsEnabledDefault", "bool", "true")):
            self.assertEqual(config.findtext(f"{tag}[@name='{name}']"), expected)

        rc = [line.strip() for line in
              (TREE / "configs/peripherals/init.j706f.vibrator.rc").read_text().splitlines()]
        self.assertIn("on early-boot", rc)
        for command in (
                "chown system system /sys/class/leds/vibrator/vmax_mv",
                "write /sys/class/leds/vibrator/vmax_mv 2400"):
            self.assertIn(command, rc)

    def test_graphics_props_and_permission_xmls(self):
        vendor_props = make_values(TREE / "device.mk", "PRODUCT_VENDOR_PROPERTIES")
        self.assertEqual(vendor_props.count("ro.opengles.version=196610"), 1)
        copies = make_values(TREE / "device.mk", "PRODUCT_COPY_FILES")
        for name in (
                "android.hardware.opengles.aep.xml",
                "android.hardware.vulkan.level-1.xml",
                "android.hardware.vulkan.version-1_1.xml",
                "android.hardware.vulkan.compute-0.xml",
                "android.software.vulkan.deqp.level-2020-03-01.xml"):
            expected = f"frameworks/native/data/etc/{name}:vendor/etc/permissions/{name}"
            self.assertEqual(copies.count(expected), 1, name)
        tablet = ET.parse(TREE / "configs/permissions/tablet_core_hardware.xml")
        features = {feature.get("name") for feature in tablet.findall("feature")}
        self.assertIn("android.hardware.touchscreen.multitouch.jazzhand", features)

    def test_input_idc_hwui_cache_and_expensive_rendering(self):
        copies = make_values(TREE / "device.mk", "PRODUCT_COPY_FILES")
        for name in ("goodix_ts.idc", "goodix_ts_pen.idc"):
            props = (TREE / "configs/input" / name).read_text().splitlines()
            self.assertIn("touch.deviceType = touchScreen", props)
            self.assertIn("touch.orientationAware = 1", props)
            copy = f"device/lenovo/J706F/configs/input/{name}:vendor/usr/idc/{name}"
            self.assertEqual(copies.count(copy), 1)
        system_props = make_values(TREE / "device.mk", "PRODUCT_SYSTEM_PROPERTIES")
        for name, value in (
                ("ro.hwui.texture_cache_size", "72"),
                ("ro.hwui.layer_cache_size", "48"),
                ("ro.hwui.r_buffer_cache_size", "8"),
                ("ro.hwui.path_cache_size", "32"),
                ("ro.hwui.gradient_cache_size", "1"),
                ("ro.hwui.drop_shadow_cache_size", "6"),
                ("ro.hwui.texture_cache_flushrate", "0.4"),
                ("ro.hwui.text_small_cache_width", "1024"),
                ("ro.hwui.text_small_cache_height", "1024"),
                ("ro.hwui.text_large_cache_width", "2048"),
                ("ro.hwui.text_large_cache_height", "1024")):
            self.assertIn(f"{name}={value}", system_props)
        config = json.loads((TREE / "configs/power/powerhint.json").read_text())
        actions = [action for action in config["Actions"]
                   if action["PowerHint"] == "EXPENSIVE_RENDERING"]
        for node, value in (("LittleMin", "1708800"), ("BigMin", "1939200")):
            self.assertIn({"PowerHint": "EXPENSIVE_RENDERING", "Node": node,
                           "Duration": 240, "Value": value}, actions)

    def test_audio_volume_tables(self):
        audio = TREE / "configs/audio"
        defaults = ET.parse(audio / "default_volume_tables.xml").getroot()
        self.assertEqual(defaults.tag, "volumes")
        refs = {node.get("name"): node for node in defaults.findall("reference")}
        self.assertEqual(set(refs), {
            "FULL_SCALE_VOLUME_CURVE", "SILENT_VOLUME_CURVE",
            "DEFAULT_SYSTEM_VOLUME_CURVE", "DEFAULT_MEDIA_VOLUME_CURVE",
            "DEFAULT_DEVICE_CATEGORY_HEADSET_VOLUME_CURVE",
            "DEFAULT_DEVICE_CATEGORY_SPEAKER_VOLUME_CURVE",
            "DEFAULT_DEVICE_CATEGORY_EARPIECE_VOLUME_CURVE",
            "DEFAULT_DEVICE_CATEGORY_EXT_MEDIA_VOLUME_CURVE",
            "DEFAULT_HEARING_AID_VOLUME_CURVE",
            "DEFAULT_NON_MUTABLE_VOLUME_CURVE",
            "DEFAULT_NON_MUTABLE_HEADSET_VOLUME_CURVE",
            "DEFAULT_NON_MUTABLE_SPEAKER_VOLUME_CURVE",
            "DEFAULT_NON_MUTABLE_EARPIECE_VOLUME_CURVE",
            "DEFAULT_NON_MUTABLE_EXT_VOLUME_CURVE",
            "DEFAULT_NON_MUTABLE_HEARING_AID_VOLUME_CURVE",
            "DEFAULT_ASSISTANT_VOLUME_CURVE",
            "DEFAULT_DEVICE_CATEGORY_HEADSET_ASSISTANT_VOLUME_CURVE",
        })
        self.assertEqual(points(refs["DEFAULT_SYSTEM_VOLUME_CURVE"]),
                         [(1, -3200), (33, -2400), (66, -1800), (100, -1200)])
        self.assertEqual(points(refs["DEFAULT_DEVICE_CATEGORY_SPEAKER_VOLUME_CURVE"]),
                         [(1, -5800), (20, -4200), (60, -2200), (100, -300)])
        self.assertEqual(points(refs["DEFAULT_NON_MUTABLE_SPEAKER_VOLUME_CURVE"]),
                         [(0, -5800), (20, -4200), (60, -2200), (100, -300)])
        unchanged = {
            "DEFAULT_MEDIA_VOLUME_CURVE": [(1, -5800), (20, -4000), (60, -1700), (100, 0)],
            "DEFAULT_DEVICE_CATEGORY_HEADSET_VOLUME_CURVE": [
                (1, -4950), (33, -3350), (66, -1700), (100, 0)],
            "DEFAULT_DEVICE_CATEGORY_EARPIECE_VOLUME_CURVE": [
                (1, -4950), (33, -3350), (66, -1700), (100, 0)],
            "DEFAULT_DEVICE_CATEGORY_EXT_MEDIA_VOLUME_CURVE": [
                (1, -5800), (20, -4000), (60, -2100), (100, -1000)],
            "DEFAULT_HEARING_AID_VOLUME_CURVE": [
                (1, -12700), (20, -8000), (60, -4000), (100, 0)],
            "DEFAULT_NON_MUTABLE_HEADSET_VOLUME_CURVE": [
                (0, -4950), (33, -3350), (66, -1700), (100, 0)],
            "DEFAULT_NON_MUTABLE_EARPIECE_VOLUME_CURVE": [
                (0, -4950), (33, -3350), (66, -1700), (100, 0)],
            "DEFAULT_NON_MUTABLE_EXT_VOLUME_CURVE": [
                (0, -5800), (20, -4000), (60, -2100), (100, -1000)],
            "DEFAULT_NON_MUTABLE_HEARING_AID_VOLUME_CURVE": [
                (0, -12700), (20, -8000), (60, -4000), (100, 0)],
        }
        for name, expected in unchanged.items():
            self.assertEqual(points(refs[name]), expected, name)

        volumes = ET.parse(audio / "audio_policy_volumes.xml").getroot()
        self.assertEqual(volumes.tag, "volumes")
        streams = {"AUDIO_STREAM_" + name for name in (
            "VOICE_CALL", "SYSTEM", "RING", "MUSIC", "ALARM", "NOTIFICATION",
            "BLUETOOTH_SCO", "ENFORCED_AUDIBLE", "DTMF", "TTS", "ACCESSIBILITY",
            "ASSISTANT", "REROUTING", "PATCH")}
        categories = {"DEVICE_CATEGORY_HEADSET", "DEVICE_CATEGORY_SPEAKER",
                      "DEVICE_CATEGORY_EARPIECE", "DEVICE_CATEGORY_EXT_MEDIA",
                      "DEVICE_CATEGORY_HEARING_AID"}
        entries = {(node.get("stream"), node.get("deviceCategory")): node
                   for node in volumes.findall("volume")}
        self.assertEqual(set(entries), {(stream, category) for stream in streams
                                        for category in categories})
        for node in entries.values():
            if node.get("ref"):
                self.assertIn(node.get("ref"), refs)

        def speaker(stream):
            return entries[("AUDIO_STREAM_" + stream, "DEVICE_CATEGORY_SPEAKER")]

        for stream, first in (("RING", 1), ("NOTIFICATION", 1), ("ALARM", 0)):
            self.assertEqual(points(speaker(stream)),
                             [(first, -3600), (33, -2600), (66, -1600), (100, -600)])
        self.assertEqual(speaker("SYSTEM").get("ref"), "DEFAULT_SYSTEM_VOLUME_CURVE")
        self.assertEqual(speaker("MUSIC").get("ref"),
                         "DEFAULT_DEVICE_CATEGORY_SPEAKER_VOLUME_CURVE")
        self.assertEqual(speaker("ACCESSIBILITY").get("ref"),
                         "DEFAULT_NON_MUTABLE_SPEAKER_VOLUME_CURVE")
        self.assertEqual(entries[("AUDIO_STREAM_RING", "DEVICE_CATEGORY_HEADSET")].get("ref"),
                         "DEFAULT_DEVICE_CATEGORY_HEADSET_VOLUME_CURVE")
        self.assertEqual(entries[("AUDIO_STREAM_RING", "DEVICE_CATEGORY_EARPIECE")].get("ref"),
                         "DEFAULT_DEVICE_CATEGORY_EARPIECE_VOLUME_CURVE")
        self.assertEqual(entries[("AUDIO_STREAM_RING", "DEVICE_CATEGORY_EXT_MEDIA")].get("ref"),
                         "DEFAULT_DEVICE_CATEGORY_EXT_MEDIA_VOLUME_CURVE")
        self.assertEqual(entries[("AUDIO_STREAM_RING", "DEVICE_CATEGORY_HEARING_AID")].get("ref"),
                         "DEFAULT_HEARING_AID_VOLUME_CURVE")

        copies = make_values(audio / "audio.mk", "PRODUCT_COPY_FILES")
        for name in ("audio_policy_volumes.xml", "default_volume_tables.xml"):
            expected = f"device/lenovo/J706F/configs/audio/{name}:vendor/etc/{name}"
            self.assertEqual(copies.count(expected), 1)
            self.assertNotIn(f"frameworks/av/services/audiopolicy/config/{name}", " ".join(copies))

    def test_lineage_health_configuration(self):
        power = TREE / "configs/power"
        self.assertIn("vendor.lineage.health-service.default",
                      make_values(power / "power.mk", "PRODUCT_PACKAGES"))
        lines = {line.strip() for line in (power / "power.mk").read_text().splitlines()}
        self.assertEqual(len([line for line in lines if "lineage_health," in line]), 11)
        rc = [line.split() for line in (power / "init.j706f.power.rc").read_text().splitlines()
              if line.strip() and not line.lstrip().startswith("#")]
        for path in ("/sys/class/power_supply/battery/charging_enabled",
                     "/sys/class/power_supply/battery/fast_charge_mode"):
            self.assertIn(["chown", "system", "system", path], rc)
            self.assertIn(["chmod", "0664", path], rc)
        policy = TREE / "sepolicy/vendor"
        fast_charge = ("/devices/platform/soc/c440000.qcom,spmi/spmi-0/spmi0-00/"
                       "c440000.qcom,spmi:qcom,pm6150@0:qcom,qpnp-smb5/power_supply/"
                       "battery/fast_charge_mode")
        self.assertIn(f"genfscon sysfs {fast_charge} u:object_r:vendor_j706f_sysfs_charging:s0",
                      (policy / "genfs_contexts").read_text().splitlines())
        rules = "\n".join(path.read_text() for path in policy.glob("*.te"))
        self.assertIn("allow hal_lineage_health_default vendor_sysfs_battery_supply:dir search;",
                      rules)
        self.assertIn("allow hal_lineage_health_default vendor_j706f_sysfs_charging:file rw_file_perms;",
                      rules)

    def test_system_profiles_defaults(self):
        root = ET.parse(TREE / "overlay-lineage/lineage-sdk/lineage/res/res/xml/"
                               "profile_default.xml").getroot()
        self.assertEqual(root.tag, "profiles")
        profiles = {(p.get("nameres"), p.get("uuid")): p
                    for p in root.findall("profile")}
        self.assertEqual(set(profiles), {
            ("profileNameDefault", "0230226d-0d05-494a-a9bd-d222a1117655"),
            ("profileNameSilent", "e4e77d03-82ce-4417-9257-7d6c9ffb8fd1"),
            ("profileNameAutomobile", "6a181391-12ef-4f43-a701-32b11ed69449"),
        })
        for name, value, override in (
                ("profileNameDefault", "normal", "false"),
                ("profileNameSilent", "mute", "true")):
            profile = next(p for (nameres, _), p in profiles.items() if nameres == name)
            self.assertEqual(profile.findtext("ringModeDescriptor/value"), value)
            self.assertEqual(profile.findtext("ringModeDescriptor/override"), override)

        defaults = ET.parse(TREE / "overlay-lineage/lineage-sdk/packages/"
                                   "LineageSettingsProvider/res/values/defaults.xml").getroot()
        self.assertEqual(defaults.tag, "resources")
        self.assertEqual(defaults.findtext("bool[@name='def_profiles_enabled']"), "false")

    def test_oled_burn_in_and_doze_overlay(self):
        config = ET.parse(TREE / "overlay/frameworks/base/core/res/res/values/config.xml")
        component = config.find("string[@name='config_dozeComponent']")
        self.assertEqual(component.get("translatable"), "false")
        self.assertEqual(
            component.text,
            "com.android.systemui/com.android.systemui.doze.DozeService")
        for name in ("config_dozeAfterScreenOff", "config_dozeAfterScreenOffByDefault",
                     "config_enableBurnInProtection"):
            self.assertEqual(config.findtext(f"bool[@name='{name}']"), "true", name)
        for name, value in (("MaxRadius", 16),
                            ("MinHorizontalOffset", -8), ("MaxHorizontalOffset", 8),
                            ("MinVerticalOffset", -8), ("MaxVerticalOffset", 8)):
            self.assertEqual(
                config.findtext(f"integer[@name='config_burnInProtection{name}']"),
                str(value), name)
        self.assertIsNone(config.find("bool[@name='config_doze_display_state_supported']"))

    def test_powerhint_interaction_tuning(self):
        config = json.loads((TREE / "configs/power/powerhint.json").read_text())
        nodes = {node["Name"]: node for node in config["Nodes"]}
        self.assertEqual(nodes["LittleMin"]["Values"],
                         ["1804800", "1708800", "1248000", "300000"])
        self.assertEqual(nodes["BigMin"]["Values"],
                         ["2208000", "1939200", "1209600", "806400", "300000"])
        self.assertEqual((nodes["LittleMin"]["DefaultIndex"],
                          nodes["BigMin"]["DefaultIndex"]), (3, 4))
        actions = [action for action in config["Actions"]
                   if action["PowerHint"] == "INTERACTION"]
        self.assertCountEqual(actions, [
            {"PowerHint": "INTERACTION", "Node": "LittleMin", "Duration": 120,
             "Value": "1248000"},
            {"PowerHint": "INTERACTION", "Node": "BigMin", "Duration": 120,
             "Value": "1209600"},
            {"PowerHint": "INTERACTION", "Node": "SchedTuneBoost", "Duration": 150,
             "Value": "15"},
        ])
        display = [action for action in config["Actions"]
                   if action["PowerHint"] == "DISPLAY_UPDATE_IMMINENT"]
        self.assertEqual(display, [
            {"PowerHint": "DISPLAY_UPDATE_IMMINENT", "Node": "SchedTuneBoost",
             "Duration": 60, "Value": "10"},
        ])
        launch = [action for action in config["Actions"]
                  if action["PowerHint"] == "LAUNCH"]
        self.assertTrue(launch)
        self.assertTrue(all(action["Duration"] == 600 for action in launch))

    def test_fling_placement_has_lowest_active_priority(self):
        config = json.loads((TREE / "configs/power/powerhint.json").read_text())
        placement = [a for a in config["Actions"] if a["PowerHint"] == "INTERACTION_PLACEMENT"]
        self.assertNotIn("LittleMin", [a["Node"] for a in placement])
        expected = {"BigMin": "806400", "SchedTuneBoost": "1"}
        self.assertCountEqual(placement, [
            {"PowerHint": "INTERACTION_PLACEMENT", "Node": name, "Duration": 720, "Value": value}
            for name, value in expected.items()
        ])
        # libperfmgr uses the first value with an unexpired request on each node.
        nodes = {n["Name"]: n for n in config["Nodes"]}
        for name, value in expected.items():
            node = nodes[name]
            index = node["Values"].index(value)
            self.assertEqual(index + 1, node["DefaultIndex"])
            for action in config["Actions"]:
                if action["Node"] == name and action["PowerHint"] != "INTERACTION_PLACEMENT":
                    self.assertLess(node["Values"].index(action["Value"]), index)

    def test_interaction_without_panel_idle_notification(self):
        power = TREE / "configs/power"
        values = make_values(power / "power.mk", "PRODUCT_VENDOR_PROPERTIES")
        settings = [p.split("=", 1) for p in values if p.startswith("vendor.powerhal.")]
        props = dict(settings)
        self.assertEqual(len(settings), len(props))
        self.assertEqual(props["vendor.powerhal.disp.idle_support"], "false")
        # InteractionHandler::Acquire passes an explicit duration to DoHint.
        # Omitting one of these overrides would restore the long HAL default.
        low, high, extra = (int(props["vendor.powerhal.interaction." + name])
                            for name in ("min", "max", "offset"))
        self.assertEqual((low, high, extra), (120, 240, 0))
        config = json.loads((power / "powerhint.json").read_text())
        cpu = [a for a in config["Actions"]
               if a["PowerHint"] == "INTERACTION" and a["Node"] in ("LittleMin", "BigMin")]
        self.assertEqual([a["Duration"] for a in cpu], [low, low])
        # The physical touch burst is separate from the sustained HAL floor.
        init = (power / "init.j706f.power.rc").read_text()
        self.assertIn('input_boost_freq "0:1248000 6:1555200"', init)
        self.assertIn("input_boost_ms 60", init)
        self.assertLess(int(next(a["Value"] for a in cpu if a["Node"] == "BigMin")),
                        1555200)

    def test_kernel_release_consistency(self):
        version = "2026.12.32"
        suffix = f"-revanta.{version}"
        release = f"4.14.357{suffix}"
        standalone = f"4.14.357.revanta.{version}"
        expected = {
            "configs/kernel/BoardConfigKernel.mk": [f"J706F_KERNEL_SUFFIX := {suffix}"],
            "configs/kernel/verify_config.py": [f'RELEASE = "{release}"'],
            "tools/d5/boot.py": [f'RELEASE = "{release}"'],
            "tests/test_d5_kernel.py": [f"4.14.357{suffix}", f'LOCALVERSION": "{suffix}"'],
            "tests/test_d5_boot.py": [f"Linux version {release}"],
            "tests/test_d5_vintf.py": [f'RELEASE = "{release}"'],
            "README.md": [standalone, release, "REVANTA_BUILD=32 RELEASE_SEP=-"],
        }
        paths = [(TREE / path, tokens) for path, tokens in expected.items()]
        local_readme = TREE.parent / "local_manifests/README.md"
        if local_readme.is_file():
            paths.append((local_readme, [standalone, release]))
        for path, tokens in paths:
            text = path.read_text()
            self.assertNotIn("revanta.2026.12.31", text, path)
            for token in tokens:
                self.assertIn(token, text, path)


if __name__ == "__main__":
    unittest.main()
