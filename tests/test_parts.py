# SPDX-License-Identifier: Apache-2.0
"""Offline contracts for the memory and volume settings app."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]
APP = TREE / "parts"
PACKAGE = "io.github.degreecode.revanta.tuning"
SRC = APP / "src" / PACKAGE.replace(".", "/")
ANDROID = "{http://schemas.android.com/apk/res/android}"
MANIFEST = ET.parse(APP / "AndroidManifest.xml").getroot()
APPLICATION = MANIFEST.find("application")


def component(tag, name):
    return APPLICATION.find(f"{tag}[@{ANDROID}name='.{name}']")


def actions(node):
    return {item.get(ANDROID + "name") for item in node.findall("intent-filter/action")}


def make_values(name, variable):
    script = f"""LOCAL_PATH := device/lenovo/J706F
TARGET_COPY_OUT_VENDOR := vendor
TARGET_COPY_OUT_SYSTEM_EXT := system_ext
include {name}
all:
\t@printf '%s\\n' '$({variable})'
"""
    return subprocess.run(["make", "-rR", "--no-print-directory", "-f", "-"],
                          input=script, text=True, capture_output=True, check=True).stdout.split()


class PartsTest(unittest.TestCase):
    def test_platform_app(self):
        bp = (APP / "Android.bp").read_text()
        self.assertIn("android_app {", bp)
        for setting in ('name: "RevantaTuning"', 'srcs: ["src/**/*.kt"]', 'platform_apis: true',
                        'certificate: "platform"', 'system_ext_specific: true', 'static_libs:',
                        '"SettingsLibSettingsTheme"', '"SettingsLibCollapsingToolbarBaseActivity"',
                        '"SettingsLibSelectorWithWidgetPreference"'):
            self.assertIn(setting, bp)
        product = make_values(TREE / "device.mk", "PRODUCT_PACKAGES")
        self.assertEqual(product.count("RevantaTuning"), 1)
        self.assertEqual(MANIFEST.get("package"), PACKAGE)
        self.assertEqual(APPLICATION.get(ANDROID + "label"), "@string/app_name")
        self.assertEqual(APPLICATION.get(ANDROID + "theme"), "@style/Theme.SubSettingsBase.Expressive")
        self.assertFalse(list((APP / "src").rglob("*.java")))
        for kotlin in (APP / "src").rglob("*.kt"):
            self.assertEqual(kotlin.parent, SRC)
            source = kotlin.read_text()
            self.assertIn(f"package {PACKAGE}", source.splitlines())
            self.assertIn("SPDX-License-Identifier: Apache-2.0", source)
        for helper in ("SwapConfig.kt", "VolumeStepsConfig.kt"):
            self.assertNotRegex((SRC / helper).read_text(), r"import (?:androidx?|com\.android)\.")
        for entry in APPLICATION.findall("activity"):
            path = SRC / (entry.get(ANDROID + "name").lstrip(".") + ".kt")
            self.assertTrue(path.is_file(), path.name)
        for name in ("ic_parts", "ic_ram_expansion", "ic_volume_steps"):
            self.assertTrue((APP / "res/drawable" / (name + ".xml")).is_file())

    def test_settings_discovery(self):
        for name, title, icon in (("RamExpansionActivity", "ram_title", "ic_ram_expansion"),
                                  ("VolumeStepsActivity", "volume_title", "ic_volume_steps")):
            activity = component("activity", name)
            self.assertIsNotNone(activity)
            self.assertEqual(activity.get(ANDROID + "exported"), "true")
            self.assertEqual(activity.get(ANDROID + "icon"), "@drawable/" + icon)
            self.assertEqual(activity.get(ANDROID + "label"), "@string/" + title)
            # Settings opens an explicit component from the native category.
            self.assertFalse(actions(activity))
            self.assertFalse(activity.findall("meta-data"))

    def test_permissions(self):
        self.assertEqual(MANIFEST.get(ANDROID + "sharedUserId"), "android.uid.system")
        permissions = {p.get(ANDROID + "name") for p in MANIFEST.findall("uses-permission")}
        self.assertEqual(permissions, {"android.permission.WRITE_SETTINGS",
                                       "android.permission.REBOOT"})
        self.assertEqual(APPLICATION.get(ANDROID + "allowBackup"), "false")

    def test_shared_settings_screen(self):
        source = (SRC / "TuningActivity.kt").read_text()
        for token in ("CollapsingToolbarBaseActivity", "SettingsBasePreferenceFragment",
                      "R.layout.settings_page", "R.string.setting_save_failed",
                      "R.string.reboot_title", "R.string.reboot_message", "R.string.reboot_now",
                      "android.R.string.cancel", "PowerManager::class.java", ".reboot(null)"):
            self.assertIn(token, source)

    def test_ram_activity_contract(self):
        source = (SRC / "RamExpansionActivity.kt").read_text()
        for token in (
                "TuningActivity(", "TuningPage(", "SelectorWithWidgetPreference",
                "isPersistent = false", "option.isChecked = gb == selected",
                "SystemProperties.get(SwapConfig.PROPERTY",
                "SystemProperties.set(SwapConfig.PROPERTY", "SwapConfig.toPropertyValue(",
                "SwapConfig.readMeminfo()",
                "usageUpdate.run()", "handler.removeCallbacks(usageUpdate)",
                "handler.postDelayed(",
                "SwapConfig.normalizeSelection(",
                "SwapConfig.formatKb(info.swapUsedKb())",
                "SwapConfig.formatKb(info.swapTotalKb)",
                "R.array.ram_options",
                "R.string.ram_active",
                "R.string.ram_pending",
                "showSaveError()", "confirmReboot()"):
            self.assertIn(token, source)
        self.assertNotIn("swapTotalKb()", source)
        helper = (SRC / "SwapConfig.kt").read_text()
        for token in (
                'PROPERTY = "persist.sys.j706f.zram_gb"',
                "DEFAULT_GB = 6",
                "intArrayOf(0, 2, 3, 4, 6, 12)",
                "SwapTotal:",
                "SwapFree:",
                "/proc/meminfo",
                "swapUsedKb()",
                "swapEnabled()"):
            self.assertIn(token, helper)

    def test_volume_activity_contract(self):
        source = (SRC / "VolumeStepsActivity.kt").read_text()
        for token in (
                "TuningActivity(", "TuningPage(", "ListPreference", "isPersistent = false",
                "Settings.System.getString(", "check(Settings.System.putInt(",
                "previous[stream] = raw", "Settings.System.putString(", "stream.parse(raw)",
                "showSaveError()", "SelectorWithWidgetPreference", "preset::valueFor",
                "stream.key",
                "getStreamMaxVolume(",
                "AudioManager.STREAM_MUSIC",
                "AudioManager.STREAM_ALARM",
                "AudioManager.STREAM_RING",
                "AudioManager.STREAM_NOTIFICATION",
                "AudioManager.STREAM_VOICE_CALL",
                "AudioManager.STREAM_SYSTEM",
                "R.array.vol_presets",
                "VolumeStepsConfig.matchPreset(",
                "confirmReboot()"):
            self.assertIn(token, source)
        helper = (SRC / "VolumeStepsConfig.kt").read_text()
        for key in ("music", "alarm", "ring", "notification", "voice_call", "system"):
            self.assertIn(f'KEY_{key.upper()} = "j706f_vol_steps_{key}"', helper)

    def test_resources(self):
        locales = []
        exact_titles = {
            "values": ("Memory and volume", "RAM expansion", "Volume steps"),
            "values-ko": ("메모리 및 음량 설정", "램 확장 (스왑)", "소리 단계 세분화"),
        }
        array_lengths = {"ram_options": 6, "vol_presets": 3}
        for folder in ("values", "values-ko"):
            root = ET.parse(APP / "res" / folder / "strings.xml")
            names = [r.get("name") for r in root.findall("string")]
            self.assertEqual(len(names), len(set(names)))
            self.assertTrue(all(r.text.strip() for r in root.findall("string")))
            values = {r.get("name"): r.text for r in root.findall("string")}
            self.assertEqual((values["app_name"], values["ram_title"], values["volume_title"]),
                             exact_titles[folder])
            locales.append(set(names))
            arrays = {a.get("name"): a for a in root.findall("string-array")}
            self.assertEqual(set(arrays), set(array_lengths))
            for name, length in array_lengths.items():
                items = arrays[name].findall("item")
                self.assertEqual(len(items), length)
                if name == "ram_options":
                    self.assertEqual([int(re.search(r"\d+", item.text)[0]) for item in items],
                                     [0, 2, 3, 4, 6, 12])
                    default = "기본값" if folder == "values-ko" else "Default"
                    self.assertEqual([i for i, v in enumerate(items) if default in v.text], [4])
                self.assertTrue(all(item.text.strip() for item in items))
        self.assertEqual(*locales)
        sources = "\n".join(path.read_text() for path in SRC.glob("*.kt"))
        used = set(re.findall(r"(?<!android\.)R\.string\.(\w+)", sources))
        used.update(re.findall(r"@string/(\w+)", (APP / "AndroidManifest.xml").read_text()))
        self.assertEqual(used, locales[0])
        self.assertNotRegex(sources, r"R\.array\.(?!ram_options|vol_presets)")

    @unittest.skipUnless(shutil.which("java") and shutil.which("kotlinc"), "requires Kotlin and Java")
    def test_helpers_host(self):
        fixture = TREE / "tests/parts"
        with tempfile.TemporaryDirectory() as tmp:
            jar = Path(tmp) / "tuning-tests.jar"
            subprocess.run([
                "kotlinc", "-include-runtime", "-d", jar,
                SRC / "SwapConfig.kt", SRC / "VolumeStepsConfig.kt",
                fixture / "SwapConfigTest.kt", fixture / "VolumeStepsConfigTest.kt",
            ], check=True)
            for test in ("SwapConfigTest", "VolumeStepsConfigTest"):
                subprocess.run(["java", "-cp", jar, PACKAGE + "." + test], check=True)
