#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Dry-run or apply the pinned J706F LineageOS 24 source integration.

Run from an Android source root. The default is an offline dry run; --apply
integrates CAF display and Boot Control, recovery, ART and Connectivity transactionally.
The device and kernel repositories are read only.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


PLATFORM = json.loads(Path(__file__).with_name("platform-revisions.json").read_text())
ART_REV = PLATFORM["art"]
CONNECTIVITY_REV = PLATFORM["packages/modules/Connectivity"]
SYSTEM_BPF_REV = PLATFORM["system/bpf"]
KERNEL_REV = "8c1bb7628c312c204bd51ca6dde208ffb911febf6434dbb7d25d6e1f099d3208"
KERNEL_SUFFIX = "-revanta.2026.12.26"

DEVICE = Path("device/lenovo/J706F")
KERNEL = Path("kernel/lenovo/sm6150")
ART = Path("art")
CONNECTIVITY = Path("packages/modules/Connectivity")
SYSTEM_BPF = Path("system/bpf")
BOOT_RC = Path("hardware/qcom-caf/bootctrl/aidl/android.hardware.boot-service.qti.rc")
HWC_ALLOCATOR = Path("hardware/qcom-caf/sm8150/display/sdm/libs/hwc2/hwc_buffer_allocator.cpp")
RECOVERY_MAIN = Path("bootable/recovery/recovery_main.cpp")
WIPE_SOURCE = Path("bootable/recovery/install/wipe_data.cpp")
# Pin only the touched inputs. CAF recovery already advertises its interface.
SOURCE_EDITS = {
    HWC_ALLOCATOR: (
        "CAF framebuffer usage",
        "510d02f524d601c6c85578ab1ad902b53f04c3ee1ae7b4e7606039ae8a62bed0",
        b"    usage |= BufferUsage::COMPOSER_CLIENT_TARGET;\n",
        b"    // Match FramebufferSurface so gralloc consults the GPU UBWC policy.\n"
        b"    usage |= BufferUsage::COMPOSER_CLIENT_TARGET;\n"
        b"    usage |= BufferUsage::GPU_RENDER_TARGET;\n"
        b"    usage |= BufferUsage::COMPOSER_OVERLAY;\n",
    ),
    BOOT_RC: (
        "CAF Boot Control rc",
        "6fc5cb92af56344cffebbe7c23a2b9f366e1ccb0e317e014bcb1e7a624aad446",
        b"    group root\n",
        b"    group root\n    interface aidl android.hardware.boot.IBootControl/default\n",
    ),
    RECOVERY_MAIN: (
        "Lineage Recovery userdata probe",
        "65371e3ef7c0729d029e5764b060b1c805115c0c560f5277b039b4317e9f5556",
        b"static void copy_userdata_files() {\n",
        b"static void copy_userdata_files() {\n"
        b"  // Even a read-only mount can update F2FS checkpoints on this device.\n"
        b'  if (android::base::GetProperty("ro.product.vendor.device", "") == "J706F") return;\n',
    ),
    WIPE_SOURCE: (
        "Lineage Recovery wipe",
        "17a1e55f43f464c024fd572300b85b51a78d43b696adc0a18637f7e5856f4915",
        b"EraseVolume(METADATA_ROOT, ui, data_fstype)",
        b"EraseVolume(METADATA_ROOT, ui, {})",
    ),
}
KIT = KERNEL / "scripts/tb-j706f/lineage24"
BOARD_INCLUDE = "include $(TARGET_KERNEL_SOURCE)/scripts/tb-j706f/lineage24/BoardConfigBpf.mk"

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


class IntegrationError(ValueError):
    """Unexpected inputs or a failed source update."""


def require(ok, message):
    if not ok:
        raise IntegrationError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(argv, cwd=None, check=True, stage=None):
    env = dict(os.environ, LC_ALL="C", GIT_NO_LAZY_FETCH="1",
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
               PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([str(x) for x in argv], cwd=cwd, env=env,
                          capture_output=True, text=True, errors="replace")
    if check and proc.returncode:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        detail = lines[-1] if lines else f"exit {proc.returncode}"
        raise IntegrationError(f"{stage or argv[0]} failed: {detail}")
    return proc


def git_head(repo, label):
    proc = run(["git", "-C", repo, "rev-parse", "HEAD"],
               stage=f"Cannot read {label} revision")
    revision = proc.stdout.strip()
    require(re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision),
            f"invalid {label} revision")
    return revision


