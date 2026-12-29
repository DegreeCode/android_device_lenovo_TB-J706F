# SPDX-License-Identifier: Apache-2.0
"""Host-only integration tests using pinned public source snapshots."""

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT.parent / "work"
KERNEL_TREE = ROOT.parent / "kernel"
CAF_ALLOCATOR = WORK / "t5fix/caf/sdm/libs/hwc2/hwc_buffer_allocator.cpp"
KIT_SRC = KERNEL_TREE / "scripts/tb-j706f/lineage24"
TOOL = ROOT / "tools/d5/integrate_sources.py"

ART_REV = "747707d6ce1c145f2249f120c692e0aeb2b8a257"
CONN_REV = "7c04d866538e6f689823b769fb5c1e614ca0e295"
BPF_REV = "1787201ef62581ee5532fdb1e5b0cbc3fb137dab"
KERNEL_REV = "8c1bb7628c312c204bd51ca6dde208ffb911febf6434dbb7d25d6e1f099d3208"

CAF_RC = b"""# Copyright (c) 2023 Qualcomm Innovation Center, Inc. All rights reserved.
# SPDX-License-Identifier: BSD-3-Clause-Clear

service vendor.boot-qti /vendor/bin/hw/android.hardware.boot-service.qti
    class early_hal
    user root
    group root
"""
INTERFACE = b"    interface aidl android.hardware.boot.IBootControl/default\n"

KIT_FILES = (
    "BoardConfigBpf.mk",
    "art/integrate.sh",
    "art/j706f-uffd-move.patch",
    "connectivity/j706f-loader.patch",
    "connectivity/j706f-loader.sha256",
    "connectivity/verify-loader.py",
    "integrate.sh",
    "objects/inputs.sha256",
    "objects/j706f-objects.patch",
    "objects/qa/check_elf.py",
    "objects/qa/check_sources.py",
    "platform/check_source.py",
    "platform/source.sha256",
)


def snapshot(root):
    result = {}
    for path in root.rglob("*"):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = (
                path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
        elif path.is_symlink():
            result[path.relative_to(root).as_posix()] = ("symlink", os.readlink(path))
    return result


class Fixture:
    def __init__(self, parent):
        self.base = Path(parent)
        self.root = self.base / "root"
        self.kit = self.root / "kernel/lenovo/sm6150/scripts/tb-j706f/lineage24"
        self.art = self.root / "art"
        self.conn = self.root / "packages/modules/Connectivity"
        self.bpf = self.root / "system/bpf"
        self.device = self.root / "device/lenovo/J706F"
        self.hwc = self.root / "hardware/qcom-caf/sm8150/display/sdm/libs/hwc2/hwc_buffer_allocator.cpp"
        self.hwc.parent.mkdir(parents=True)
        shutil.copy2(CAF_ALLOCATOR, self.hwc)
        self.boot = self.root / "hardware/qcom-caf/bootctrl/aidl/android.hardware.boot-service.qti.rc"
        self.boot.parent.mkdir(parents=True)
        self.boot.write_bytes(CAF_RC)
        self.wipe = self.root / "bootable/recovery/install/wipe_data.cpp"
        self.wipe.parent.mkdir(parents=True)
        shutil.copy2(WORK / "t5-clean17/src/wipe_data.cpp", self.wipe)
        self.recovery_main = self.root / "bootable/recovery/recovery_main.cpp"
        shutil.copy2(WORK / "t5-clean17/src/recovery_main.cpp", self.recovery_main)
        for directory in (self.art / "runtime/gc/collector", self.conn, self.bpf,
                          self.kit, self.device / "configs/kernel",
                          self.device / "tools/d5"):
            directory.mkdir(parents=True, exist_ok=True)
        shutil.copytree(WORK / "bpf13/clean-connectivity", self.conn,
                        dirs_exist_ok=True)
        shutil.copytree(WORK / "bpf13/clean-system", self.bpf,
                        dirs_exist_ok=True)
        shutil.copy2(WORK / "final22/refs/art/runtime/gc/collector/mark_compact.cc",
                     self.art / "runtime/gc/collector/mark_compact.cc")
        for name in KIT_FILES:
            target = self.kit / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(KIT_SRC / name, target)
        (self.device / "BoardConfig.mk").write_text(
            "DEVICE_PATH := device/lenovo/J706F\n"
            "TARGET_KERNEL_SOURCE := kernel/lenovo/sm6150\n"
            "include $(TARGET_KERNEL_SOURCE)/scripts/tb-j706f/lineage24/BoardConfigBpf.mk\n")
        (self.device / "device.mk").write_text(
            "LOCAL_PATH := device/lenovo/J706F\n")
        (self.device / "configs/kernel/BoardConfigKernel.mk").write_text(
            "J706F_KERNEL_SUFFIX := -revanta.2026.12.26\n"
            "J706F_KERNEL_RELEASE := 4.14.357$(J706F_KERNEL_SUFFIX)\n")
        (self.device / "tools/d5/s630601.json").write_text(
            json.dumps({"revision": KERNEL_REV}) + "\n")

        bindir = self.base / "bin"
        bindir.mkdir()
        self.stub = bindir / "git"
        self.stub.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "-C" ] && [ "$3" = "rev-parse" ] && [ "$4" = "HEAD" ]; then\n'
            '  case "$2" in\n'
            f'    */art) printf "%s\\n" "${{TEST_ART_REV:-{ART_REV}}}"; exit 0;;\n'
            f'    */Connectivity) printf "%s\\n" "${{TEST_CONN_REV:-{CONN_REV}}}"; exit 0;;\n'
            f'    */system/bpf) printf "%s\\n" "${{TEST_BPF_REV:-{BPF_REV}}}"; exit 0;;\n'
            f'    */sm6150) printf "%s\\n" "${{TEST_KERNEL_REV:-{KERNEL_REV}}}"; exit 0;;\n'
            "  esac\n"
            "fi\n"
            f'exec "{shutil.which("git")}" "$@"\n')
        self.stub.chmod(0o755)
        self.env = dict(os.environ,
                        PATH=str(bindir) + os.pathsep + os.environ["PATH"])
        self.env.pop("TEST_ART_REV", None)
        self.env.pop("TEST_CONN_REV", None)
        self.env.pop("TEST_BPF_REV", None)
        self.env.pop("TEST_KERNEL_REV", None)

    def run(self, *args, **overrides):
        env = dict(self.env)
        for key, value in overrides.items():
            env[key] = value
        return subprocess.run(
            [sys.executable, "-B", str(TOOL), *args],
            cwd=self.root, env=env, capture_output=True, text=True)

    def assert_patches_reverse(self):
        for repo, names in (
                (self.art, ("art/j706f-uffd-move.patch",)),
                (self.conn, ("connectivity/j706f-loader.patch",
                             "objects/j706f-objects.patch"))):
            patches = [str(self.kit / name) for name in names]
            proc = subprocess.run(
                ["git", "apply", "--reverse", "--check", *patches],
                cwd=repo, capture_output=True, text=True)
            if proc.returncode:
                raise AssertionError(proc.stderr)


