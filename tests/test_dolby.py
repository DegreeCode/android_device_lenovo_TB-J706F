# SPDX-License-Identifier: Apache-2.0
"""Offline contracts for the Revanta Dolby settings app and DAX3 audio interface."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[1]
APP = TREE / "dolby"
PACKAGE = "io.github.degreecode.revanta.dolby"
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
        for setting in ('name: "RevantaDolby"', 'srcs: ["src/**/*.kt"]', 'platform_apis: true',
                        'certificate: "platform"', 'system_ext_specific: true'):
            self.assertIn(setting, bp)
        self.assertNotRegex(bp, r"\bsdk_version:")
        for library in ("SettingsLibCollapsingToolbarBaseActivity", "SettingsLibSettingsTheme",
                        "SettingsLibSelectorWithWidgetPreference", "SettingsLibMainSwitchPreference"):
            self.assertIn(f'"{library}"', bp)
        self.assertEqual(APPLICATION.get(ANDROID + "theme"), "@style/Theme.SubSettingsBase.Expressive")
        product = (TREE / "configs/audio/audio.mk").read_text().splitlines()
        self.assertEqual(product.count("PRODUCT_PACKAGES += RevantaDolby"), 1)
        self.assertEqual(product.count("PRODUCT_PACKAGES += libstagefright_dms_legacy.vendor"), 1)
        extractor = (TREE / "extract-files.py").read_text()
        self.assertIn('("vendor/lib64/libdlbdsservice.so", fix_dms)', extractor)
        self.assertLess(extractor.index("fix_binaries(Path(stage)"), extractor.index("module.write_makefiles("))
        self.assertEqual(MANIFEST.get("package"), PACKAGE)
        self.assertFalse(list((APP / "src").rglob("*.java")))
        for source in (APP / "src").rglob("*.kt"):
            self.assertIn(f"package {PACKAGE}\n", source.read_text())
            self.assertIn("SPDX-License-Identifier: Apache-2.0", source.read_text())
        for entry in APPLICATION:
            path = SRC / (entry.get(ANDROID + "name").lstrip(".") + ".kt")
            self.assertTrue(path.is_file(), path.name)

    def test_settings_discovery(self):
        activity = component("activity", "DolbyActivity")
        self.assertEqual(activity.get(ANDROID + "exported"), "true")
        self.assertEqual(actions(activity), {
            "android.intent.action.MAIN",
            "android.service.quicksettings.action.QS_TILE_PREFERENCES",
        })
        for block in activity.findall("intent-filter"):
            self.assertEqual(block.find("category").get(ANDROID + "name"),
                             "android.intent.category.DEFAULT")
        # Settings owns these rows. An injected tile would duplicate the native entry.
        self.assertFalse(activity.findall("meta-data"))
        self.assertEqual(APPLICATION.get(ANDROID + "label"), "@string/dolby_title")

    def test_process_owns_session_across_activity_and_server_restarts(self):
        permissions = {p.get(ANDROID + "name") for p in MANIFEST.findall("uses-permission")}
        self.assertEqual(permissions, {"android.permission.MODIFY_AUDIO_SETTINGS",
                                       "android.permission.MODIFY_AUDIO_ROUTING",
                                       "android.permission.RECEIVE_BOOT_COMPLETED"})
        self.assertEqual(APPLICATION.get(ANDROID + "name"), ".DolbyApplication")
        self.assertEqual(APPLICATION.get(ANDROID + "persistent"), "true")
        self.assertNotEqual(APPLICATION.get(ANDROID + "directBootAware"), "true")
        app = (SRC / "DolbyApplication.kt").read_text()
        controller = (SRC / "DolbyController.kt").read_text()
        for token in ("DolbyController.initialize(this)", "registerAudioPlaybackCallback(",
                      "configs.any { it.isActive }", "active && !playing",
                      "DolbyController.refresh(this@DolbyApplication)"):
            self.assertIn(token, app)
        for token in ("setAudioServerStateCallback(worker", "onAudioServerDown()",
                      "onAudioServerUp()", "refresh(app)"):
            self.assertIn(token, controller)
        self.assertNotRegex(app + controller, r"postDelayed|scheduleAtFixedRate|Thread\.sleep|WakeLock")

    def test_only_unlocked_foreground_user_owns_global_session(self):
        app = (SRC / "DolbyApplication.kt").read_text()
        for token in ("Intent.ACTION_USER_BACKGROUND", "Intent.ACTION_USER_FOREGROUND",
                      "Context.RECEIVER_NOT_EXPORTED"):
            self.assertIn(token, app)
        controller = (SRC / "DolbyController.kt").read_text()
        self.assertRegex(controller, r"(?s)worker\.execute\s*\{.*?!users\.isUserForeground \|\| "
                                     r"!users\.isUserUnlocked\)\s*\{\s*release\(\)\s*null\s*\}"
                                     r"\s*else\s*\{\s*val controller = DolbyController\(app\)")

    def test_boot_and_tile(self):
        boot = component("receiver", "BootCompletedReceiver")
        self.assertEqual(boot.get(ANDROID + "exported"), "false")
        self.assertEqual(actions(boot), {"android.intent.action.BOOT_COMPLETED"})
        service = component("service", "DolbyTileService")
        self.assertEqual(service.get(ANDROID + "exported"), "true")
        self.assertEqual(service.get(ANDROID + "permission"),
                         "android.permission.BIND_QUICK_SETTINGS_TILE")
        self.assertEqual(actions(service), {"android.service.quicksettings.action.QS_TILE"})
        self.assertTrue((APP / "res/drawable/ic_dolby.xml").is_file())
        receiver = (SRC / "BootCompletedReceiver.kt").read_text()
        for token in ("Intent.ACTION_BOOT_COMPLETED", "goAsync()", "DolbyController.run(context)",
                      "pending.finish()"):
            self.assertIn(token, receiver)
        tile = (SRC / "DolbyTileService.kt").read_text()
        for token in ("onStartListening()", "it.setActive(enable)", "Tile.STATE_UNAVAILABLE",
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
        sources = "".join(source.read_text() for source in SRC.glob("*.kt"))
        used = set(re.findall(r"R\.string\.(dolby_\w+)", sources))
        for xml in [APP / "AndroidManifest.xml", *(APP / "res/xml").glob("*.xml")]:
            used.update(re.findall(r"@string/(\w+)", xml.read_text()))
        self.assertEqual(used, locales[0])

    def test_dax_transport(self):
        audio = ET.parse(TREE / "configs/audio/audio_effects.xml")
        uuid = audio.find(".//{*}effect[@name='dap']").get("uuid")
        self.assertEqual(uuid, "9d4921da-8225-4f29-aefa-39537a04bcaa")
        source = (SRC / "DolbyAudioEffect.kt").read_text()
        for token in (uuid, "AudioEffect(AudioEffect.EFFECT_TYPE_NULL, EFFECT_TYPE_DAP, 0, 0)",
                      "EFFECT_PARAM_CPDP_VALUES = 5", "ByteOrder.LITTLE_ENDIAN",
                      "checkStatus(setParameter(EFFECT_PARAM_CPDP_VALUES, packet.array()))",
                      "write(ENABLE, 1, if (active) 1 else 0)", "checkStatus(setEnabled(active))",
                      "write(PROFILE, 1, profile)", "write(RESET_PROFILE_SETTINGS, 1, profile)",
                      "write(SET_PROFILE_PARAMETER, 2, profile, id, if (enabled) 1 else 0)",
                      "GET_PROFILE_PARAMETER + (profile shl 8) + (id shl 16)",
                      "size >= Int.SIZE_BYTES", "profile in 0 until PROFILE_COUNT",
                      "value == 0 || value == 1"):
            self.assertIn(token, source)

    def test_dax_boolean_parameter_ids(self):
        source = (SRC / "DolbyController.kt").read_text()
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
        source = (SRC / "DolbyController.kt").read_text()
        for token in ("newSingleThreadExecutor()", "catch (_: RuntimeException)", "engine.release()",
                      "effect = null", "app.mainExecutor.execute { result(state) }",
                      '"$profile.$name"', "prefs.edit().putBoolean(ENABLED",
                      "prefs.edit().putInt(PROFILE", "editor.remove(feature.key(profile))",
                      "prefs.contains(key)", "if (prefs.contains(ENABLED)) prefs.getBoolean(ENABLED, false) else null",
                      "engine.reconcile(requested)", "engine.select(selected)",
                      "engine.setFeature(profile, feature.id, prefs.getBoolean(key",
                      "features[feature] = engine.feature(profile, feature.id)",
                      "if (engine.profile() == profile)",
                      "if (engine.feature(profile, feature.id) == enabled)"):
            self.assertIn(token, source)
        activity = (SRC / "DolbyActivity.kt").read_text()
        for token in ("R.array.dolby_profiles", ".setActive(", ".select(", ".reset(", ".setFeature("):
            self.assertIn(token, activity)

    def test_custom_profile_and_route_changes(self):
        source = (SRC / "DolbyActivity.kt").read_text()
        for token in ("CollapsingToolbarBaseActivity()", "SettingsBasePreferenceFragment()",
                      "MainSwitchPreference(", "SelectorWithWidgetPreference(",
                      "Feature.entries.associateWith", "SwitchPreferenceCompat(",
                      "CUSTOM = GraphicEqualizer.CUSTOM_PROFILE", "showCustom = id == CUSTOM", "scrollToPreference(",
                      "R.string.dolby_custom_effects", "R.string.dolby_no_controls",
                      "control.isEnabled = current != null", "R.string.dolby_read_failed",
                      "R.string.dolby_change_failed", "state?.features.isNullOrEmpty()",
                      "registerAudioDeviceCallback(devices,", "unregisterAudioDeviceCallback(devices)",
                      "token != generation", "!isResumed"):
            self.assertIn(token, source)
        self.assertNotRegex(source, r"postDelayed|scheduleAtFixedRate|Thread\.sleep")

    def test_custom_equalizer_uses_readback_and_preserves_other_effects(self):
        self.assertEqual(component("activity", "EqualizerActivity").get(ANDROID + "exported"), "false")
        self.assertIn('"SettingsLibSliderPreference"', (APP / "Android.bp").read_text())
        page = (SRC / "EqualizerActivity.kt").read_text()
        for token in ("setUpdatesContinuously(false)", "GraphicEqualizer.frequencies",
                      "it.setBand(index, db)", "it.flattenEq()", "R.string.dolby_eq_unavailable",
                      "unregisterAudioDeviceCallback(outputs)", "token != generation"):
            self.assertIn(token, page)
        self.assertNotIn(".reset(", page)
        owner = (SRC / "DolbyController.kt").read_text()
        self.assertIn("if (!engine.isActive() || engine.profile() != GraphicEqualizer.CUSTOM_PROFILE)", owner)
        self.assertIn("editor.remove(CUSTOM_EQ)", owner)
        self.assertLess(owner.index("engine.writeEq(target)"),
                        owner.index("if (!engine.readEq().contentEquals(target))"))
        self.assertLess(owner.index("if (!engine.readEq().contentEquals(target))"),
                        owner.index("putString(CUSTOM_EQ"))

    def test_disabled_refresh_and_handle_recovery(self):
        source = (SRC / "DolbyController.kt").read_text()
        self.assertRegex(source, r"(?s)if \(requested == false\).*?release\(\)\s*return null")
        self.assertEqual(source.count("DolbyAudioEffect()"), 1)
        self.assertRegex(source, r"val engine = DolbyAudioEffect\(\)\s*effect = engine\s*restoreProfile\(engine\)")
        self.assertRegex(source, r"(?s)existing\.reconcile\(requested\).*?catch \(_: RuntimeException\).*?"
                                 r"release\(\).*?restoreProfile\(engine\)\s*engine\.reconcile\(requested\)")
        self.assertEqual(source.count("action(controller)"), 1)
        audio = (SRC / "DolbyAudioEffect.kt").read_text()
        self.assertIn("isDapEnabled() && getEnabled()", audio)
        self.assertIn("requested ?: dap", audio)
        self.assertIn("check(getEnabled() == active)", audio)

    def test_explicit_disable_never_requires_an_audio_connection(self):
        source = (SRC / "DolbyController.kt").read_text()
        self.assertIn("class DolbyController private constructor(context: Context)", source)
        constructor = source.split("private val prefs =", 1)[1].split("private fun restore()", 1)[0]
        self.assertNotRegex(constructor, r"effect|connect\(|restore\(")
        self.assertRegex(source, r"val controller = DolbyController\(app\)\s*if \(action != null\)\s*"
                                 r"action\(controller\)\s*else controller\.restore\(\)")
        disable = source.split("fun setActive(enabled: Boolean)", 1)[1].split("connect(true)", 1)[0]
        self.assertNotRegex(disable, r"connect\(|restore\(")
        self.assertLess(disable.index("putBoolean(ENABLED, false).commit()"),
                        disable.index("effect?.setActive(false)"))
        self.assertRegex(disable, r"finally \{\s*release\(\)\s*\}\s*return")
        self.assertLess(source.index("connect(true)"), source.index("putBoolean(ENABLED, true)"))
        tile = (SRC / "DolbyTileService.kt").read_text()
        self.assertIn("val enable = tile.state != Tile.STATE_ACTIVE", tile)
        self.assertIn("action = { it.setActive(enable) }", tile)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("java", "javac", "kotlinc")),
                         "requires a host JDK and Kotlin compiler")
    def test_audio_effect_packets(self):
        fixture = TREE / "tests/dolby"
        with tempfile.TemporaryDirectory() as classes:
            suite = Path(classes) / "effects.jar"
            subprocess.run(["javac", "-proc:none", "-d", classes, fixture / "AudioEffect.java"],
                           check=True)
            subprocess.run(["kotlinc", "-classpath", classes, "-include-runtime", "-d", suite,
                            SRC / "DolbyAudioEffect.kt", SRC / "GraphicEqualizer.kt",
                            fixture / "DolbyEffectTest.kt"], check=True)
            classpath = os.pathsep.join((classes, str(suite)))
            subprocess.run(["java", "-ea", "-cp", classpath, PACKAGE + ".DolbyEffectTestKt"],
                           check=True)