def check_revisions(entries):
    problems = []
    for label, repo, expected in entries:
        try:
            actual = git_head(repo, label)
            if actual != expected:
                problems.append(f"{label} revision {actual} is not pinned {expected}")
        except IntegrationError as error:
            problems.append(str(error))
    require(not problems, "; ".join(problems))


def check_kernel(device, kernel):
    spec = json.loads((device / "tools/d5/s630601.json").read_text())
    require(spec.get("revision") == KERNEL_REV, "unexpected device kernel pin")
    config = (device / "configs/kernel/BoardConfigKernel.mk").read_text()
    suffix = re.findall(r"^\s*J706F_KERNEL_SUFFIX\s*:=\s*(\S+)\s*(?:#.*)?$", config, re.M)
    require(suffix == [KERNEL_SUFFIX], "unexpected device kernel suffix")
    require(git_head(kernel, "kernel") == KERNEL_REV, "unexpected kernel revision")
    board = (device / "BoardConfig.mk").read_text().splitlines()
    definition = "TARGET_KERNEL_SOURCE := kernel/lenovo/sm6150"
    require(board.count(definition) == 1 and board.count(BOARD_INCLUDE) == 1 and
            board.index(definition) < board.index(BOARD_INCLUDE), "expected one J706F BPF include after kernel selection")
    require(config.splitlines().count("J706F_KERNEL_RELEASE := 4.14.357$(J706F_KERNEL_SUFFIX)") == 1,
            "invalid kernel release prefix")
    require(sha256(kernel / "scripts/tb-j706f/lineage24/BoardConfigBpf.mk") ==
            "e28170dfbb51b04463d316c025b6068e2555f4d81f34bfa20fec84880f0aa952",
            "changed BPF build hook")


def patch_paths(patch):
    text = patch.read_text()
    paths = []
    for match in re.finditer(r"^diff --git a/(\S+) b/(\S+)$", text, re.M):
        left, right = match.groups()
        require(left == right, f"unsupported rename in {patch.name}")
        require(not Path(right).is_absolute() and ".." not in Path(right).parts, "unsafe patch path")
        paths.append(right)
    require(bool(paths), f"no file paths in {patch.name}")
    return paths


def reverse_checks(repo, patches):
    proc = run(["git", "apply", "--reverse", "--check", "--whitespace=error-all",
                *patches], cwd=repo, check=False)
    return proc.returncode == 0


def snapshot(repo, paths):
    saved = []
    for relative in paths:
        path = repo / relative
        if path.resolve() != path or (path.exists() and not path.is_file()):
            raise IntegrationError(f"unexpected non-regular patch target: {relative}")
        if path.exists():
            saved.append((path, True, path.read_bytes(), stat.S_IMODE(path.stat().st_mode)))
        else:
            saved.append((path, False, None, None))
    return saved


def rollback(saved):
    failures = []
    for path, existed, data, mode in reversed(saved):
        try:
            if existed:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                os.chmod(path, mode)
            elif path.exists() or path.is_symlink():
                path.unlink()
        except OSError as error:
            failures.append(f"{path.name}: {error}")
    require(not failures, "rollback failed: " + "; ".join(failures))


def verify_patched(root):
    # A reverse-applicable patch alone cannot detect unrelated edits in
    # the same file. Pin the postimages of the 17 affected files.
    lines = Path(__file__).with_name("integrated.sha256").read_text().splitlines()
    require(len(lines) == 17, "incomplete integration lock")
    for line in lines:
        digest, name = line.split()
        path = root / name
        require(path.resolve() == path and path.is_file() and sha256(path) == digest,
                f"unexpected integrated content in {name}")


def pending_edits(root):
    """Allow each pinned file in its original or exact integrated state."""
    changes = {}
    for path, (label, digest, old, new) in SOURCE_EDITS.items():
        target = root / path
        require(target.is_file() and target.resolve() == target, f"missing or linked {label}")
        data = target.read_bytes()
        if hashlib.sha256(data).hexdigest() == digest:
            require(data.count(old) == 1, f"missing patch context in {label}")
            changes[path] = data.replace(old, new)
        else:
            require(data.count(new) == 1 and hashlib.sha256(data.replace(new, old)).hexdigest() == digest,
                    f"unexpected {label}")
    return changes


