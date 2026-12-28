#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Offline DT audit for Colab. Only read build outputs and write metadata."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct

FDT = 0xD00DFEED
TABLE = 0xD7B7AB1E
MSM = {"sdmmagpie": 365, "sdmmagpiep": 366, "sm6150": 355, "sm6150p": 369}
DTBO_CAPACITY = 24 * 1024 * 1024


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return sha256(data).hexdigest()


def read_file(path, max_size=DTBO_CAPACITY):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= max_size, path.name)
    return path.read_bytes()


def selectors(blob):
    """Read only the FDT root, where the Qualcomm board selectors live."""
    require(len(blob) >= 40, "short FDT")
    magic, size, pos, strings, _, version, _, _, text_size, struct_size = struct.unpack_from(">10I", blob)
    require(magic == FDT and size == len(blob) and version == 17, "FDT header")
    end = pos + struct_size
    require(40 <= pos < end <= strings <= strings + text_size <= size, "FDT section bounds")
    require(blob[pos:pos+8] == struct.pack(">II", 1, 0), "FDT root")
    pos += 8
    props = {}
    while pos + 4 <= end:
        token, = struct.unpack_from(">I", blob, pos)
        pos += 4
        if token in (1, 2):
            return props
        if token == 4:
            continue
        require(token == 3 and pos + 8 <= end, "FDT property token")
        length, off = struct.unpack_from(">II", blob, pos)
        pos += 8
        require(off < text_size and pos + length <= end, "FDT property bounds")
        keyend = blob.find(b"\0", strings + off, strings + text_size)
        require(keyend >= 0, "FDT property name")
        key = blob[strings+off:keyend].decode("ascii")
        if key in ("qcom,msm-id", "qcom,board-id", "qcom,pmic-id"):
            require(key not in props and 0 < length <= 4096 and length % 4 == 0, "FDT selector")
            props[key] = list(struct.unpack_from(f">{length//4}I", blob, pos))
        pos = (pos + length + 3) & ~3
    raise ValueError("missing FDT root terminator")


def bases(data):
    result = []
    offset = 0
    while offset < len(data):
        require(offset + 40 <= len(data), "short concatenated FDT")
        magic, size = struct.unpack_from(">II", data, offset)
        require(magic == FDT and 40 <= size <= len(data) - offset, "base FDT length")
        result.append(data[offset:offset+size])
        offset += size
    require(len(result) == 15, "exactly 15 ordered base DTBs, without RTIC, required")
    return result


def entries(data):
    require(len(data) >= 1056, "short DT table")
    header = struct.unpack_from(">8I", data)
    require(header == (TABLE, len(data), 32, 32, 32, 32, 4096, 0), "DTBO v0 header")
    pos = 32 + 32 * 32
    result = []
    for i in range(32):
        size, start, *fields = struct.unpack_from(">8I", data, 32 + i * 32)
        require(40 <= size <= len(data) - pos and start == pos and not any(fields), f"DTBO entry {i}")
        result.append(data[pos:pos+size])
        pos += size
    require(pos == len(data), "unexpected DTBO tail")
    return result


def compare(blocks, specs, group, files):
    require(len(blocks) == len(specs), "DT counts")
    results = []
    for i, (blob, spec) in enumerate(zip(blocks, specs)):
        name = spec["name"]
        require(blob == files[name], f"wrong {group} input or order at entry {i}: {name}")
        props = selectors(blob)
        match = digest(blob) == spec["sha256"] and len(blob) == spec["bytes"]
        if group == "dtbo" or name in MSM:
            require(match, f"{name} differs from ROW")
        if name in MSM:
            require(props.get("qcom,msm-id") == [MSM[name], 0] and
                    props.get("qcom,board-id") == [0, 0], f"unexpected selectors for {name}")
        results.append(dict(index=i, name=name, bytes=len(blob), sha256=digest(blob),
                            matches_row=match, selectors=props))
    return results


