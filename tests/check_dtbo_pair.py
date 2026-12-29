#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise a real target-files DTBO pair on disposable regular files only."""
import argparse
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import zipfile

SPEC = importlib.util.spec_from_file_location(
    "package", Path(__file__).resolve().parents[1] / "tools/d5/package.py")
pkg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pkg)


def check(archive, report, tool, directory):
    left = directory / "images/dtbo.img"
    right = directory / "prebuilt/dtbo.img"
    partitions = pkg.sibling("partitions")
    with zipfile.ZipFile(archive) as z:
        pkg.unique_entries(z)
        for name, path in (("IMAGES", left), ("PREBUILT_IMAGES", right)):
            member = name + "/dtbo.img"
            pkg.require(0 < z.getinfo(member).file_size <= pkg.CAPACITY["dtbo"] + (1 << 20), "Unexpected size")
            path.parent.mkdir()
            path.write_bytes(z.read(member))
            raw = partitions.expand_image(path, path.with_name("raw.img"), pkg.CAPACITY["dtbo"])
            if raw != path:
                raw.replace(path)
    pkg.require(pkg.sha256(left) != pkg.sha256(right), "Expected distinct AVB salts")
    result = pkg.check_dtbo_alias(left, right, tool, report)
    rejected = []

    def reject(case, a=left, b=right, receipt=report):
        try:
            pkg.check_dtbo_alias(a, b, tool, receipt)
        except ValueError:
            rejected.append(case)
        else:
            raise AssertionError(f"Accepted invalid case {case}")

    reject("swapped-primary", right, left)
    receipt = json.loads(report.read_text())
    receipt["verified_chain"] = False
    altered = directory / "unverified.json"
    altered.write_text(json.dumps(receipt))
    reject("missing-chain", receipt=altered)
    receipt["verified_chain"] = True
    receipt["images"]["vbmeta"]["descriptors"]["dtbo"] = "0" * 64
    altered.write_text(json.dumps(receipt))
    reject("wrong-parent", receipt=altered)

    for role, path in (("images", left), ("prebuilt", right)):
        raw = path.read_bytes()
        length, start, size = struct.unpack_from(">QQQ", raw, len(raw) - 52)
        pkg.require(length < start and start + size < len(raw) - 64, "Expected padded ROW image")
        cases = {"table": length-1, "alignment": length, "avb": start,
                 "trailing": start+size, "footer": len(raw)-1}
        for case, offset in cases.items():
            with path.open("r+b") as f:
                f.seek(offset)
                f.write(bytes([raw[offset] ^ 1]))
            reject(role + "-" + case)
            with path.open("r+b") as f:
                f.seek(offset)
                f.write(raw[offset:offset+1])
    pkg.require(pkg.check_dtbo_alias(left, right, tool, report) == result, "Copies not restored")
    return {"verified": result, "rejected": rejected}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--target-files", type=Path, required=True)
    cli.add_argument("--partition-report", type=Path, required=True)
    cli.add_argument("--avbtool", type=Path, default=Path("external/avb/avbtool.py"))
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(check(args.target_files, args.partition_report, args.avbtool, Path(temp)), indent=2))