@unittest.skipUnless((WORK / "bpf13/clean-connectivity").is_dir() and KIT_SRC.is_dir() and CAF_ALLOCATOR.is_file() and
                     all((WORK / "t5-clean17/src" / f).is_file()
                         for f in ("wipe_data.cpp", "recovery_main.cpp")),
                     "pinned offline Android source fixtures not installed")
class IntegrateSourcesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fixture = Fixture(folder.name)

    def test_dry_run_apply_idempotence_and_unrelated_work(self):
        fixture = self.fixture
        unrelated = fixture.conn / "Tethering/Android.bp"
        before_unrelated = unrelated.read_bytes()
        (fixture.art / "unrelated.txt").write_text("keep art\n")
        (fixture.bpf / "unrelated.txt").write_text("keep bpf\n")
        board_before = (fixture.device / "BoardConfig.mk").read_bytes()
        device_before = (fixture.device / "device.mk").read_bytes()
        baseline = snapshot(fixture.root)

        result = fixture.run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dry run: no files changed.", result.stdout)
        self.assertIn("would apply ART patch to 1 file", result.stdout)
        self.assertIn("Connectivity patches to 16 files (12 modified, 4 new)",
                      result.stdout)
        self.assertIn("system/bpf", result.stdout)
        self.assertIn("vendor and recovery images", result.stdout)
        self.assertEqual(snapshot(fixture.root), baseline)

        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Applied ART patch (1 file)", result.stdout)
        self.assertEqual(fixture.boot.read_bytes(), CAF_RC + INTERFACE)
        self.assertIn("Connectivity patches (16 files: 12 modified, 4 new)",
                      result.stdout)
        fixture.assert_patches_reverse()
        self.assertIn("4.14.357.revanta.",
                      (fixture.art / "runtime/gc/collector/mark_compact.cc").read_text())
        for added in ("bpf/headers/include/bpf/J706fContract.h",
                      "bpf/headers/include/bpf/J706fProfile.h",
                      "bpf/progs/netd@j706f.c",
                      "bpf/progs/offload@j706f.c"):
            self.assertTrue((fixture.conn / added).is_file(), added)
        self.assertEqual(unrelated.read_bytes(), before_unrelated)
        self.assertEqual((fixture.art / "unrelated.txt").read_text(), "keep art\n")
        self.assertEqual((fixture.bpf / "unrelated.txt").read_text(), "keep bpf\n")
        self.assertEqual((fixture.device / "BoardConfig.mk").read_bytes(), board_before)
        self.assertEqual((fixture.device / "device.mk").read_bytes(), device_before)

        applied = snapshot(fixture.root)
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Already integrated. No files changed.", result.stdout)
        self.assertEqual(snapshot(fixture.root), applied)

        result = fixture.run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("all patches are already applied", result.stdout)
        self.assertEqual(snapshot(fixture.root), applied)

    def test_hwc_incremental_and_drift(self):
        f = self.fixture
        self.assertEqual(f.run("--apply").returncode, 0)
        complete = snapshot(f.root)
        query = f.hwc.read_text().split("if (alloc_type & GRALLOC_USAGE_HW_FB) {")[1].split("}")[0]
        for usage in ("COMPOSER_CLIENT_TARGET", "GPU_RENDER_TARGET", "COMPOSER_OVERLAY"):
            self.assertIn(f"usage |= BufferUsage::{usage};", query)
        shutil.copy2(CAF_ALLOCATOR, f.hwc)
        self.assertEqual(f.run("--apply").returncode, 0)
        self.assertEqual(snapshot(f.root), complete)
        f.hwc.write_text(f.hwc.read_text() + "// local edits\n")
        before = snapshot(f.root)
        result = f.run("--apply")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unexpected CAF framebuffer usage", result.stderr)
        self.assertEqual(snapshot(f.root), before)

    def test_boot_control_incremental(self):
        f = self.fixture
        recovery = f.boot.with_suffix(".recovery.rc")
        recovery.write_bytes(b"keep recovery\n")
        self.assertEqual(f.run("--apply").returncode, 0)
        complete = snapshot(f.root)
        f.boot.write_bytes(CAF_RC)
        plan = f.run()
        self.assertEqual(plan.returncode, 0, plan.stderr)
        self.assertIn("CAF Boot Control rc: pending", plan.stdout)
        self.assertEqual(f.boot.read_bytes(), CAF_RC)
        self.assertEqual(f.run("--apply").returncode, 0)
        self.assertEqual(snapshot(f.root), complete)
        self.assertEqual(recovery.read_bytes(), b"keep recovery\n")

    def test_metadata_keeps_fstab_type(self):
        f = self.fixture
        original = f.wipe.read_bytes()
        self.assertEqual(f.run("--apply").returncode, 0)
        expected = original.replace(b"EraseVolume(METADATA_ROOT, ui, data_fstype)",
                                    b"EraseVolume(METADATA_ROOT, ui, {})")
        self.assertNotEqual(expected, original)
        self.assertEqual(f.wipe.read_bytes(), expected)
        self.assertIn(b"EraseVolume(DATA_ROOT, ui, data_fstype)", expected)
        f.wipe.write_bytes(original)
        self.assertEqual(f.run("--apply").returncode, 0)
        self.assertEqual(f.wipe.read_bytes(), expected)
        f.wipe.write_bytes(original + b"// local change\n")
        before = snapshot(f.root)
        self.assertNotEqual(f.run("--apply").returncode, 0)
        self.assertEqual(snapshot(f.root), before)

    def test_no_startup_userdata_probe(self):
        f = self.fixture
        original = f.recovery_main.read_bytes()
        self.assertEqual(f.run("--apply").returncode, 0)
        guard = (b'if (android::base::GetProperty("ro.product.vendor.device", "") '
                 b'== "J706F") return;')
        updated = f.recovery_main.read_bytes()
        self.assertEqual(updated.count(guard), 1)
        self.assertLess(updated.index(guard), updated.index(b'ensure_path_mounted("/data")'))
        # Keep the standard ADB startup and authorization policy.
        tail = b'android::base::SetLogger(android::base::StdioLogger);'
        self.assertEqual(updated[updated.index(tail):], original[original.index(tail):])

    def test_boot_control_drift(self):
        f = self.fixture
        for data in (CAF_RC + INTERFACE * 2, CAF_RC.replace(b"early_hal", b"late_start"),
                     CAF_RC + b"    disabled\n"):
            f.boot.write_bytes(data)
            before = snapshot(f.root)
            result = f.run("--apply")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unexpected CAF Boot Control rc", result.stderr)
            self.assertEqual(snapshot(f.root), before)

    def test_board_and_header_must_match(self):
        f = self.fixture
        for path, original, replacement in (
            (f.device / "BoardConfig.mk", "kernel/lenovo/sm6150", "kernel/other"),
            (f.device / "configs/kernel/BoardConfigKernel.mk", "4.14.357", "4.14.190"),
            (f.kit / "BoardConfigBpf.mk", "true", "false"),
        ):
            with self.subTest(path=path.name):
                before = path.read_text()
                path.write_text(before.replace(original, replacement))
                snapshot_before = snapshot(f.root)
                self.assertNotEqual(f.run("--apply").returncode, 0)
                self.assertEqual(snapshot(f.root), snapshot_before)
                path.write_text(before)

    def test_changed_postimage_is_not_accepted(self):
        fixture = self.fixture
        self.assertEqual(fixture.run("--apply").returncode, 0)
        art = fixture.art / "runtime/gc/collector/mark_compact.cc"
        art.write_bytes(art.read_bytes() + b"\n// changed after integration\n")
        expected = snapshot(fixture.root)
        result = fixture.run("--apply")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unexpected integrated content", result.stderr)
        self.assertEqual(snapshot(fixture.root), expected)

    def test_strict_revisions_and_kernel_pin(self):
        fixture = self.fixture
        baseline = snapshot(fixture.root)
        cases = (
            ("TEST_ART_REV", "0" * 40, "ART revision"),
            ("TEST_ART_REV", "747707d6ce1c", "invalid ART revision"),
            ("TEST_CONN_REV", "0" * 40, "Connectivity revision"),
            ("TEST_BPF_REV", "0" * 40, "system/bpf revision"),
            ("TEST_KERNEL_REV", "0" * 64, "kernel revision"),
        )
        for key, value, expected in cases:
            with self.subTest(key=key, value=value):
                result = fixture.run("--apply", **{key: value})
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected, result.stderr)
                self.assertEqual(snapshot(fixture.root), baseline)

        board_kernel = fixture.device / "configs/kernel/BoardConfigKernel.mk"
        board_kernel.write_text("J706F_KERNEL_SUFFIX := -revanta.2026.12.25\n")
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("kernel suffix", result.stderr)
        board_kernel.write_text(
            "J706F_KERNEL_SUFFIX := -revanta.2026.12.26\n"
            "J706F_KERNEL_RELEASE := 4.14.357$(J706F_KERNEL_SUFFIX)\n")
        self.assertEqual(snapshot(fixture.root), baseline)

        pin = fixture.device / "tools/d5/s630601.json"
        pin.write_text(json.dumps({"revision": "0" * 64}) + "\n")
        pinned = snapshot(fixture.root)
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("device kernel pin", result.stderr)
        self.assertEqual(snapshot(fixture.root), pinned)

    def test_failed_preflight_changes_nothing(self):
        fixture = self.fixture
        netd = fixture.conn / "bpf/progs/netd.c"
        netd.write_text(netd.read_text() + "\n// changed before preflight\n")
        changed = snapshot(fixture.root)
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Connectivity preflight", result.stderr)
        self.assertEqual(snapshot(fixture.root), changed)
        self.assertFalse((fixture.conn / "bpf/headers/include/bpf/J706fContract.h").exists())
        self.assertNotIn("4.14.357.revanta.", (
            fixture.art / "runtime/gc/collector/mark_compact.cc").read_text())

        board = fixture.device / "BoardConfig.mk"
        board.write_text(board.read_text() + "ro.bpf.kver_override=5.10.0\n")
        changed = snapshot(fixture.root)
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("system/bpf preflight", result.stderr)
        self.assertEqual(snapshot(fixture.root), changed)

    def test_failed_apply_rolls_back_art_and_connectivity(self):
        fixture = self.fixture
        integrate = fixture.kit / "integrate.sh"
        real = fixture.kit / "integrate.real.sh"
        shutil.copy2(integrate, real)
        integrate.write_text(
            "#!/bin/sh\n"
            'if [ "$2" = "--apply" ]; then\n'
            f'  bash "{real}" "$@" || exit $?\n'
            '  echo "simulated failure after Connectivity apply" >&2\n'
            "  exit 1\n"
            "fi\n"
            f'exec bash "{real}" "$@"\n')
        baseline = snapshot(fixture.root)
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("simulated failure after Connectivity apply", result.stderr)
        self.assertIn("rolled back all changes", result.stderr)
        self.assertEqual(snapshot(fixture.root), baseline)
        self.assertFalse((fixture.conn / "bpf/headers/include/bpf/J706fContract.h").exists())

    def test_partial_states_rejected_without_mutation(self):
        fixture = self.fixture
        proc = subprocess.run(
            ["bash", str(fixture.kit / "art/integrate.sh"), str(fixture.art), "--apply"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        partial = snapshot(fixture.root)
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("partial integration state", result.stderr)
        self.assertEqual(snapshot(fixture.root), partial)

        other = Fixture(Path(tempfile.mkdtemp(dir=fixture.base)))
        self.addCleanup(shutil.rmtree, other.base, True)
        proc = subprocess.run(
            ["git", "apply", "--whitespace=error-all",
             str(other.kit / "connectivity/j706f-loader.patch")],
            cwd=other.conn, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        partial = snapshot(other.root)
        result = other.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("partial Connectivity patch state", result.stderr)
        self.assertEqual(snapshot(other.root), partial)


if __name__ == "__main__":
    unittest.main()