def packaged_dtbo(image, raw):
    require(len(image) == DTBO_CAPACITY and image[:len(raw)] == raw, "DTBO partition contents")
    magic, major, minor, original, vbmeta, length, reserved = struct.unpack_from(">4sIIQQQ28s", image, len(image)-64)
    require(magic == b"AVBf" and major == 1 and minor == 0 and not any(reserved), "DTBO AVB footer")
    require(original == len(raw) and original <= vbmeta and length >= 256 and
            vbmeta + length <= len(image)-64 and image[vbmeta:vbmeta+4] == b"AVB0", "DTBO AVB bounds")
    return dict(bytes=len(image), sha256=digest(image), original_size=original, vbmeta_offset=vbmeta,
                vbmeta_size=length, signature_checked_by_this_script=False)


def swapped_table(raw):
    """Swap two blobs on a copy, keeping valid offsets and lengths."""
    blocks = entries(raw)
    require(blocks[0] != blocks[1], "identical swap candidates")
    blocks[0], blocks[1] = blocks[1], blocks[0]
    changed = bytearray(raw)
    pos = 32 + len(blocks) * 32
    for i, blob in enumerate(blocks):
        struct.pack_into(">II", changed, 32 + i*32, len(blob), pos)
        changed[pos:pos+len(blob)] = blob
        pos += len(blob)
    return bytes(changed)


def verify(product, kernel, raw_only):
    spec = json.loads(Path(__file__).with_name("s630601.json").read_text())
    row = kernel / "row-trees"
    by_name = {p["name"]: read_file(row / (p["name"]+"."+ext))
               for group, ext in [("bases", "dtb"), ("overlays", "dtbo")] for p in spec[group]}
    for name in spec["core"]:
        path = kernel / "arch/arm64/boot/dts/qcom" / (name + ".dtb")
        require(read_file(path) == by_name[name], f"{name} Kbuild mismatch")
    base = read_file(product / "dtb.img")
    table = read_file(product / "obj/DTBO_OBJ/arch/arm64/boot/dtbo.img")
    require(base == read_file(row / "base-trees.bin"), "different boot DTB payload")
    require(table == read_file(row / "overlay-table.bin"), "different recovery DTBO payload")
    b = compare(bases(base), spec["bases"], "dtb", by_name)
    t = compare(entries(table), spec["overlays"], "dtbo", by_name)
    require(digest(table) == spec["table_sha256"], "different DT table digest")
    require(not any(x["sha256"] == spec["rtic_excluded"] for x in b), "stock RTIC present")
    changed = swapped_table(table)
    try:
        compare(entries(changed), spec["overlays"], "dtbo", by_name)
    except ValueError as err:
        require("order at entry 0" in str(err), "wrong swap rejection reason")
    else:
        raise ValueError("accepted swapped DTBO")
    report = dict(bases=b, overlays=t, kernel_core=spec["core"], base_bytes=len(base), base_sha256=digest(base),
                  changed_noncore=[x["name"] for x in b if not x["matches_row"]],
                  same_as_row_base=digest(base) == spec["row_base_sha256"],
                  table_bytes=len(table), table_sha256=digest(table), table_version=0,
                  swapped_dtbo_rejected=True, stock_rtic_included=False,
                  packaged_dtbo=None, live_device_accessed=False)
    if not raw_only:
        report["packaged_dtbo"] = packaged_dtbo(read_file(product / "dtbo.img"), table)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product-out", required=True, type=Path)
    parser.add_argument("--kernel-out", type=Path)
    parser.add_argument("--raw-only", action="store_true", help="Only check the two mkbootimg inputs")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    require(args.report.suffix == ".json" and not args.report.is_symlink(), "write a separate JSON report")
    result = verify(args.product_out, args.kernel_out or args.product_out / "obj/KERNEL_OBJ", args.raw_only)
    args.report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print("DT order and selectors verified, non-core differences", result["changed_noncore"])
    print("DTBO container inspected", bool(result["packaged_dtbo"]), "swap rejected", result["swapped_dtbo_rejected"])
