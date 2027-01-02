# SPDX-License-Identifier: Apache-2.0
"""Tiny synthetic J706F target-files and OTA checks. No Android build required."""

import base64
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as Record
import unittest
from unittest.mock import patch
import zipfile


TREE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("d5_package", TREE / "tools/d5/package.py")
pkg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pkg)


def properties(values):
    return "".join(f"{k}={v}\n" for k, v in values.items())


def archive(path, members):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
        for name, content in members.items():
            z.writestr(name, content)


def synthetic_target():
    data = {
        "META/ab_partitions.txt": "\n".join(sorted(pkg.CAPACITY)) + "\n",
        "META/postinstall_config.txt": properties(pkg.POSTINSTALL),
        "META/kernel_version.txt": "4.14.357",
        "META/kernel_configs.txt": "CONFIG_ARM64=y",
        "META/misc_info.txt": properties({
            "ab_update": "true", "avb_enable": "true", "vintf_enforce": "true",
            "build_type": "userdebug", "use_dynamic_partitions": "true",
            "super_partition_size": "12884901888", "super_partition_groups": pkg.GROUP,
            "super_qti_dynamic_partitions_group_size": "6438256640",
            "dynamic_partition_list": "product system system_ext vendor",
        }),
        "SYSTEM/build.prop": properties({
            "ro.build.type": "userdebug", "ro.build.version.sdk": "37", "ro.build.date.utc": "1000",
            "ro.build.version.incremental": "test", "ro.build.version.security_patch": "2026-01-01",
        }),
    }
    data.update({path: b"fixture" for path in pkg.UPDATER_FILES})
    for part in ("product", "vendor"):
        data[f"{part.upper()}/etc/build.prop"] = properties({
            f"ro.product.{part}.device": "J706F", f"ro.product.{part}.model": "Lenovo TB-J706F",
        })
    data["VENDOR/etc/build.prop"] += "ro.vendor.build.security_patch=2023-08-05\n"
    data["VENDOR/etc/build.prop"] += "dalvik.vm.heapgrowthlimit=256m\ndalvik.vm.heapsize=512m\n"
    data["VENDOR/bin/hw/android.hardware.health-service.qti"] = b"service"
    data["VENDOR/etc/init/android.hardware.health-service.qti.rc"] = b"init"
    data["VENDOR/etc/vintf/manifest/android.hardware.health-service.qti.xml"] = b"<manifest/>"
    data["VENDOR/bin/hw/vendor.lineage.health-service.default"] = b"service"
    data["VENDOR/etc/init/vendor.lineage.health-service.default.rc"] = b"init"
    data["VENDOR/etc/vintf/manifest/vendor.lineage.health-service.default.xml"] = b"<manifest/>"
    data["VENDOR/etc/build.prop"] += ("vendor.gralloc.disable_ubwc=0\n"
                                      "vendor.display.disable_skip_validate=0\n")
    data["SYSTEM/build.prop"] += ("ro.surface_flinger.has_wide_color_display=true\n"
                                  "ro.surface_flinger.has_HDR_display=true\n"
                                  "ro.surface_flinger.use_color_management=true\n"
                                  "ro.surface_flinger.wcg_composition_dataspace=143261696\n"
                                  "ro.surface_flinger.protected_contents=true\n"
                                  "ro.surface_flinger.max_frame_buffer_acquired_buffers=3\n"
                                  "debug.sf.predict_hwc_composition_strategy=1\n"
                                  "debug.sf.use_phase_offsets_as_durations=false\n"
                                  "ro.surface_flinger.vsync_event_phase_offset_ns=1000000\n"
                                  "ro.surface_flinger.vsync_sf_event_phase_offset_ns=4000000\n"
                                  "debug.sf.early_app_phase_offset_ns=1000000\n"
                                  "debug.sf.early_gl_app_phase_offset_ns=1000000\n"
                                  "debug.sf.early_phase_offset_ns=1000000\n"
                                  "debug.sf.early_gl_phase_offset_ns=1000000\n")
    for p in pkg.CAPACITY:
        data[f"IMAGES/{p}.img"] = p.encode().ljust(4096, b"\0")
    return data