def preflight(root):
    root = Path(root).resolve()
    require(root.is_dir(), "Android source root does not exist")
    paths = {
        "device": root / DEVICE,
        "kernel": root / KERNEL,
        "art": root / ART,
        "connectivity": root / CONNECTIVITY,
        "bpf": root / SYSTEM_BPF,
    }
    missing = [name for name, path in paths.items() if not path.is_dir()]
    require(not missing,
            "Run from an Android source root; missing: " + ", ".join(missing))
    kit = root / KIT
    missing_kit = [name for name in KIT_FILES if not (kit / name).is_file()]
    require(not missing_kit,
            "pinned .26 kernel kit is incomplete: " + ", ".join(missing_kit))

    check_kernel(paths["device"], paths["kernel"])
    check_revisions([
        ("ART", paths["art"], ART_REV),
        ("Connectivity", paths["connectivity"], CONNECTIVITY_REV),
        ("system/bpf", paths["bpf"], SYSTEM_BPF_REV),
    ])

    art_patch = kit / "art/j706f-uffd-move.patch"
    loader_patch = kit / "connectivity/j706f-loader.patch"
    objects_patch = kit / "objects/j706f-objects.patch"
    art_patch = art_patch.resolve()
    loader_patch = loader_patch.resolve()
    objects_patch = objects_patch.resolve()

    proc = run([sys.executable, "-B", kit / "platform/check_source.py",
                "--sources", paths["bpf"], "--properties", paths["device"]],
               stage="system/bpf preflight")
    bpf_summary = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "PASS"

    art_patched = reverse_checks(paths["art"], [art_patch])
    loader_patched = reverse_checks(paths["connectivity"], [loader_patch])
    objects_patched = reverse_checks(paths["connectivity"], [objects_patch])
    require(loader_patched == objects_patched,
            "partial Connectivity patch state; restore a clean or fully patched checkout")
    conn_patched = loader_patched and objects_patched
    if art_patched != conn_patched:
        art_state = "applied" if art_patched else "not applied"
        conn_state = "applied" if conn_patched else "not applied"
        raise IntegrationError(
            f"partial integration state: ART {art_state}, Connectivity {conn_state}; "
            "restore a clean or fully integrated tree")
    state = "already-applied" if art_patched else "baseline"

    if state == "baseline":
        art_check = run(["bash", kit / "art/integrate.sh", paths["art"], "--check"],
                        stage="ART preflight")
        conn_check = run(["bash", kit / "integrate.sh", paths["connectivity"], "--check"],
                         stage="Connectivity preflight")
        art_summary = (art_check.stdout or art_check.stderr).strip().splitlines()
        conn_summary = (conn_check.stdout or conn_check.stderr).strip().splitlines()
        summaries = {
            "art": art_summary[-1] if art_summary else "check passed",
            "connectivity": conn_summary[-1] if conn_summary else "check passed",
        }
    else:
        run(["bash", kit / "art/integrate.sh", paths["art"], "--check"],
            stage="ART applied-state check")
        for patch in (loader_patch, objects_patch):
            require(reverse_checks(paths["connectivity"], [patch]),
                    "Connectivity patches are not reversible")
        run([sys.executable, "-B", kit / "connectivity/verify-loader.py",
             paths["connectivity"], kit / "objects/qa/check_elf.py"],
            stage="Connectivity applied-state check")
        summaries = {
            "art": "J706F MOVE probe already present",
            "connectivity": "patched loader verified",
        }

        verify_patched(root)

    art_files = patch_paths(art_patch)
    conn_files = patch_paths(loader_patch) + patch_paths(objects_patch)
    modified = sum((paths["connectivity"] / name).exists() for name in conn_files)
    return {
        "root": root,
        "edits": pending_edits(root),
        "paths": paths,
        "kit": kit,
        "patches": {
            "art": art_patch,
            "loader": loader_patch,
            "objects": objects_patch,
        },
        "state": state,
        "bpf_summary": bpf_summary,
        "summaries": summaries,
        "art_files": art_files,
        "conn_files": conn_files,
        "conn_modified": modified,
        "conn_added": len(conn_files) - modified,
    }


def describe_plan(plan):
    return (plan["art_files"], plan["conn_files"],
            plan["conn_modified"], plan["conn_added"])


