# SPDX-License-Identifier: Apache-2.0
"""Offline contracts for the J706F Settings app and DAX3 audio interface."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]
APP = TREE / "dolby"
PACKAGE = "org.lineageos.j706f.dolby"
SRC = APP / "src" / PACKAGE.replace(".", "/")
ANDROID = "{http://schemas.android.com/apk/res/android}"
MANIFEST = ET.parse(APP / "AndroidManifest.xml").getroot()
APPLICATION = MANIFEST.find("application")


def component(tag, name):
    return APPLICATION.find(f"{tag}[@{ANDROID}name='.{name}']")


def actions(node):
    return {item.get(ANDROID + "name") for item in node.findall("intent-filter/action")}


class DolbyTest(unittest.TestCase):
    def test_platform_app(self):
        bp = (APP / "Android.bp").read_text()
        self.assertIn("android_app {", bp)
        for setting in ('name: "J706FDolby"', 'srcs: ["src/**/*.java"]', 'platform_apis: true',
                        'certificate: "platform"', 'system_ext_specific: true'):
            self.assertIn(setting, bp)
        self.assertNotRegex(bp, r"\b(?:static_libs|libs|sdk_version):")
        product = (TREE / "configs/audio/audio.mk").read_text().splitlines()
        self.assertEqual(product.count("PRODUCT_PACKAGES += J706FDolby"), 1)
        self.assertEqual(MANIFEST.get("package"), PACKAGE)
        for java in SRC.glob("*.java"):
            self.assertIn(f"package {PACKAGE};", java.read_text())
            self.assertIn("SPDX-License-Identifier: Apache-2.0", java.read_text())
            self.assertNotRegex(java.read_text(), r"import (?:androidx|com.android.settingslib)\.")
        for entry in APPLICATION:
            path = SRC / (entry.get(ANDROID + "name").lstrip(".") + ".java")
            self.assertTrue(path.is_file(), path.name)

    def test_settings_discovery(self):
        activity = component("activity", "DolbyActivity")
        self.assertEqual(activity.get(ANDROID + "exported"), "true")
        self.assertEqual(actions(activity), {
            "com.android.settings.action.IA_SETTINGS", "android.intent.action.MAIN",
            "android.service.quicksettings.action.QS_TILE_PREFERENCES",
        })
        for block in activity.findall("intent-filter"):
            self.assertEqual(block.find("category").get(ANDROID + "name"),
                             "android.intent.category.DEFAULT")
        metadata = {m.get(ANDROID + "name"): m for m in activity.findall("meta-data")}
        self.assertEqual(metadata["com.android.settings.category"].get(ANDROID + "value"),
                         "com.android.settings.category.ia.sound")
        for name in ("title", "summary"):
            self.assertEqual(metadata["com.android.settings." + name].get(ANDROID + "resource"),
                             "@string/dolby_" + name)

    def test_boot_and_tile(self):
        permissions = {p.get(ANDROID + "name") for p in MANIFEST.findall("uses-permission")}
        self.assertEqual(permissions, {"android.permission.MODIFY_AUDIO_SETTINGS",
                                       "android.permission.RECEIVE_BOOT_COMPLETED"})
        boot = component("receiver", "BootCompletedReceiver")
        self.assertEqual(boot.get(ANDROID + "exported"), "false")
        self.assertEqual(actions(boot), {"android.intent.action.BOOT_COMPLETED"})
        service = component("service", "DolbyTileService")
        self.assertEqual(service.get(ANDROID + "exported"), "true")
        self.assertEqual(service.get(ANDROID + "permission"),
                         "android.permission.BIND_QUICK_SETTINGS_TILE")
        self.assertEqual(actions(service), {"android.service.quicksettings.action.QS_TILE"})
        self.assertTrue((APP / "res/drawable/ic_dolby.xml").is_file())
        receiver = (SRC / "BootCompletedReceiver.java").read_text()
        for token in ("Intent.ACTION_BOOT_COMPLETED", "goAsync()", "DolbyController::restore",
                      "pending.finish()"):
            self.assertIn(token, receiver)
        tile = (SRC / "DolbyTileService.java").read_text()
        for token in ("onStartListening()", "DolbyController::toggle", "Tile.STATE_UNAVAILABLE",
                      "Tile.STATE_ACTIVE", "Tile.STATE_INACTIVE", "tile.updateTile()"):
            self.assertIn(token, tile)

    def test_resources_and_profile_ids(self):
        locales = []
        for folder, expected in (("values", ["Dynamic", "Movie", "Music", "Custom"]),
                                 ("values-ko", ["다이내믹", "영화", "음악", "사용자 지정"])):
            root = ET.parse(APP / "res" / folder / "strings.xml")
            names = [r.get("name") for r in root.findall("string")]
            self.assertEqual(len(names), len(set(names)))
            self.assertTrue(all(r.text.strip() for r in root.findall("string")))
            locales.append(set(names))
            profiles = root.findall("string-array[@name='dolby_profiles']/item")
            self.assertEqual([p.text for p in profiles], expected)
        self.assertEqual(*locales)
        sources = "".join(java.read_text() for java in SRC.glob("*.java"))
        used = set(re.findall(r"R\.string\.(dolby_\w+)", sources))
        used.update(re.findall(r"@string/(\w+)", (APP / "AndroidManifest.xml").read_text()))
        self.assertEqual(used, locales[0])

    def test_dax_transport(self):
        audio = ET.parse(TREE / "configs/audio/audio_effects.xml")
        uuid = audio.find(".//{*}effect[@name='dap']").get("uuid")
        self.assertEqual(uuid, "9d4921da-8225-4f29-aefa-39537a04bcaa")
        source = (SRC / "DolbyAudioEffect.java").read_text()
        for token in (uuid, "super(EFFECT_TYPE_NULL, EFFECT_TYPE_DAP, 0, 0)",
                      "EFFECT_PARAM_CPDP_VALUES = 5", "ByteOrder.LITTLE_ENDIAN",
                      "checkStatus(setParameter(EFFECT_PARAM_CPDP_VALUES, packet.array()))",
                      "write(ENABLE, 1, active ? 1 : 0)", "checkStatus(setEnabled(active))",
                      "write(PROFILE, 1, profile)", "write(RESET_PROFILE_SETTINGS, 1, profile)",
                      "write(SET_PROFILE_PARAMETER, 2, profile, id, enabled ? 1 : 0)",
                      "GET_PROFILE_PARAMETER + (profile << 8) + (id << 16)",
                      "size < Integer.BYTES", "profile < 0 || profile >= PROFILE_COUNT"):
            self.assertIn(token, source)

    def test_dax_boolean_parameter_ids(self):
        source = (SRC / "DolbyController.java").read_text()
        features = re.findall(r"([A-Z]+)\((\d+), R\.string\.dolby_(\w+)\)", source)
        # Only the enable parameters are boolean. In particular, 104 is IEQ_PRESET.
        self.assertCountEqual(features, [
            ("HEADPHONE", "101", "headphone"),
            ("SPEAKER", "102", "speaker"),
            ("LEVELER", "103", "leveler"),
            ("DIALOGUE", "105", "dialogue"),
            ("BASS", "111", "bass"),
        ])

    def test_profile_settings_and_recovery(self):
        source = (SRC / "DolbyController.java").read_text()
        for token in ("newSingleThreadExecutor()", "catch (RuntimeException", "effect.release()",
                      "effect = null", "result.accept(snapshot)", 'profile + "." + name()',
                      "prefs.edit().putBoolean(ENABLED", "prefs.edit().putInt(PROFILE",
                      "editor.remove(feature.key(profile))", "prefs.contains(key)",
                      "effect.setActive(prefs.getBoolean(ENABLED", "effect.select(selected)",
                      "effect.setFeature(profile, feature.id, prefs.getBoolean(key"):
            self.assertIn(token, source)
        activity = (SRC / "DolbyActivity.java").read_text()
        self.assertIn("if (effect.feature(profile, feature.id) == enabled)", source)
        self.assertEqual(activity.count("setOnCheckedChangeListener("), 2)
        for token in ("R.array.dolby_profiles", "controller.setActive(enabled)", "controller.select(id)",
                      "controller.reset(selected)", "controller.setFeature(selected, feature",
                      "master.setEnabled(state != null)", "retry.setVisibility(View.VISIBLE)"):
            self.assertIn(token, activity)

    @unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "requires a host JDK")
    def test_audio_effect_packets(self):
        fixture = TREE / "tests/dolby"
        with tempfile.TemporaryDirectory() as classes:
            subprocess.run(["javac", "-proc:none", "-d", classes, fixture / "AudioEffect.java",
                            SRC / "DolbyAudioEffect.java", fixture / "DolbyEffectTest.java"],
                           check=True)
            subprocess.run(["java", "-ea", "-cp", classes, PACKAGE + ".DolbyEffectTest"], check=True)
