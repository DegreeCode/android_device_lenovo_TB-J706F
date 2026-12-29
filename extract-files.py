#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate the J706F vendor tree from an unpacked S630601 ROW directory."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile

DEVICE = Path(__file__).resolve().parent
WLAN_INI = "vendor/etc/wifi/WCNSS_qcom_cfg.ini"
WLAN_RESULT = "a70c12ea198b1783d42f378141160b9fb0bb2d2f70994b1cd104c1b313c8c0af"
SOURCE_ID = {
    "ro.product.vendor.device": "J706F",
    "ro.vendor.build.version.sdk": "30",
    "ro.vendor.build.version.incremental": "TB-J706F_USR_S630601_2308281216_Q00067_ROW",
}


def read_manifest(directory):
    """Check the allowlist before extract-utils sees any paths or options."""
    pins = {}
    for line in (directory / "row-files.sha256").read_text().splitlines():
        digest, name = line.split()
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or name in pins:
            raise ValueError("Invalid or duplicate ROW pin")
        path = Path(name)
        if (not re.fullmatch(r"vendor/(bin|etc|firmware|lib|lib64|usr)/[a-zA-Z0-9_+@./-]+", name)
                or path.as_posix() != name or ".." in path.parts
                or name.endswith((".ko", "/wlan_mac.bin", "/goodix_firmware.bin"))
                or "modules" in path.parts):
            raise ValueError(f"Not a supported ROW input: {name}")
        pins[name] = digest
    names = [s.strip() for s in (directory / "proprietary-files.txt").read_text().splitlines()
             if s.strip() and not s.lstrip().startswith("#")]
    if len(names) != len(pins) or set(names) != pins.keys() or WLAN_INI not in pins:
        raise ValueError("Extraction list and ROW pins differ")
    return pins


def regular_file(root, name):
    path = root / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing or linked source file {name}")
    return path


def verify_dump(dump, pins):
    props = regular_file(dump, "vendor/build.prop").read_text().splitlines()
    for key, expected in SOURCE_ID.items():
        if [s.partition("=")[2] for s in props if s.startswith(key + "=")] != [expected]:
            raise ValueError("Expected an unpacked TB-J706F S630601 ROW vendor image")
    for name in pins:
        regular_file(dump, name)


def verify_output(tree, pins):
    # Verify the exact copied bytes. Check original bytes before any transformations.
    copied = set()
    for p in tree.rglob("*"):
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            raise ValueError("Unexpected link or special file in the output")
        if p.is_file():
            copied.add(p.relative_to(tree).as_posix())
    if copied != pins.keys():
        raise ValueError("Generated vendor file list differs from ROW pins")
    for name, expected in pins.items():
        with regular_file(tree, name).open("rb") as blob:
            if hashlib.file_digest(blob, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected S630601 file {name}")

    from configs.wifi.row_ini import sanitize

    ini = tree / WLAN_INI
    content = sanitize(ini.read_bytes())
    if hashlib.sha256(content).hexdigest() != WLAN_RESULT:
        raise ValueError("Unexpected filtered ROW WLAN configuration")
    ini.write_bytes(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path, help="local directory containing vendor/")
    dump = parser.parse_args().dump.resolve()
    if not dump.is_dir():
        parser.error("Supply a local dump directory")
    pins = read_manifest(DEVICE)
    verify_dump(dump, pins)

    root = DEVICE.parents[2]
    tools = root / "tools/extract-utils"
    if DEVICE != root / "device/lenovo/J706F" or not (tools / "extract_utils").is_dir():
        parser.error("Install at device/lenovo/J706F in LineageOS")
    sys.path[:0] = [str(DEVICE), str(tools)]
    from extract_utils.fixups_lib import lib_fixups
    from extract_utils.module import ExtractUtilsModule, ProprietaryFileType
    from extract_utils.source import DiskSource

    module = ExtractUtilsModule(
        "J706F", "lenovo",
        lib_fixups=lib_fixups,
        namespace_imports=[
            "hardware/qcom-caf/sm8150",
            "hardware/qcom-caf/wlan",
            "vendor/qcom/opensource/commonsys-intf/display",
            "vendor/qcom/opensource/display",
        ],
    )
    module.parse(regenerate=False, section=None)
    files = module.get_files(ProprietaryFileType.BLOBS)
    if {f.src for f in files} != pins.keys() or any(f.has_dst for f in files):
        parser.error("Unexpected extraction paths")

    target = Path(module.vendor_path)
    if target != root / "vendor/lenovo/J706F" or target.resolve() != target:
        parser.error("Unexpected output path")
    if target.exists() and any(target.iterdir()):
        parser.error("Expected a fresh vendor/lenovo/J706F output directory")
    if dump.is_relative_to(target) or target.is_relative_to(dump):
        parser.error("Keep the dump and generated output separate")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as stage:
        module.vendor_path = stage
        if not module.process(
            DiskSource(str(dump)), kang=False, no_cleanup=True,
            extract_factory=False, section=None,
        ):
            raise SystemExit("Could not copy the full ROW set")
        verify_output(Path(stage) / "proprietary", pins)
        from configs.wifi.ram_storage import redirect
        server = Path(stage) / "proprietary/vendor/bin/rmt_storage"
        server.write_bytes(redirect(server.read_bytes()))
        module.write_makefiles(legacy=False, extract_factory=False)
        Path(stage).rename(target)
    print(f"J706F: verified {len(pins)} S630601 files, published vendor/lenovo/J706F")


if __name__ == "__main__":
    os.umask(0o077)
    sys.dont_write_bytecode = True
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
