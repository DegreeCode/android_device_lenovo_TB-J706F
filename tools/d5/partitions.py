#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check J706F AVB and physical LP allocations using local Android build outputs.

The default requires the complete candidate, a populated super.img and
independently pinned AVB public key digests. --boot-only checks just the three
physical hash footers. It never asserts trust in a chain that was not built.
"""

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile


# LineageOS android_external_avb 01ecfc9c3df4fbe3e785185742f3313252e70a18.
# Pin the parser because _parse_image and _load_vbmeta_blob are internal APIs.
AVBTOOL_SHA256 = "aa080bb3dd613cbbcaea410a8cff62225811fc79a4af05613a63ec3acec7ab92"
PHYSICAL = {"boot": 67108864, "recovery": 100663296, "dtbo": 25165824}
META = {"vbmeta": "SHA256_RSA4096", "vbmeta_system": "SHA256_RSA2048"}
LOGICAL = ("system", "system_ext", "product", "vendor")
COVERED = {"vbmeta": set(PHYSICAL) | {"vendor", "vbmeta_system"},
           "vbmeta_system": {"system", "system_ext", "product"}}
SUPER = 12884901888
GROUP = 6438256640
ALIGN = 1048576
BLOCK = 4096
SECTOR = 512
SLOT_SIZE = 65536
SLOTS = 3
ROW_SYSTEM_INDEX = 1691193600  # S630601 image value, independent of the platform SPL.


class Invalid(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_avbtool(path):
    require(path.is_file() and file_digest(path) == AVBTOOL_SHA256, "unrecognized avbtool.py")
    spec = importlib.util.spec_from_file_location("j706f_avbtool", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def image_path(root, name):
    path = root / (name + ".img")
    require(path.is_file() and not path.is_symlink(), "expected a regular " + path.name)
    return path


def read_at(image, offset, size):
    image.seek(offset)
    data = image.read(size)
    require(len(data) == size, "short image read")
    return data


def ranges_digest(image, ranges):
    digest = hashlib.sha256()
    for start, length in ranges:
        while length:
            chunk = min(length, 4 * ALIGN)
            digest.update(read_at(image, start, chunk))
            length -= chunk
            start += chunk
    return digest.hexdigest()


def check_capacity(name, expanded):
    limit = PHYSICAL.get(name, 65536 if name in META else GROUP)
    require(0 < expanded <= limit and expanded % BLOCK == 0, name + " partition size")
    if name in PHYSICAL:
        # The footer must be at the end of its destination GPT partition.
        require(expanded == limit, name + " footer not at GPT boundary")


def check_footer(name, size, footer, vbmeta_bytes, desc):
    require(footer and (footer.version_major, footer.version_minor) == (1, 0),
            name + " footer version")
    require(footer.vbmeta_size == vbmeta_bytes and 0 < vbmeta_bytes <= 65536,
            name + " footer metadata size")
    offset = footer.vbmeta_offset
    require(offset % BLOCK == 0 and offset + vbmeta_bytes <= size - BLOCK,
            name + " footer bounds")
    require(0 < footer.original_image_size == desc.image_size <= offset, name + " descriptor length")
    if name in PHYSICAL:
        require(desc.digest and desc.hash_algorithm == "sha256" and offset - desc.image_size < BLOCK,
                name + " content hash or padding")
    else:
        require(desc.root_digest and desc.tree_size > 0 and desc.tree_offset == desc.image_size
                and desc.data_block_size == desc.hash_block_size == BLOCK
                and desc.dm_verity_version == 1, name + " hashtree")
        end = desc.tree_offset + desc.tree_size
        if desc.fec_num_roots:
            require(desc.fec_offset == end and desc.fec_size > 0, name + " FEC bounds")
            end += desc.fec_size
        else:
            require(desc.fec_offset == desc.fec_size == 0, name + " unexpected FEC offsets")
        require(end <= offset, name + " hashtree overlaps metadata")


def check_signature(av, name, header, raw, pin, index):
    require(index == header.rollback_index and header.rollback_index_location == 0,
            name + " rollback index")
    offset = header.SIZE + header.authentication_data_block_size + header.public_key_offset
    key = raw[offset:offset + header.public_key_size]
    require(len(key) == header.public_key_size > 0 and sha(key) == pin, name + " public key")
    require(av.verify_vbmeta_signature(header, raw), name + " invalid signature")
    # Exercise the same verifier on an in-memory copy with a changed signature.
    altered = bytearray(raw)
    require(header.signature_size > 0, name + " missing signature")
    altered[header.SIZE + header.signature_offset + header.signature_size - 1] ^= 1
    with contextlib.redirect_stderr(io.StringIO()):
        require(not av.verify_vbmeta_signature(header, bytes(altered)),
                name + " damaged signature accepted")


@contextlib.contextmanager
def opened_image(av, path):
    image = av.ImageHandler(str(path), read_only=True)
    with image._image:
        yield image


def inspect_image(av, path, image, trust):
    name = path.stem
    check_capacity(name, image.image_size)
    tool = av.Avb()
    footer, h, descriptors, size = tool._parse_image(image)
    raw = tool._load_vbmeta_blob(image)
    algorithm = av.lookup_algorithm_by_type(h.algorithm_type)[0]
    require(algorithm == META.get(name, "NONE") and h.flags == 0, name + " algorithm or flags")
    require(len(raw) == h.SIZE + h.authentication_data_block_size + h.auxiliary_data_block_size,
            name + " truncated vbmeta")
    rows = {}
    for d in descriptors:
        if isinstance(d, (av.AvbPropertyDescriptor, av.AvbKernelCmdlineDescriptor)):
            continue
        target = getattr(d, "partition_name", None)
        require(target in COVERED.get(name, {name}) and target not in rows, name + " unexpected descriptor")
        if target == "vbmeta_system":
            require(isinstance(d, av.AvbChainPartitionDescriptor) and d.flags == 0
                    and d.rollback_index_location == 2 and sha(d.public_key) == trust[target][0],
                    "vbmeta_system chain location or key")
        elif target in PHYSICAL:
            require(isinstance(d, av.AvbHashDescriptor) and d.flags == 0, target + " hash flags")
        else:
            # Bit 1 is CHECK_AT_MOST_ONCE. DO_NOT_USE_AB is never allowed.
            require(isinstance(d, av.AvbHashtreeDescriptor) and d.flags in (0, 2),
                    target + " hashtree flags")
        rows[target] = d
    require(set(rows) == COVERED.get(name, {name}), name + " incomplete coverage")
    info = {"sha256": file_digest(path), "file_bytes": path.stat().st_size,
            "expanded_bytes": size, "algorithm": algorithm,
            "rollback_index": h.rollback_index,
            "descriptors": {n: sha(d.encode()) for n, d in rows.items()}}
    if name in META:
        require(footer is None, name + " unexpected footer")
        check_signature(av, name, h, raw, *trust[name])
        info.update(public_key_sha256=trust[name][0], damaged_signature_rejected=True)
    else:
        require(h.public_key_size == h.rollback_index == h.rollback_index_location == 0,
                name + " unexpected leaf signing settings")
        check_footer(name, size, footer, len(raw), rows[name])
        info.update(original_bytes=footer.original_image_size, vbmeta_offset=footer.vbmeta_offset,
                    vbmeta_bytes=footer.vbmeta_size)
        if name in LOGICAL:
            info["expanded_sha256"] = ranges_digest(image, [(0, size)])
    return info


def check_coverage(reports):
    for parent, targets in COVERED.items():
        require(set(reports[parent]["descriptors"]) == targets, parent + " missing descriptors")
        for child in targets - META.keys():
            require(reports[parent]["descriptors"][child] == reports[child]["descriptors"][child],
                    child + " descriptor differs from signed parent")


def take_metadata(image):
    require(image.image_size == SUPER, "super expanded size")
    geometry = read_at(image, BLOCK, BLOCK)
    require(geometry == read_at(image, 2 * BLOCK, BLOCK), "LP geometry copies differ")
    # All six copies in a freshly packaged conventional A/B super must agree.
    first = read_at(image, 3 * BLOCK, SLOT_SIZE)
    for i in range(1, SLOTS * 2):
        require(first == read_at(image, 3 * BLOCK + i * SLOT_SIZE, SLOT_SIZE),
                "LP metadata copies differ")
    return geometry + first


def lp_layout(compact, required):
    """Decode the packed liblp tables from a compact or extracted metadata copy."""
    geometry, data = compact[:BLOCK], compact[BLOCK:]
    require(struct.unpack_from("<II", geometry) == (0x616C4467, 52), "LP geometry header")
    require(struct.unpack_from("<III", geometry, 40) == (SLOT_SIZE, SLOTS, BLOCK), "LP geometry values")
    require(hashlib.sha256(geometry[:8] + bytes(32) + geometry[40:52]).digest() == geometry[8:40],
            "LP geometry checksum")
    magic, major, minor, header_size = struct.unpack_from("<IHHI", data)
    require(magic == 0x414C5030 and major == 10 and minor <= 2 and
            header_size == (256 if minor == 2 else 128), "LP header")
    if minor == 2:
        require(struct.unpack_from("<I", data, 128)[0] == 0, "unexpected LP header flags")
    tables_size = struct.unpack_from("<I", data, 44)[0]
    require(header_size + tables_size <= len(data) <= SLOT_SIZE, "LP metadata bounds")
    tables = data[header_size:header_size + tables_size]
    require(hashlib.sha256(data[:12] + bytes(32) + data[44:header_size]).digest() == data[12:44]
            and hashlib.sha256(tables).digest() == data[48:80], "LP checksum")

    boundaries = []

    def table(i, fmt):
        off, count, width = struct.unpack_from("<III", data, 80 + 12 * i)
        end = off + count * width
        require(width == struct.calcsize(fmt) and end <= len(tables), "LP table bounds")
        boundaries.append((off, end))
        return list(struct.iter_unpack(fmt, tables[off:end]))

    partitions = table(0, "<36s4I")
    extents = table(1, "<QIQI")
    groups = table(2, "<36sIQ")
    devices = table(3, "<QIIQ36sI")
    previous = 0
    for start, end in sorted(boundaries):
        require(start == previous, "LP table overlap or gap")
        previous = end
    require(previous == tables_size, "LP table trailing data")
    require(devices == [(ALIGN // SECTOR, ALIGN, 0, SUPER, b"super".ljust(36, b"\0"), 0)],
            "LP block device or alignment")
    limits = {"qti_dynamic_partitions_" + slot: GROUP for slot in "ab"}
    limits["default"] = 0
    labels = [name.rstrip(b"\0").decode("ascii") for name, _, _ in groups]
    require(len(groups) == 3 and {labels[i]: (attr, limit) for i, (_, attr, limit) in enumerate(groups)}
            == {name: (0, size) for name, size in limits.items()}, "LP groups")
    allocations = {}
    assigned = set()
    for raw, attr, first, count, group in partitions:
        name = raw.rstrip(b"\0").decode("ascii")
        require(name in required and name not in allocations and attr == 1, "LP partition or attributes")
        require(group < len(groups) and labels[group] == "qti_dynamic_partitions_" + name[-1],
                "LP partition in wrong group")
        require(first + count <= len(extents), "LP extent table bounds")
        allocations[name] = []
        for idx in range(first, first + count):
            sectors, kind, start, source = extents[idx]
            require(idx not in assigned and kind == source == 0, "LP shared or non-linear extent")
            assigned.add(idx)
            allocations[name].append((start * SECTOR, sectors * SECTOR))
    require(len(assigned) == len(extents), "unowned LP extent")
    check_allocations(allocations, required)
    return allocations


def check_allocations(allocations, required):
    expected = {name + "_" + slot for name in LOGICAL for slot in "ab"}
    require(set(allocations) == set(required) == expected, "LP partition set")
    physical = []
    for name, ranges in allocations.items():
        require(sum(length for _, length in ranges) == required[name], "LP logical size " + name)
        for start, length in ranges:
            require(start % ALIGN == 0 and length > 0 and length % BLOCK == 0, "LP extent alignment")
            physical.append((start, start + length))
    for suffix in ("_a", "_b"):
        require(sum(n for part, n in required.items() if part.endswith(suffix)) <= GROUP,
                "LP group overflow " + suffix)
    end = ALIGN
    for start, stop in sorted(physical):
        require(start >= end and stop <= SUPER, "LP overlap or out-of-bounds extent")
        end = stop


def check_lpdump(path):
    dump = subprocess.run(["lpdump", str(path)], check=True, capture_output=True, text=True)
    require("Metadata slot count: 3" in dump.stdout and "Partition table:" in dump.stdout,
            "lpdump rejected metadata")


def simulate_dual(sizes, output):
    # Challenge the allocator with both slots full, including AVB overhead.
    # Without --image, lpmake only writes a small metadata file.
    require(set(sizes) == set(LOGICAL), "logical partition set")
    require(all(0 < n and n % BLOCK == 0 for n in sizes.values()) and sum(sizes.values()) <= GROUP,
            "invalid logical image sizes")
    require(not output.exists() and not output.is_symlink(), "expected a fresh LP path")
    both = {name + "_" + slot: size for name, size in sizes.items() for slot in "ab"}
    command = ["lpmake", "--super-name", "super", "--metadata-size", str(SLOT_SIZE),
               "--metadata-slots", str(SLOTS), "--block-size", str(BLOCK),
               "--device", f"super:{SUPER}:{ALIGN}:0"]
    for slot in "ab":
        command.extend(["--group", f"qti_dynamic_partitions_{slot}:{GROUP}"])
    for name, size in both.items():
        command.extend(["--partition", f"{name}:readonly:{size}:qti_dynamic_partitions_{name[-1]}"])
    subprocess.run(command + ["--output", str(output)], check=True, capture_output=True)
    require(output.stat().st_size <= BLOCK + SLOT_SIZE, "expected compact lpmake result")
    result = lp_layout(output.read_bytes(), both)
    check_lpdump(output)
    return result


def check_lp(av, root, reports):
    super_path = image_path(root, "super")
    sizes = {name: reports[name]["expanded_bytes"] for name in LOGICAL}
    contents = {name + "_a": reports[name]["expanded_sha256"] for name in LOGICAL}
    populated = {name + "_a": size for name, size in sizes.items()}
    populated.update({name + "_b": 0 for name in LOGICAL})
    other = root / "system_other.img"
    if other.exists():
        with opened_image(av, image_path(root, "system_other")) as alternate:
            check_capacity("system", alternate.image_size)
            populated["system_b"] = alternate.image_size
            contents["system_b"] = ranges_digest(alternate, [(0, alternate.image_size)])
    with opened_image(av, super_path) as image:
        compact = take_metadata(image)
        actual = lp_layout(compact, populated)
        for name, expected in contents.items():
            require(ranges_digest(image, actual[name]) == expected, name + " differs from source image")

    with tempfile.TemporaryDirectory() as tmp:
        packed = Path(tmp) / "packed.lp"
        packed.write_bytes(compact)
        check_lpdump(packed)
        duplicate = simulate_dual(sizes, Path(tmp) / "both.lp")
    empty = root / "super_empty.img"
    if empty.exists():
        path = image_path(root, "super_empty")
        require(path.stat().st_size <= BLOCK + SLOT_SIZE, "oversize super_empty")
        lp_layout(path.read_bytes(), dict.fromkeys(populated, 0))
        check_lpdump(path)
    return {"super_sha256": file_digest(super_path), "expanded_bytes": SUPER,
            "super_empty_sha256": file_digest(empty) if empty.exists() else None,
            "metadata_sha256": sha(compact), "metadata_copies": SLOTS * 2,
            "group_budget_bytes": GROUP, "per_slot_image_bytes": sum(sizes.values()),
            "per_slot_remaining_bytes": GROUP - sum(sizes.values()), "packed_extents": actual,
            "simulated_two_slot_extents": duplicate}


def audit(args):
    av = load_avbtool(args.avbtool)
    trust = {}
    names = list(PHYSICAL)
    if args.boot_only:
        require(not any(x is not None for x in (args.root_key_sha256, args.system_key_sha256,
                                                args.system_rollback)), "chain inputs need full mode")
    else:
        require(all(re.fullmatch("[a-f0-9]{64}", x or "") for x in
                    [args.root_key_sha256, args.system_key_sha256]), "two trusted AVB key digests required")
        require(args.system_rollback == ROW_SYSTEM_INDEX,
                "expected the S630601 vbmeta_system rollback index")
        trust = {"vbmeta": (args.root_key_sha256, 0),
                 "vbmeta_system": (args.system_key_sha256, args.system_rollback)}
        names.extend([*LOGICAL, *META])
    reports = {}
    for name in names:
        path = image_path(args.images, name)
        with opened_image(av, path) as image:
            reports[name] = inspect_image(av, path, image, trust)
    if not args.boot_only:
        check_coverage(reports)
    for name in (PHYSICAL if args.boot_only else ["vbmeta"]):
        command = [sys.executable, "-IB", args.avbtool, "verify_image", "--image", image_path(args.images, name)]
        if not args.boot_only:
            command.append("--follow_chain_partitions")
        ret = subprocess.run(command, capture_output=True)
        require(ret.returncode == 0, name + " avbtool verify_image failed")
    return {"scope": "boot-footers-only" if args.boot_only else "avb-and-super",
            "verified_chain": not args.boot_only, "rollback_counters_on_device_checked": False,
            "avbtool_sha256": AVBTOOL_SHA256, "images": reports,
            "lp": None if args.boot_only else check_lp(av, args.images, reports)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--avbtool", type=Path, default=Path("external/avb/avbtool.py"))
    parser.add_argument("--boot-only", action="store_true")
    parser.add_argument("--root-key-sha256")
    parser.add_argument("--system-key-sha256")
    parser.add_argument("--system-rollback", type=int, help="S630601 vbmeta_system index (1691193600)")
    args = parser.parse_args()
    try:
        result = audit(args)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Invalid) else type(exc).__name__
        parser.exit(1, "J706F partition verification failed: " + reason + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
