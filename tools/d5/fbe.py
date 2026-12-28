#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate the ROW FBE inputs and installed product files offline."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

TREE = Path(__file__).resolve().parents[2]
FSTAB_SHA = "b42590dd0104423016d9add293e50eede421ba3fec93c8ae4c1f82e99c260557"
PROPERTY = "ro.crypto.volume.filenames_mode=aes-256-cts"
SECURITY = {
    "android.hardware.keymaster": ("4.0", "IKeymasterDevice"),
    "android.hardware.gatekeeper": ("1.0", "IGatekeeper"),
    "vendor.qti.hardware.qseecom": ("1.0", "IQSEECom"),
}
REQUIRED_CONFIG = ("F2FS_FS_ENCRYPTION", "FS_ENCRYPTION_INLINE_CRYPT",
                   "BLK_INLINE_ENCRYPTION", "SCSI_UFS_CRYPTO", "SCSI_UFS_CRYPTO_QTI")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def regular(path):
    require(path.is_file() and not path.is_symlink(), f"Missing or linked {path.name}")
    return path.read_bytes()


def fstab(raw):
    rows = {}
    for line in raw.decode().splitlines():
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        require(len(fields) == 5, "Invalid mount entry")
        src, target, fs, options, flags = fields
        require(target not in rows, f"Duplicate mount {target}")
        flags = set(flags.split(","))
        require(not {"formattable", "nofail"} & flags, "Unsafe mount flags")
        rows[target] = (src, fs, set(options.split(",")), flags)
    src, fs, opts, flags = rows["/data"]
    require(src == "/dev/block/by-name/userdata" and fs == "f2fs" and
            "inlinecrypt" in opts and
            {"fileencryption=ice", "wrappedkey", "latemount", "checkpoint=fs"} <= flags,
            "ROW userdata settings changed")
    src, fs, _, flags = rows["/metadata"]
    require(src == "/dev/block/by-name/metadata" and fs == "ext4" and
            "first_stage_mount" in flags and "wrappedkey" not in flags,
            "ROW metadata settings changed")
    require(hashlib.sha256(raw).hexdigest() == FSTAB_SHA, "Unreviewed ROW fstab")


def interfaces(xml):
    manifest = ET.fromstring(xml)
    require(manifest.tag == "manifest" and manifest.get("type") == "device",
            "Expected a device manifest")
    for name, (version, interface) in SECURITY.items():
        hals = [h for h in manifest.findall("hal") if h.findtext("name") == name]
        require(len(hals) == 1, f"Missing or duplicate {name}")
        hal = hals[0]
        fq = f"@{version}::{interface}/default"
        found = any(n.text == fq for n in hal.findall("fqname"))
        if not found and version in [v.text for v in hal.findall("version")]:
            found = any(i.findtext("name") == interface and
                        any(n.text == "default" for n in i.findall("instance"))
                        for i in hal.findall("interface"))
        require(hal.get("format") == "hidl" and hal.findtext("transport") == "hwbinder"
                and found, f"Unexpected security HAL {name}")


def volume_properties(text):
    lines = [s.strip() for s in text.splitlines()]
    require([s for s in lines if s.startswith("ro.crypto.volume.")] == [PROPERTY],
            "Unexpected adoptable storage settings")


def verify(tree, product=None):
    source = regular(tree / "rootdir/etc/fstab.qcom")
    fstab(source)
    interfaces(regular(tree / "configs/security/manifest.xml"))
    mk = (tree / "device.mk").read_text()
    require(re.findall(r"^PRODUCT_SHIPPING_API_LEVEL\s*:=\s*(\d+)\s*$", mk, re.M) == ["29"],
            "Expected shipping API 29")
    require(mk.splitlines().count("$(call inherit-product, device/lenovo/J706F/configs/fbe/fbe.mk)") == 1,
            "FBE product settings not included")
    settings = (tree / "configs/fbe/fbe.mk").read_text().splitlines()
    require([line for line in settings if line and not line.startswith("#")] ==
            ["PRODUCT_SYSTEM_PROPERTIES += " + PROPERTY], "Unexpected FBE make settings")
    if product is not None:
        for name in ("vendor/etc/fstab.qcom", "ramdisk/fstab.qcom", "ramdisk/fstab.default"):
            require(regular(product / name) == source, f"Stale installed {name}")
        config = regular(product / "obj/KERNEL_OBJ/.config").decode().splitlines()
        for key in REQUIRED_CONFIG:
            require(f"CONFIG_{key}=y" in config, f"Missing CONFIG_{key}")
        interfaces(regular(product / "vendor/etc/vintf/manifest.xml"))
        volume_properties(regular(product / "system/build.prop").decode())
    return {"shipping_api": 29, "fstab_sha256": FSTAB_SHA, "product_checked": product is not None,
            "live_keys_verified": False, "migration_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", type=Path, help="complete Android product output directory")
    options = parser.parse_args()
    try:
        print(json.dumps(verify(TREE, options.product), indent=2))
    except (KeyError, ValueError, OSError, ET.ParseError) as exc:
        parser.error(str(exc))
