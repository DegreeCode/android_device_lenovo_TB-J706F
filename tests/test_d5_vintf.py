# SPDX-License-Identifier: Apache-2.0
"""Synthetic D5 VINTF checks. No host Android tools or real images needed."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import xml.etree.ElementTree as ET

SPEC = importlib.util.spec_from_file_location(
    "j706f_vintf", Path(__file__).resolve().parents[1] / "tools/d5/vintf.py")
v = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(v)
RELEASE = "4.14.357-revanta.2026.12.25"
CONFIG = b"CONFIG_ARM64=y\nCONFIG_TEST=m\n"
PROPS = b"ro.product.first_api_level=29\nro.product.vendor.device=J706F\n"


class VintfTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_kernel_conditions_and_missing_tristate(self):
        conditional = b"""<kernel minlts="4.14.336" />
        <group><conditions><config><key>CONFIG_ARM64</key><value type="bool">y</value>
        </config></conditions><config><key>CONFIG_CFI_CLANG</key>
        <value type="bool">y</value></config></group>"""
        common = b"# CONFIG_OTHER is not set\nCONFIG_TEST=y\n"
        values = v.settings(CONFIG.decode())
        result = v.requirements(values, common, conditional)
        self.assertEqual(result["mismatches"], {
            "CONFIG_TEST": {"expected": "y", "actual": "m"},
            "CONFIG_CFI_CLANG": {"expected": "y", "actual": "absent"}})
        values["CONFIG_ARM64"] = "n"
        self.assertEqual(v.requirements(values, common, conditional)["conditional"], 0)
        with self.assertRaises(v.InputError):
            v.settings("CONFIG_TEST=y\n# CONFIG_TEST is not set")

    def test_parser_probe_separates_numeric_from_actual(self):
        for invalid in ("", "4.14.357", "4.14.190.revanta.2026.12.1"):
            with self.assertRaises(v.InputError):
                v.release_text(invalid.encode())

        def fake(host, binary, args):
            first, second = args[-1].split(":")
            self.assertEqual(second, "test.config")
            if first == v.BASE_VERSION:
                return 64, "", "Missing --rootdir or --dirmap option."
            self.assertEqual(Path(first).read_text(), RELEASE)
            return 64, "", "Missing --rootdir or --dirmap option."

        with patch.object(v, "run", side_effect=fake):
            result = v.parser_probe(self.root, "test.config", RELEASE)
        self.assertTrue(result["numeric"]["parsed"])
        self.assertTrue(result["actual"]["parsed"])
        # Numeric parsing must not hide a rejected full release string.
        responses = [(64, "", "Missing --rootdir or --dirmap option."),
                     (64, "", "ERROR: Cannot parse content of <release-file>")]
        with patch.object(v, "run", side_effect=responses):
            result = v.parser_probe(self.root, "test.config", RELEASE.replace("-revanta", ".revanta"))
        self.assertFalse(result["actual"]["parsed"])
        with patch.object(v, "run", return_value=(64, "", "unknown option")):
            with self.assertRaises(v.InputError):
                v.parser_probe(self.root, "test.config", RELEASE)

    def test_config_manifest_declares_only_target_level(self):
        manifest = ET.parse(Path(__file__).resolve().parents[1] /
                            "configs/vintf/manifest.xml").getroot()
        self.assertEqual((manifest.tag, manifest.get("version"), manifest.get("type"),
                          manifest.get("target-level")),
                         ("manifest", "1.0", "device", "7"))
        self.assertEqual(list(manifest), [])

    def test_kernel_only_cli_contract(self):
        config = self.root / "kernel.config"
        config.write_bytes(CONFIG)
        output = self.root / "report.json"
        kernel = {"minimum_satisfied": True, "mismatches": {}}
        argv = ["vintf.py", "--kernel-only", "--config", str(config), "--json", str(output)]
        with patch.object(v, "compare_config", return_value=kernel), patch.object(sys, "argv", argv):
            self.assertEqual(v.main(), 0)
        report = json.loads(output.read_text())
        self.assertEqual((report["scope"], report["product"], report["target_files"],
                          report["runtime_verified"], report["exit"]),
                         ("config", None, None, False, 0))
        self.assertEqual(report["kernel"], kernel)

    def fixture(self):
        def add(name, data):
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

        meta = "obj/PACKAGING/check_vintf_all_intermediates/"
        add(meta + "kernel_version.txt", RELEASE.encode())
        add(meta + "kernel_configs.txt", CONFIG)
        add(meta + "apex/apex-info-list.xml",
            b'<apex-info-list><apex-info isActive="true" /></apex-info-list>')
        add("vendor/etc/build.prop", PROPS)
        add("vendor/etc/vintf/manifest.xml", b'<manifest type="device" target-level="7"/>')
        add("vendor/etc/vintf/compatibility_matrix.xml", b"<compatibility-matrix/>")
        add("system/etc/vintf/manifest.xml", b"<manifest/>")
        add("system/etc/vintf/compatibility_matrix.7.xml",
            b'<compatibility-matrix level="7"><kernel version="4.14.336"/></compatibility-matrix>')
        for part in ("product", "system_ext"):
            add(part + "/etc/build.prop", b"# test\n")
        return self.root / meta

    def test_product_always_passes_kernel_and_all_partitions(self):
        meta = self.fixture()
        with patch.object(v, "run", side_effect=[
                (0, "[INFO] Sysprop ro.product.first_api_level=29\nCOMPATIBLE\n", ""),
                (65, "[INFO] Sysprop\nINCOMPATIBLE\n", "Kernel config errors:")]) as run:
            result = v.check_product(self.root, self.root, RELEASE, CONFIG)
        for call, value in zip(run.call_args_list, (v.BASE_VERSION, meta / "kernel_version.txt")):
            args = call.args[-1]
            self.assertIn("ro.product.first_api_level=29", args)
            self.assertEqual(args[args.index("--kernel") + 1], f"{value}:{meta / 'kernel_configs.txt'}")
            self.assertEqual({args[i + 1].split(":")[0] for i, arg in enumerate(args)
                              if arg == "--dirmap"},
                             {"/system", "/product", "/system_ext", "/vendor", "/odm", "/apex"})
        self.assertTrue(result["numeric"]["compatible"])
        self.assertFalse(result["actual"]["compatible"])
        self.assertTrue(result["actual"]["incompatible"])
        self.assertTrue(result["actual"]["kernel_config_error"])

    def test_product_rejects_ambiguous_verdicts(self):
        self.fixture()
        for output in ("", "INCOMPATIBLE\nCOMPATIBLE", "COMPATIBLE\nCOMPATIBLE", "COMPATIBLE\nlog"):
            with self.subTest(output=output), patch.object(v, "run", return_value=(0, output, "")):
                result = v.check_product(self.root, self.root, RELEASE, CONFIG)
                self.assertFalse(result["actual"]["compatible"])

    def test_product_rejects_bad_generated_manifests_and_matrices(self):
        meta = self.fixture()
        vendor = self.root / "vendor/etc/vintf"
        system = self.root / "system/etc/vintf"
        cases = [
            (vendor / "manifest.xml", b'<manifest type="device" target-level="7">'
                                      b'<kernel target-level="7"/></manifest>'),
            (vendor / "manifest.xml", b'<manifest type="device" target-level="8"/>'),
            (vendor / "manifest.xml", b"<manifest"),
            (vendor / "compatibility_matrix.xml",
             b'<compatibility-matrix type="framework"/>'),
            (system / "manifest.xml", b'<manifest type="device"/>'),
            (system / "compatibility_matrix.7.xml",
             b'<compatibility-matrix type="device" level="7">'
             b'<kernel version="4.14.336"/></compatibility-matrix>'),
            (system / "compatibility_matrix.7.xml",
             b'<compatibility-matrix level="8"><kernel version="4.14.336"/></compatibility-matrix>'),
        ]
        for path, data in cases:
            with self.subTest(path=path.name, data=data[:40]):
                original = path.read_bytes()
                path.write_bytes(data)
                try:
                    with self.assertRaises(v.InputError):
                        v.product_inputs(self.root, RELEASE, CONFIG)
                finally:
                    path.write_bytes(original)
        matrix = system / "compatibility_matrix.7.xml"
        matrix.unlink()
        with self.assertRaises(v.InputError):
            v.product_inputs(self.root, RELEASE, CONFIG)
        self.fixture()
        self.assertTrue(meta.is_dir())

    def test_incomplete_inputs_are_not_compatible(self):
        meta = self.fixture()
        for item in (meta / "kernel_version.txt", meta / "kernel_configs.txt",
                     meta / "apex/apex-info-list.xml", self.root / "vendor/etc/build.prop"):
            with self.subTest(item=item.name):
                item.unlink()
                with self.assertRaises((OSError, v.InputError)):
                    v.product_inputs(self.root, RELEASE, CONFIG)
                self.fixture()
        with self.assertRaises(v.InputError):
            v.product_inputs(self.root, RELEASE, CONFIG + b"CONFIG_CHANGED=y\n")
        (self.root / "vendor/etc/build.prop").write_bytes(PROPS.replace(b"29", b"30"))
        with self.assertRaises(v.InputError):
            v.product_inputs(self.root, RELEASE, CONFIG)

    def test_target_files_require_enforcement_kernel_and_real_check(self):
        path = self.root / "target-files.zip"
        inputs = {"META/misc_info.txt": b"vintf_enforce=true\n", "VENDOR/build.prop": PROPS,
                  "META/kernel_configs.txt": CONFIG, "META/kernel_version.txt": RELEASE.encode()}

        def archive(entries):
            with zipfile.ZipFile(path, "w") as output:
                for name, data in entries.items():
                    output.writestr(name, data)

        for bad in ({"META/misc_info.txt": b"vintf_enforce=false\n"},
                    {"META/kernel_version.txt": v.BASE_VERSION.encode()},
                    {"META/kernel_configs.txt": None}, {"VENDOR/build.prop": b""}):
            archive({k: x for k, x in {**inputs, **bad}.items() if x is not None})
            with patch.object(v, "run") as run, self.assertRaises(v.InputError):
                v.check_target(self.root, path, RELEASE, CONFIG)
            run.assert_not_called()
        archive(inputs)
        with patch.object(v, "run", return_value=(0, "", "skipping checks")):
            self.assertFalse(v.check_target(self.root, path, RELEASE, CONFIG)["compatible"])
        log = "Command `checkvintf --check-compat " + " ".join(
            f"--dirmap /{part}:data" for part in ("system", "system_ext", "vendor", "product", "apex", "odm"))
        log += (" --kernel data/META/kernel_version.txt:data/META/kernel_configs.txt"
                " --property ro.product.first_api_level=29` returns 'compatible'")
        with patch.object(v, "run", return_value=(0, "", log)):
            self.assertTrue(v.check_target(self.root, path, RELEASE, CONFIG)["compatible"])

    def test_target_files_reject_skus_and_bad_vendor_manifest(self):
        path = self.root / "target-files.zip"
        inputs = {"META/misc_info.txt": b"vintf_enforce=true\n", "VENDOR/build.prop": PROPS,
                  "META/kernel_configs.txt": CONFIG, "META/kernel_version.txt": RELEASE.encode()}

        def archive(entries):
            with zipfile.ZipFile(path, "w") as output:
                for name, data in entries.items():
                    output.writestr(name, data)

        for extra in ({"META/misc_info.txt": b"vintf_enforce=true\n"
                                           b"vintf_vendor_manifest_skus=sku1\n"},
                      {"VENDOR/etc/vintf/manifest_sku1.xml": b"<manifest/>"},
                      {"VENDOR/etc/vintf/manifest.xml":
                       b'<manifest type="device" target-level="7">'
                       b'<kernel target-level="7"/></manifest>'},
                      {"VENDOR/etc/vintf/compatibility_matrix.xml":
                       b'<compatibility-matrix type="framework"/>'}):
            archive({**inputs, **extra})
            with patch.object(v, "run") as run, self.assertRaises(v.InputError):
                v.check_target(self.root, path, RELEASE, CONFIG)
            run.assert_not_called()

        archive({**inputs, "VENDOR/etc/vintf/manifest.xml":
                 b'<manifest type="device" target-level="7"/>',
                 "VENDOR/etc/vintf/compatibility_matrix.xml": b'<compatibility-matrix type="device"/>'})
        log = "Command `checkvintf --check-compat " + " ".join(
            f"--dirmap /{part}:data" for part in ("system", "system_ext", "vendor", "product", "apex", "odm"))
        log += (" --kernel data/META/kernel_version.txt:data/META/kernel_configs.txt"
                " --property ro.product.first_api_level=29` returns 'compatible'")
        with patch.object(v, "run", return_value=(0, "", log)):
            self.assertTrue(v.check_target(self.root, path, RELEASE, CONFIG)["compatible"])


if __name__ == "__main__":
    unittest.main()
