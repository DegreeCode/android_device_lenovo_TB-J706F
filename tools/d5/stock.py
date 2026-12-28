#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Identify offline S630601 ROW restore inputs. Never open a block device."""

import argparse
import hashlib
import json
from pathlib import Path
import stat


# Reference service ZIP and the nine original files from its offline reconstruction.
ARCHIVE = "45b22e6f9800ed903ac870332d75e8037073712ceea1304758ed3e358f1a51b3"
IMAGES = {
    "boot.img": "26c3943638a48a40de88b7d24faf3dfd94accfacaf66b23858fe0cb7efcb2fda",
    "dtbo.img": "18ae19a59852665e6d26c39cb32a5a55860fc6370ac63c244a818d2373975942",
    "product.img": "8cfceaee7603260489487bb5195c6ed70bc0bcb11c1f23870e07b7f7175d9df1",
    "recovery.img": "dd9f3d87a082d9ec3e7fa5a22c710001bd9e294b72ac45af08fc64874307ed89",
    "system.img": "4ef92dc854a7177f93683069778ca3deab5496da4a590c68821240ca1bce2184",
    "system_ext.img": "10735f4ad7d3e5feebd320326c10a33b093b29135325d97dda935475a618eab2",
    "vbmeta.img": "18ca8089a197329538e489ce2fc7eee93ceb057be2dc0eec424fb78f4977d1f8",
    "vbmeta_system.img": "ca9cc4eb3f14f969b8df20a79c6e82a7bccce8e5e2941c75fa728ad7b4c10843",
    "vendor.img": "20ddb56fa02836bba1c276efa2d6463f73e3c05698f1df2ed4269d7a160b3478"
}


def check_file(path, expected):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"Expected a regular file: {path.name}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"S630601 checksum mismatch: {path.name}")


def verify(archive, images=None):
    check_file(archive, ARCHIVE)
    if images is not None:
        if not stat.S_ISDIR(images.lstat().st_mode):
            raise ValueError("Expected an unpacked stock image directory")
        for name, expected in IMAGES.items():
            check_file(images / name, expected)
    return {"scope": "S630601 ROW reference files", "archive_sha256": ARCHIVE,
            "images_checked": len(IMAGES) if images is not None else 0,
            "device_checked": False, "relock_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--images", type=Path, help="original files, without partition padding")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.archive, args.images), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))
