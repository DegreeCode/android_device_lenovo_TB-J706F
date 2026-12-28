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
KIT_SRC = KERNEL_TREE / "scripts/tb-j706f/lineage24"
TOOL = ROOT / "tools/d5/integrate_sources.py"

ART_REV = "747707d6ce1c145f2249f120c692e0aeb2b8a257"
CONN_REV = "7c04d866538e6f689823b769fb5c1e614ca0e295"
BPF_REV = "1787201ef62581ee5532fdb1e5b0cbc3fb137dab"
KERNEL_REV = "6388303936e19a3b9bb306b8c09ad2e853afea076f2322108c7382ca01351f43"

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
            "J706F_KERNEL_SUFFIX := -revanta.2026.12.25\n"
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


@unittest.skipUnless((WORK / "bpf13/clean-connectivity").is_dir() and KIT_SRC.is_dir(),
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
        self.assertIn("m com.android.tethering", result.stdout)
        self.assertEqual(snapshot(fixture.root), baseline)

        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Applied ART patch (1 file)", result.stdout)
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
        board_kernel.write_text("J706F_KERNEL_SUFFIX := -revanta.2026.12.24\n")
        result = fixture.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("kernel suffix", result.stderr)
        board_kernel.write_text(
            "J706F_KERNEL_SUFFIX := -revanta.2026.12.25\n"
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
