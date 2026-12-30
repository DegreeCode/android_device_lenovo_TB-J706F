#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare independent extract-utils outputs without changing an Android checkout."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

DEVICE = Path(__file__).resolve().parents[1]


def android_root():
    top = os.environ.get("ANDROID_BUILD_TOP")
    if top:
        return Path(top).resolve()
    if DEVICE.parts[-3:] == ("device", "lenovo", "J706F"):
        return DEVICE.parents[2]
    return None


def inventory(directory):
    records = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"Unexpected output type: {path.name}")
        if path.is_file():
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            records[path.relative_to(directory).as_posix()] = digest
    return records


def generate(root, tools, dump):
    src = root / "device/lenovo/J706F"
    shutil.copytree(DEVICE, src, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
    # extract-utils derives the Android root from its own real location.
    shutil.copytree(tools, root / "tools/extract-utils",
                    ignore=shutil.ignore_patterns(".git", "__pycache__"))
    subprocess.run([sys.executable, "-B", str(src / "extract-files.py"), str(dump)],
                   cwd=root, check=True)
    target = root / "vendor/lenovo/J706F"
    records = inventory(target)
    for required in ("Android.bp", "Android.mk", "BoardConfigVendor.mk", "J706F-vendor.mk"):
        if required not in records:
            raise ValueError(f"No generated {required}")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path, help="local ROW dump root containing vendor/")
    parser.add_argument("--tools", type=Path,
                        help="LineageOS extract-utils directory (default: tools/extract-utils under the Android root)")
    args = parser.parse_args()
    tools = args.tools
    if tools is None:
        root = android_root()
        if root is None:
            parser.error("Pass --tools or set ANDROID_BUILD_TOP (standalone checkout)")
        tools = root / "tools/extract-utils"
    dump, tools = args.dump.resolve(), tools.resolve()
    if not (tools / "extract_utils/module.py").is_file():
        parser.error("Point --tools to LineageOS tools/extract-utils")
    if not (dump / "vendor/build.prop").is_file():
        parser.error("Supply an unpacked S630601 ROW dump")
    with tempfile.TemporaryDirectory(prefix="j706f-replay-") as temp:
        first = generate(Path(temp) / "first", tools, dump)
        second = generate(Path(temp) / "second", tools, dump)
    if first != second:
        changed = sorted(name for name in first.keys() | second.keys()
                         if first.get(name) != second.get(name))
        raise SystemExit("Vendor replay mismatch: " + ", ".join(changed))
    fingerprint = hashlib.sha256()
    for name, digest in sorted(first.items()):
        fingerprint.update(f"{digest}  {name}\n".encode())
    print(f"Two clean outputs match, files={len(first)}, sha256={fingerprint.hexdigest()}")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
