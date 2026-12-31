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
WLAN_POWER_RESULT = "a8913d2d88cdf9d22adc8e5e2b59193cf19583f0116e96b0302ada37a9db31d9"
GPS_CONF = "vendor/etc/gps.conf"
GPS_RESULT = "84cf7a32f6c80ebd6127e89e39edae52e8225bc9117b785706fbc5e25283e089"
IZAT_CONF = "vendor/etc/izat.conf"
IZAT_RESULT = "3f6fd539e585e02501f10e312f523a738d4afe6448c3a6da5d4008536c0f86de"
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
    if len(names) != len(pins) or set(names) != pins.keys():
        raise ValueError("Extraction list and ROW pins differ")
    if not {WLAN_INI, GPS_CONF, IZAT_CONF} <= pins.keys():
        raise ValueError("Missing required ROW configuration")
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

    from configs.peripherals.row_gnss import sanitize_gps, sanitize_izat
    from configs.wifi.row_ini import sanitize, tune_power_save

    # Check all filtered hashes before replacing any of the verified inputs.
    filtered = {}
    for name, transform, expected in (
        (WLAN_INI, sanitize, WLAN_RESULT),
        (GPS_CONF, sanitize_gps, GPS_RESULT),
        (IZAT_CONF, sanitize_izat, IZAT_RESULT),
    ):
        if name in pins:
            content = transform((tree / name).read_bytes())
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError(f"Unexpected filtered ROW configuration {name}")
            if name == WLAN_INI:
                content = tune_power_save(content)
                if hashlib.sha256(content).hexdigest() != WLAN_POWER_RESULT:
                    raise ValueError("Unexpected tuned ROW WLAN configuration")
            filtered[name] = content
    for name, content in filtered.items():
        (tree / name).write_bytes(content)


def fix_binaries(tree):
    from configs.peripherals.row_elf import (
        fix_bokeh, fix_dms, fix_fingerprint_hal, fix_fnvfb, fix_goodix, fix_widevine,
    )
    from configs.power import hvdcp_storage
    from configs.wifi import ram_storage

    for name, transform in (
        ("vendor/bin/rmt_storage", ram_storage.redirect),
        ("vendor/bin/hvdcp_opti", hvdcp_storage.redirect),
        ("vendor/lib64/libdlbdsservice.so", fix_dms),
        ("vendor/lib64/hw/fingerprint.default.so", fix_fingerprint_hal),
        ("vendor/lib64/libgoodixhwfingerprint.so", fix_goodix),
        ("vendor/lib64/libwvhidl.so", fix_widevine),
        ("vendor/lib64/libBokeh.so", fix_bokeh),
        ("vendor/lib64/libFNVfbEngineHAL.so", fix_fnvfb),
    ):
        path = regular_file(tree, name)
        path.write_bytes(transform(path.read_bytes()))


def use_platform_clearkey(bp):
    # Bnext already installs the legacy plugin for both ABIs. Keep the ROW
    # copy for verification, but let the generated PRODUCT_PACKAGES entry
    # select the platform module. The HIDL service is independent of it.
    source = bp.read_text()
    plugin = '"proprietary/vendor/lib64/mediadrm/libdrmclearkeyplugin.so"'
    modules = re.finditer(r"^cc_prebuilt_library_shared\s*\{.*?^\}[ \t]*$", source, re.M | re.S)
    blocks = [m for m in modules if plugin in m.group()]
    if (len(blocks) != 1 or source.count(plugin) != 1
            or not re.search(r'^\s*name:\s*"libdrmclearkeyplugin",', blocks[0].group(), re.M)
            or blocks[0].group().count("proprietary/") != 1):
        raise ValueError("Unexpected generated ClearKey plugin module")
    block, = blocks
    bp.write_text(source[:block.start()] + source[block.end():].removeprefix("\n"))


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
            "device/lenovo/J706F",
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
        fix_binaries(Path(stage) / "proprietary")
        module.write_makefiles(legacy=False, extract_factory=False)
        use_platform_clearkey(Path(stage) / "Android.bp")
        Path(stage).rename(target)
    print(f"J706F: verified {len(pins)} S630601 files, published vendor/lenovo/J706F")


if __name__ == "__main__":
    os.umask(0o077)
    sys.dont_write_bytecode = True
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