def synthetic_manifest(images):
    group = Record(name=pkg.GROUP, size=pkg.GROUP_SIZE, partition_names=sorted(pkg.LOGICAL))
    dynamic = Record(snapshot_enabled=False, vabc_enabled=False, groups=[group])
    manifest = Record(block_size=4096, minor_version=0, partial_update=False,
                      dynamic_partition_metadata=dynamic, partitions=[])
    for name, info in images.items():
        manifest.partitions.append(Record(
            partition_name=name, operations=[1], HasField=lambda _: False,
            run_postinstall=name == "system", postinstall_optional=name == "system",
            postinstall_path="system/bin/backuptool_postinstall.sh" if name == "system" else "",
            filesystem_type="ext4" if name == "system" else "",
            new_partition_info=Record(size=info["bytes"], hash=bytes.fromhex(info["sha256"]))))
    return manifest


class PackageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.data = synthetic_target()
        self.target = self.folder / "target.zip"

    def inspect(self, **options):
        archive(self.target, self.data)
        with zipfile.ZipFile(self.target) as z:
            names = pkg.unique_entries(z)
            pkg.target_metadata(z, names)
            return pkg.target_images(z, names, self.folder, **options)

    def test_partition_set_tracks_device_makefile(self):
        text = (TREE / "device.mk").read_text().replace(chr(92) + "\n", " ")
        partitions = text.split("AB_OTA_PARTITIONS :=", 1)[1].splitlines()[0].split()
        self.assertCountEqual(partitions, pkg.CAPACITY)
        config = text.split("AB_OTA_POSTINSTALL_CONFIG +=", 1)[1].splitlines()[0].split()
        self.assertCountEqual(config, [f"{k}={v}" for k, v in pkg.POSTINSTALL.items()])
        self.assertIn("otapreopt_script", text.split("PRODUCT_PACKAGES +=", 1)[1].splitlines()[0].split())

    def test_lineage_ota_dependencies(self):
        for path in ("META/postinstall_config.txt", *pkg.UPDATER_FILES):
            with self.subTest(missing=path):
                original = self.data.pop(path)
                with self.assertRaises(pkg.InvalidPackage):
                    self.inspect()
                self.data[path] = original
        self.data["META/postinstall_config.txt"] += "RUN_POSTINSTALL_vendor=true\n"
        with self.assertRaises(pkg.InvalidPackage):
            self.inspect()

    def test_postinstall_in_payload(self):
        images = self.inspect()
        for name, field, value in (
                ("system", "run_postinstall", False),
                ("system", "postinstall_optional", False),
                ("system", "postinstall_path", "system/bin/otapreopt_script"),
                ("system", "filesystem_type", "erofs"),
                ("product", "postinstall_path", "bin/postinst"),
                ("vendor", "run_postinstall", True)):
            with self.subTest(name=name, field=field):
                manifest = synthetic_manifest(images)
                part = next(p for p in manifest.partitions if p.partition_name == name)
                setattr(part, field, value)
                with self.assertRaises(pkg.InvalidPackage):
                    pkg.verify_manifest(manifest, images)

    def test_runtime_dependencies(self):
        pins = pkg.runtime_pins()
        entries = (TREE / "row-files.sha256").read_text().splitlines()
        expected = {"VENDOR/" + path[7:]: digest for digest, path in map(str.split, entries)
                    if path.endswith(("/libsdedrm.so", "/libspkrprot.so", "/mixer_paths_idp.xml",
                                      "/audio_platform_info_intcodec.xml", "/cnss-daemon",
                                      "/android.hardware.bluetooth@1.0-service-qti"))
                    or path.startswith(("vendor/lib64/hw/android.hardware.bluetooth@",
                                        "vendor/lib64/hw/vendor.qti.hardware.bluetooth_sar@",
                                        "vendor/lib64/hw/vendor.qti.hardware.btconfigstore@",
                                        "vendor/lib64/hw/com.dsi.ant@",
                                        "vendor/lib64/hw/vendor.qti.hardware.fm@"))
                    or path.startswith(
                        ("vendor/firmware/cs35l41-", "vendor/firmware/spk"))}
        self.assertEqual(len(expected), 30)
        self.assertEqual(pins, expected)
        data = {name: name.encode() for name in pins}
        fixture = {name: hashlib.sha256(blob).hexdigest() for name, blob in data.items()}

        def check():
            archive(self.target, data)
            with zipfile.ZipFile(self.target) as z, patch.object(pkg, "runtime_pins", return_value=fixture):
                return pkg.check_runtime_files(z, pkg.unique_entries(z))

        self.assertEqual(check(), fixture)
        for name in pins:
            with self.subTest(name=name):
                original = data.pop(name)
                with self.assertRaisesRegex(pkg.InvalidPackage, "Missing runtime dependency"):
                    check()
                data[name] = b"wrong"
                with self.assertRaisesRegex(pkg.InvalidPackage, "Wrong ROW runtime dependency"):
                    check()
                data[name] = original

    def test_dolby_vendor_requires_regenerated_client_and_legacy_foundation(self):
        service = "VENDOR/lib64/libdlbdsservice.so"
        library = "VENDOR/lib64/libstagefright_dms_legacy.so"
        files = {service: b"fixed", library: b"\x7fELF\x02\x01" + bytes(12)
                 + b"\xb7\0libstagefright_dms_legacy.so\0"}
        digests = {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}

        def check(contents):
            archive(self.target, contents)
            with zipfile.ZipFile(self.target) as z:
                return pkg.dolby_pins(z, pkg.unique_entries(z))

        with self.assertRaisesRegex(pkg.InvalidPackage, "Stale Dolby"):
            check(files)
        with patch.object(pkg, "dms_digest", return_value=digests[service]):
            self.assertEqual(check(files), digests)
            for missing in files:
                with self.assertRaisesRegex(pkg.InvalidPackage, "Missing Dolby"):
                    check({p: v for p, v in files.items() if p != missing})
            with self.assertRaisesRegex(pkg.InvalidPackage, "Invalid Dolby"):
                check({**files, library: files[library].replace(b"dms_legacy", b"foundation")})

    def test_hvdcp_service_and_health_publisher_must_ship_together(self):
        hal = "VENDOR/bin/hw/android.hardware.health-service.qti"
        hal_rc = "VENDOR/etc/init/android.hardware.health-service.qti.rc"
        rc = "VENDOR/etc/init/init.j706f.hvdcp.rc"
        daemon = "VENDOR/bin/hvdcp_opti"
        files = {hal: b"/sys/class/power_supply/usb/present\0vendor.j706f.hvdcp.present\0",
                 hal_rc: b"service vendor.health-default /vendor/bin/hw/android.hardware.health-service.qti\n"
                         b"    group system wakelock\n",
                 rc: (TREE / "configs/power/init.j706f.hvdcp.rc").read_bytes(), daemon: b"charger"}

        def check(entries):
            archive(self.target, entries)
            with zipfile.ZipFile(self.target) as z:
                return pkg.charge_policy_pins(z, pkg.unique_entries(z))

        self.assertEqual(check(files), {k: hashlib.sha256(v).hexdigest() for k, v in files.items()})
        for name in files:
            with self.subTest(missing=name), self.assertRaises(pkg.InvalidPackage):
                check({k: v for k, v in files.items() if k != name})
        for name in (rc, hal, hal_rc):
            with self.subTest(stale=name), self.assertRaises(pkg.InvalidPackage):
                check({**files, name: b"old"})

    def test_boot_control_files_bound_to_vendor(self):
        files = {
            "VENDOR/bin/hw/android.hardware.boot-service.qti":
                b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\0UFS query ioctl failed",
            "VENDOR/etc/init/android.hardware.boot-service.qti.rc": (
                b"service vendor.boot-qti /vendor/bin/hw/android.hardware.boot-service.qti\n"
                b"    class early_hal\n    user root\n    group root\n"
                b"    interface aidl android.hardware.boot.IBootControl/default\n"),
            "VENDOR/etc/init/hw/init.qcom.rc": (TREE / "rootdir/etc/init.qcom.rc").read_bytes(),
        }
        archive(self.target, files)
        with zipfile.ZipFile(self.target) as z:
            self.assertEqual(pkg.boot_control_pins(z),
                             {k: hashlib.sha256(v).hexdigest() for k, v in files.items()})
        for path in files:
            archive(self.target, {**files, path: b"stale"})
            with self.subTest(path=path), zipfile.ZipFile(self.target) as z, self.assertRaises(pkg.InvalidPackage):
                pkg.boot_control_pins(z)

    def test_boot_completion_dependencies(self):
        path = "VENDOR/etc/build.prop"
        with patch.dict(self.data, {path: self.data[path].replace("512m", "16m")}):
            with self.assertRaisesRegex(pkg.InvalidPackage, "ART heap"):
                self.inspect()
        del self.data["VENDOR/bin/hw/android.hardware.health-service.qti"]
        with self.assertRaisesRegex(pkg.InvalidPackage, "Missing QTI Health"):
            self.inspect()

    def test_lineage_health_contract(self):
        self.assertEqual(pkg.check_lineage_health_config(TREE),
                         {"soong_configs": 11, "rc_commands": 4, "sepolicy_rules": 2})
        for path in (
                "VENDOR/bin/hw/vendor.lineage.health-service.default",
                "VENDOR/etc/init/vendor.lineage.health-service.default.rc",
                "VENDOR/etc/vintf/manifest/vendor.lineage.health-service.default.xml"):
            with self.subTest(missing=path):
                original = self.data.pop(path)
                with self.assertRaisesRegex(pkg.InvalidPackage, "Missing Lineage charging control"):
                    self.inspect()
                self.data[path] = original

    def test_display_properties(self):
        for partition, props in pkg.DISPLAY_PROPERTIES.items():
            path = "SYSTEM/build.prop" if partition == "SYSTEM" else "VENDOR/etc/build.prop"
            for key, value in props.items():
                stale = {"0": "1", "1": "0", "3": "2", "false": "true", "true": "false",
                         "143261696": "0", "1000000": "0", "4000000": "3000000"}[value]
                for replacement in ("", f"{key}={stale}"):
                    with self.subTest(key=key, replacement=replacement), patch.dict(
                            self.data, {path: self.data[path].replace(f"{key}={value}", replacement)}):
                        with self.assertRaisesRegex(pkg.InvalidPackage, "display properties"):
                            self.inspect()
        for override in ("vendor.gralloc.disable_ubwc=1",
                         "ro.surface_flinger.protected_contents=0"):
            with self.subTest(override=override), patch.dict(
                    self.data, {"PRODUCT/etc/build.prop":
                                self.data["PRODUCT/etc/build.prop"] + override + "\n"}):
                with self.assertRaisesRegex(pkg.InvalidPackage, "PRODUCT display properties"):
                    self.inspect()

    def test_display_properties_match_product(self):
        product = (TREE / "device.mk").read_text().replace(chr(92) + "\n", " ")
        for partition, expected in pkg.DISPLAY_PROPERTIES.items():
            assignments = [line.split("+=", 1)[1].split() for line in product.splitlines()
                           if line.startswith(f"PRODUCT_{partition}_PROPERTIES +=")]
            props = [prop for row in assignments for prop in row]
            for name, value in expected.items():
                matches = [prop for prop in props if prop.startswith(name + "=")]
                self.assertEqual(matches, [f"{name}={value}"])
            if partition == "SYSTEM":
                sf_keys = {prop.split("=", 1)[0] for prop in props
                           if prop.startswith(("ro.surface_flinger.", "debug.sf."))}
                self.assertEqual(sf_keys, set(expected))

    def test_60hz_app_and_compositor_budgets(self):
        # Android 17 PhaseOffsets moves the app deadline with the SF phase.
        # The app wakes at present minus both budgets, including on GPU frames.
        props = pkg.DISPLAY_PROPERTIES["SYSTEM"]
        self.assertEqual(props["debug.sf.use_phase_offsets_as_durations"], "false")
        period = 1_000_000_000 // 60
        for app_key, sf_key, extra in (
                ("ro.surface_flinger.vsync_event_phase_offset_ns",
                 "ro.surface_flinger.vsync_sf_event_phase_offset_ns", 3_000_000),
                ("debug.sf.early_app_phase_offset_ns", "debug.sf.early_phase_offset_ns", 0),
                ("debug.sf.early_gl_app_phase_offset_ns", "debug.sf.early_gl_phase_offset_ns", 0)):
            with self.subTest(phase=sf_key):
                app, sf = int(props[app_key]), int(props[sf_key])
                self.assertEqual(app, 1_000_000)
                self.assertLessEqual(app, sf)  # Avoid wrapping to another refresh period.
                app_time = period + sf - app
                sf_time = period - sf
                self.assertEqual(app_time, period + extra)
                self.assertEqual(sf_time, 15_666_666 - extra)
                self.assertEqual(app_time + sf_time, 32_333_332)

    def test_runtime_files_in_ext4(self):
        tools = [shutil.which(tool, path="/usr/sbin:/sbin:/usr/bin:/bin")
                 for tool in ("mke2fs", "debugfs")]
        if not all(tools):
            self.skipTest("e2fsprogs required for ext4 fixture")
        mkfs, debugfs = map(Path, tools)
        src = self.folder / "source"
        (src / "lib64").mkdir(parents=True)
        (src / "lib64/libsdedrm.so").write_bytes(b"fixture")
        image = self.folder / "vendor.img"
        subprocess.run([mkfs, "-q", "-t", "ext4", "-d", src, "-F", image, "4M"],
                       check=True, capture_output=True)
        original = pkg.sha256(image)
        digest = hashlib.sha256(b"fixture").hexdigest()
        path = "VENDOR/lib64/libsdedrm.so"
        pkg.check_vendor_runtime(image, debugfs.parent, {path: digest})
        for bad in ({path: "0" * 64}, {"VENDOR/lib/libsdedrm.so": digest}):
            with self.assertRaisesRegex(pkg.InvalidPackage, "vendor.img"):
                pkg.check_vendor_runtime(image, debugfs.parent, bad)
        self.assertEqual(pkg.sha256(image), original)

    def test_target_and_manifest(self):
        images = self.inspect()
        self.assertEqual(len(images), 9)
        pkg.verify_manifest(synthetic_manifest(images), images)
        self.data["PREBUILT_IMAGES/dtbo.img"] = self.data["IMAGES/dtbo.img"]
        self.assertEqual(self.inspect(), images)
        self.data["PREBUILT_IMAGES/dtbo.img"] = b"mismatch"
        with self.assertRaisesRegex(pkg.InvalidPackage, "Conflicting"):
            self.inspect()

    def test_dtbo_never_falls_back_to_prebuilt(self):
        self.data["PREBUILT_IMAGES/dtbo.img"] = self.data.pop("IMAGES/dtbo.img")
        with self.assertRaisesRegex(pkg.InvalidPackage, "Missing dtbo"):
            self.inspect()

    def test_dtbo_alias_requires_chain_and_retains_primary(self):
        primary = self.data["IMAGES/dtbo.img"]
        self.data["PREBUILT_IMAGES/dtbo.img"] = b"X" * len(primary)
        with patch.dict(pkg.CAPACITY, dtbo=len(primary)), patch.object(pkg, "check_dtbo_alias") as check:
            options = dict(avbtool=self.folder / "avbtool.py", partition_report=self.folder / "avb.json")
            for key in options:
                with self.assertRaisesRegex(pkg.InvalidPackage, "Conflicting dtbo"):
                    self.inspect(**{key: options[key]})
            check.assert_not_called()
            check.return_value = {"difference": "avb-salt-and-digest"}
            result = self.inspect(**options)["dtbo"]
            check.assert_called_once()
            self.assertEqual(result["alias_check"], check.return_value)
            self.assertEqual(result["sha256"], hashlib.sha256(primary).hexdigest())
            self.data["RADIO/dtbo.img"] = primary
            with self.assertRaisesRegex(pkg.InvalidPackage, "Conflicting dtbo"):
                self.inspect(**options)
            check.assert_called_once()

    def test_other_conflicts_stay_strict(self):
        self.data["PREBUILT_IMAGES/boot.img"] = b"X" * len(self.data["IMAGES/boot.img"])
        with self.assertRaisesRegex(pkg.InvalidPackage, "Conflicting boot"):
            self.inspect(avbtool=self.folder / "avbtool.py", partition_report=self.folder / "avb.json")

    def test_reject_mismatched_variant(self):
        key = "META/misc_info.txt"
        self.data[key] = self.data[key].replace("userdebug", "user")
        with self.assertRaisesRegex(pkg.InvalidPackage, "build type"):
            self.inspect()

    def test_wrong_model(self):
        key = "PRODUCT/etc/build.prop"
        self.data[key] = self.data[key].replace("TB-J706F", "other")
        with self.assertRaisesRegex(pkg.InvalidPackage, "model"):
            self.inspect()

    def test_wrong_vendor_patch(self):
        key = "VENDOR/etc/build.prop"
        self.data[key] = self.data[key].replace("2023-08-05", "2026-01-01")
        with self.assertRaisesRegex(pkg.InvalidPackage, "vendor SPL"):
            self.inspect()

    def test_partition_allowlist(self):
        images = self.inspect()
        for field in ("persist", "modem", "userdata", "super", "boot_a", "vbmeta"):
            with self.subTest(field=field):
                manifest = synthetic_manifest(images)
                manifest.partitions[0].partition_name = field
                with self.assertRaisesRegex(pkg.InvalidPackage, "unapproved"):
                    pkg.verify_manifest(manifest, images)
        self.data["META/ab_partitions.txt"] += "persist\n"
        with self.assertRaisesRegex(pkg.InvalidPackage, "partition list"):
            self.inspect()

    def test_logical_and_source_guards(self):
        images = self.inspect()
        manifest = synthetic_manifest(images)
        manifest.dynamic_partition_metadata.groups[0].partition_names.append("metadata")
        with self.assertRaisesRegex(pkg.InvalidPackage, "dynamic partition"):
            pkg.verify_manifest(manifest, images)
        manifest = synthetic_manifest(images)
        manifest.partitions[0].HasField = lambda key: key == "old_partition_info"
        with self.assertRaisesRegex(pkg.InvalidPackage, "differs"):
            pkg.verify_manifest(manifest, images)

    def test_changed_image_and_oversize(self):
        manifest = synthetic_manifest(self.inspect())
        self.data["IMAGES/boot.img"] = b"changed".ljust(4096, b"\0")
        with self.assertRaisesRegex(pkg.InvalidPackage, "differs"):
            pkg.verify_manifest(manifest, self.inspect())
        self.data["IMAGES/vbmeta.img"] = b"V" * (65536 + 4096)
        with self.assertRaisesRegex(pkg.InvalidPackage, "expanded"):
            self.inspect()

    def test_ota_requires_both_reports_before_inspecting_inputs(self):
        command = [sys.executable, "-IB", pkg.__file__, "--target-files", "target.zip",
                   "--ota", "ota.zip", "--certificate", "ota.x509.pem"]
        for extra in ([], ["--boot-report", "boot.json"], ["--partition-report", "avb.json"]):
            with self.subTest(extra=extra):
                result = subprocess.run(command + extra, cwd=self.folder, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("--boot-report and --partition-report", result.stderr)

    def test_crosscheck_full_reports(self):
        images = self.inspect()
        tool = self.folder / "avbtool.py"
        tool.write_bytes(b"test tool")
        partition_file = self.folder / "partitions.json"
        boot_file = self.folder / "boot.json"
        system = pkg.properties(self.data["SYSTEM/build.prop"].encode())
        boot = {name: dict(images[name], os_version=[17, 0, 0], patch_month="2026-01")
                for name in ("boot", "recovery", "dtbo")}
        boot.update(scope="target-files", variant="userdebug", target_files_sha256="target",
                    kernel_release=pkg.sibling("boot").RELEASE,
                    boot_control={"sg_markers_verified": True, "init_services_verified": True})
        boot_file.write_text(json.dumps(boot))
        lp = {"expanded_bytes": 12884901888, "metadata_copies": 6, "group_budget_bytes": pkg.GROUP_SIZE,
              "per_slot_image_bytes": sum(images[name]["bytes"] for name in pkg.LOGICAL)}
        report = {"scope": "avb-and-super", "target_files_sha256": "target", "lp": lp,
                  "verified_chain": True, "images": {
                      name: dict(image, expanded_bytes=image["bytes"], expanded_sha256=image["sha256"],
                                 flags=1 if name == "vbmeta" else 0)
                      for name, image in images.items()}}
        report["avbtool_sha256"] = pkg.sha256(tool)
        report["images"]["vbmeta"]["rollback_index"] = 0
        report["images"]["vbmeta"]["public_key_sha256"] = "7728e30f50bfa5cea165f473175a08803f6a8346642b5aa10913e9d9e6defef6"
        report["images"]["vbmeta_system"]["rollback_index"] = 1691193600
        report["images"]["vbmeta_system"]["public_key_sha256"] = "22de3994532196f61c039e90260d78a93a4c57362c7e789be928036e80b77c8c"
        partition_file.write_text(json.dumps(report))
        self.assertEqual(set(pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)),
                         {"boot", "partitions"})
        with self.assertRaisesRegex(pkg.InvalidPackage, "final target-files"):
            pkg.crosscheck_reports(images, boot_file, partition_file, system, "other", tool)
        for name, entry in report["images"].items():
            for bad in (1 - entry["flags"], 2, None, True):
                with self.subTest(name=name, flags=bad), patch.dict(entry, flags=bad):
                    partition_file.write_text(json.dumps(report))
                    with self.assertRaisesRegex(pkg.InvalidPackage, "AVB header flags"):
                        pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        for obj, field, bad in ((boot, "kernel_release", "other"),
                                (boot["boot_control"], "sg_markers_verified", False),
                                (lp, "metadata_copies", 1), (lp, "per_slot_image_bytes", 0)):
            with self.subTest(field=field), patch.dict(obj, {field: bad}):
                boot_file.write_text(json.dumps(boot))
                partition_file.write_text(json.dumps(report))
                with self.assertRaisesRegex(pkg.InvalidPackage, "Incomplete"):
                    pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        boot_file.write_text(json.dumps(boot))
        # A sparse physical member has both a packed and an expanded digest.
        dtbo = report["images"]["dtbo"]
        images["dtbo"]["archive_sha256"] = dtbo["sha256"] = "sparse"
        partition_file.write_text(json.dumps(report))
        pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        dtbo["expanded_sha256"] = "different"
        partition_file.write_text(json.dumps(report))
        with self.assertRaisesRegex(pkg.InvalidPackage, "AVB/LP report"):
            pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        dtbo["expanded_sha256"] = images["dtbo"]["sha256"]
        partition_file.write_text(json.dumps(report))
        tool.write_bytes(b"different tool")
        with self.assertRaisesRegex(pkg.InvalidPackage, "different avbtool"):
            pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        tool.write_bytes(b"test tool")
        for index in (0, 1796083200):
            report["images"]["vbmeta_system"]["rollback_index"] = index
            partition_file.write_text(json.dumps(report))
            with self.assertRaisesRegex(pkg.InvalidPackage, "rollback index"):
                pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        report["images"]["vbmeta_system"]["rollback_index"] = 1691193600
        partition_file.write_text(json.dumps(report))
        with self.assertRaisesRegex(pkg.InvalidPackage, "Boot metadata"):
            pkg.crosscheck_reports(images, boot_file, partition_file,
                                   {**system, "ro.build.version.security_patch": "2023-08-05"}, "target", tool)
        boot["variant"] = system["ro.build.type"] = "user"
        boot_file.write_text(json.dumps(boot))
        partition_file.write_text(json.dumps(report))
        # Unlocked user builds accept AOSP AVB test keys as well as distinct custom keys.
        pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        report["images"]["vbmeta"]["public_key_sha256"] = "a" * 64
        report["images"]["vbmeta_system"]["public_key_sha256"] = "b" * 64
        partition_file.write_text(json.dumps(report))
        pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        report["images"]["vbmeta_system"]["public_key_sha256"] = "a" * 64
        partition_file.write_text(json.dumps(report))
        with self.assertRaisesRegex(pkg.InvalidPackage, "distinct trusted AVB key"):
            pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        report["images"]["vbmeta_system"]["public_key_sha256"] = "b" * 64
        report["images"]["vbmeta_system"]["rollback_index"] = 1767225600
        partition_file.write_text(json.dumps(report))
        with self.assertRaisesRegex(pkg.InvalidPackage, "rollback index"):
            pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)
        report["images"]["vbmeta_system"]["rollback_index"] = 1691193600
        report["images"]["vendor"]["expanded_sha256"] = "changed"
        partition_file.write_text(json.dumps(report))
        with self.assertRaisesRegex(pkg.InvalidPackage, "AVB/LP report"):
            pkg.crosscheck_reports(images, boot_file, partition_file, system, "target", tool)

    def test_ota_metadata(self):
        system = pkg.properties(self.data["SYSTEM/build.prop"].encode())
        pre = Record(device=["J706F"], build=[], build_incremental="", partition_state=[])
        post = Record(device=["J706F"], build=["Lenovo/lineage_J706F/J706F:17/fixture"],
                      sdk_level="37", build_incremental="test",
                      security_patch_level="2026-01-01", timestamp=1000)
        entries = {"ota-property-files": "a", "ota-streaming-property-files": "b"}
        proto = Record(AB=1, type=1, precondition=pre, postcondition=post, wipe=False,
                       downgrade=False, retrofit_dynamic_partitions=False, spl_downgrade=False,
                       required_cache=0, property_files=entries)
        legacy = {"ota-type": "AB", "pre-device": "J706F", "ota-required-cache": "0",
                  "post-build": post.build[0], "post-build-incremental": "test",
                  "post-sdk-level": "37", "post-security-patch-level": "2026-01-01",
                  "post-timestamp": "1000", **entries}
        pkg.ota_metadata(legacy, proto, system)
        for name in ("pre-device", "ota-wipe", "ota-downgrade", "spl-downgrade", "serialno"):
            with self.subTest(name=name), self.assertRaises(pkg.InvalidPackage):
                pkg.ota_metadata({**legacy, name: "other"}, proto, system)
        pre.device.append("other")
        with self.assertRaises(pkg.InvalidPackage):
            pkg.ota_metadata(legacy, proto, system)

    def test_reject_retired_reconstruction_entries(self):
        for name in ("J706F/plan.json", "J706F/gaps"):
            with self.subTest(name=name):
                archive(self.target, {name: b"unexpected"})
                with self.assertRaisesRegex(pkg.InvalidPackage, "extra installer"):
                    pkg.verify_ota(self.target, None, None, None, {}, {})

    def test_payload_digest_and_signature_extent(self):
        metadata = pkg.HEADER.pack(b"CrAU", 2, 3, 1) + b"abc"
        payload = metadata + b"m" + b"xyz" + b"s"

        def digest(b):
            return base64.b64encode(hashlib.sha256(b).digest()).decode()

        props = properties({"FILE_SIZE": len(payload), "FILE_HASH": digest(payload),
                            "METADATA_SIZE": len(metadata), "METADATA_HASH": digest(metadata)})
        manifest = Record(IsInitialized=lambda: True, signatures_offset=3, signatures_size=1)
        cls = Record(FromString=lambda _: manifest)
        for content in (payload, payload[:-1] + b"X"):
            archive(self.target, {pkg.PAYLOAD: content, pkg.PROPERTIES: props})
            with zipfile.ZipFile(self.target) as z:
                if content == payload:
                    self.assertEqual(pkg.parse_payload(z, cls)[1], len(metadata) + 1)
                else:
                    with self.assertRaisesRegex(pkg.InvalidPackage, "properties mismatch"):
                        pkg.parse_payload(z, cls)

    def test_reject_wrong_signature_or_silent_tool(self):
        cert = self.folder / "fixture.x509.pem"
        cert.write_bytes(b"fixture")
        for code in (0, 1):
            with self.subTest(code=code), patch.object(pkg.subprocess, "run",
                    return_value=subprocess.CompletedProcess([], code, stdout=b"")):
                with self.assertRaises(pkg.InvalidPackage):
                    pkg.verify_signatures(self.folder, cert, self.target)

    def test_ota_signatures_checked_once(self):
        cert = self.folder / "fixture.x509.pem"
        cert.write_bytes(b"fixture")
        result = b"Whole package signature VERIFIED\nPayload signatures VERIFIED"
        with patch.object(pkg, "run", return_value=result) as run:
            pkg.verify_signatures(self.folder, cert, self.target)
        run.assert_called_once_with([self.folder / "check_ota_package_signature", cert, self.target])

    def test_target_vintf_rejects_skipped_check_or_wrong_archive(self):
        vintf = pkg.sibling("vintf")
        boot = pkg.sibling("boot")
        with patch.object(pkg, "sibling", side_effect={"vintf": vintf, "boot": boot}.__getitem__), \
                patch.object(vintf, "check_target") as check:
            check.return_value = {"compatible": True, "sha256": "target", "kernel_release": boot.RELEASE}
            self.assertEqual(pkg.check_vintf(self.target, self.folder, TREE, "target"), check.return_value)
            check.assert_called_once_with(self.folder, self.target, fcm_root=TREE / vintf.FCM_DIR)
            with self.assertRaises(pkg.InvalidPackage):
                pkg.check_vintf(self.target, self.folder, TREE, "other")
            with patch.dict(check.return_value, kernel_release="4.14.357-revanta.2026.12.01"):
                with self.assertRaises(pkg.InvalidPackage):
                    pkg.check_vintf(self.target, self.folder, TREE, "target")
            check.return_value["compatible"] = False
            with self.assertRaises(pkg.InvalidPackage):
                pkg.check_vintf(self.target, self.folder, TREE, "target")


if __name__ == "__main__":
    unittest.main()