def report(plan, action):
    print("J706F LineageOS 24 source integration")
    print(f"  kernel 4.14.357{KERNEL_SUFFIX} ({KERNEL_REV[:12]})")
    print(f"  ART:         {ART_REV[:12]} [{plan['state']}] {plan['summaries']['art']}")
    print(f"  Connectivity: {CONNECTIVITY_REV[:12]} [{plan['state']}] "
          f"{plan['summaries']['connectivity']}")
    print(f"  system/bpf:  {SYSTEM_BPF_REV[:12]} [{plan['bpf_summary']}]")
    for path, (label, *_) in SOURCE_EDITS.items():
        print(f"  {label}: " + ("pending" if path in plan["edits"] else "integrated"))

    art_files, conn_files, modified, added = describe_plan(plan)
    if plan["state"] == "already-applied":
        if plan["edits"]:
            print("Dry run: rerun with --apply for the pending changes.")
        elif action == "apply":
            print("Already integrated. No files changed.")
        else:
            print("Dry run confirms all patches are already applied.")
    elif action == "dry-run":
        print("Dry run: no files changed.")
        print(f"  would apply ART patch to {len(art_files)} file ({', '.join(art_files)})")
        print(f"  would apply Connectivity patches to {len(conn_files)} files "
              f"({modified} modified, {added} new)")
        print("  run again with --apply to apply the source changes transactionally")
    else:
        print(f"Applied ART patch ({len(art_files)} file) and Connectivity patches "
              f"({len(conn_files)} files: {modified} modified, {added} new).")
    print("Rebuild the platform, vendor and recovery images and inspect the resulting artifacts.")


def apply_platform(plan):
    paths = plan["paths"]
    kit = plan["kit"]
    run(["bash", kit / "art/integrate.sh", paths["art"], "--apply"],
        stage="ART apply")
    run(["bash", kit / "integrate.sh", paths["connectivity"], "--apply"],
        stage="Connectivity apply")
    require(reverse_checks(paths["art"], [plan["patches"]["art"]]),
            "ART patch is not present after apply")
    require(reverse_checks(paths["connectivity"],
                           [plan["patches"]["loader"], plan["patches"]["objects"]]),
            "Connectivity patches are not present after apply")
    run([sys.executable, "-B", kit / "connectivity/verify-loader.py",
         paths["connectivity"], kit / "objects/qa/check_elf.py"],
        stage="Connectivity post-apply verification")
    verify_patched(plan["root"])


def apply(plan):
    root, paths = plan["root"], plan["paths"]
    saved = []
    if plan["state"] == "baseline":
        saved.extend(snapshot(paths["art"], plan["art_files"]))
        saved.extend(snapshot(paths["connectivity"], plan["conn_files"]))
    require(pending_edits(root) == plan["edits"], "source changes after preflight")
    saved.extend(snapshot(root, plan["edits"]))
    try:
        for path, content in plan["edits"].items():
            (root / path).write_bytes(content)
        if plan["state"] == "baseline":
            apply_platform(plan)
        require(not pending_edits(root), "display, Boot Control or recovery integration failed")
    except (Exception, KeyboardInterrupt) as error:
        try:
            rollback(saved)
        except IntegrationError as rollback_error:
            raise IntegrationError(f"{error}; {rollback_error}") from error
        if isinstance(error, IntegrationError):
            raise IntegrationError(f"{error}; rolled back all changes") from error
        raise IntegrationError(f"unexpected apply failure ({type(error).__name__}); "
                               "rolled back all changes") from error


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Offline dry run or explicit --apply of the pinned J706F ART, "
                    "Connectivity, display, Boot Control, recovery and system/bpf integration from an Android root.")
    parser.add_argument("--apply", action="store_true",
                        help="apply patches transactionally; default is a dry run")
    parser.add_argument("--root", type=Path, default=Path.cwd(),
                        help="Android source root (default: current directory)")
    args = parser.parse_args(argv)
    try:
        plan = preflight(args.root)
        if args.apply and (plan["state"] == "baseline" or plan["edits"]):
            apply(plan)
            for path in plan["edits"]:
                print(f"Updated {path}")
            plan["edits"] = {}
            if plan["state"] == "already-applied":
                print("ART and Connectivity were already integrated.")
                return 0
            plan["state"] = "applied"
            plan["summaries"] = {
                "art": "J706F MOVE probe applied and verified",
                "connectivity": "patches applied and loader verified",
            }
            report(plan, "apply")
        else:
            report(plan, "apply" if args.apply else "dry-run")
        return 0
    except (IntegrationError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"integrate_sources: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
