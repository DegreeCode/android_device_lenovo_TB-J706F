#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check J706F AVB and physical LP allocations using local Android build outputs.

The default requires the complete candidate, a populated super.img and
independently pinned AVB public key digests. --boot-only checks just the three
physical hash footers. It never asserts trust in a chain that was not built.
"""

import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile


PHYSICAL = {"boot": 67108864, "recovery": 100663296, "dtbo": 25165824}
META = {"vbmeta": "SHA256_RSA4096", "vbmeta_system": "SHA256_RSA2048"}
LOGICAL = ("system", "system_ext", "product", "vendor")
MIN_FREE_INODES = {"product": 2048, "system_ext": 512, "system": 512}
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


# Public AVB key digests of the development pair. Never approve them for release.
DEVELOPMENT_KEYS = {
    "7728e30f50bfa5cea165f473175a08803f6a8346642b5aa10913e9d9e6defef6",
    "22de3994532196f61c039e90260d78a93a4c57362c7e789be928036e80b77c8c",
}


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
    # Use the matching trusted Android checkout, recording its digest for provenance.
    require(path.is_file(), "missing avbtool.py")
    spec = importlib.util.spec_from_file_location("j706f_avbtool", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    schema = ("AvbFooter", "AvbVBMetaHeader", "parse_descriptors",
              "lookup_algorithm_by_type", "verify_vbmeta_signature", "AvbHashDescriptor",
              "AvbHashtreeDescriptor", "AvbChainPartitionDescriptor", "AvbPropertyDescriptor",
              "AvbKernelCmdlineDescriptor")
    require(all(callable(getattr(mod, name, None)) for name in schema)
            and getattr(mod.AvbFooter, "MAGIC", None) == b"AVBf"
            and getattr(mod.AvbFooter, "SIZE", None) == 64
            and getattr(mod.AvbVBMetaHeader, "SIZE", None) == 256, "unsupported avbtool schema")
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


def check_ext4_inodes(name, image):
    """Check the primary superblock of an expanded ext4 image with add-on space."""
    superblock = read_at(image, 1024, 1024)
    magic, = struct.unpack_from("<H", superblock, 56)
    require(magic == 0xEF53, name + " invalid ext4 magic")
    total, = struct.unpack_from("<I", superblock, 0)
    free, = struct.unpack_from("<I", superblock, 16)
    require(free <= total, name + " invalid ext4 inode counts")
    minimum = MIN_FREE_INODES[name]
    require(free >= minimum, f"{name} has {free} free inodes, need at least {minimum}")
    return {"inodes_total": total, "inodes_free": free}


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
    require(header.signature_size > 0, name + " missing signature")


def expand_image(path, destination, limit, tool="simg2img"):
    """Return the original path for raw inputs or expand into fresh scratch space."""
    with path.open("rb") as source:
        header = source.read(28)
    if not header.startswith(b"\x3a\xff\x26\xed"):
        return path
    require(len(header) == 28, "truncated sparse header")
    block, count = struct.unpack_from("<II", header, 12)
    require(0 < block * count <= limit, "oversized sparse image")
    subprocess.run([tool, path, destination], check=True, capture_output=True)
    require(destination.stat().st_size == block * count, "wrong sparse expansion size")
    return destination


@contextlib.contextmanager
def opened_image(path):
    limit = SUPER if path.stem == "super" else PHYSICAL.get(path.stem, 65536 if path.stem in META else GROUP)
    with tempfile.TemporaryDirectory() as tmp:
        raw = expand_image(path, Path(tmp) / "raw.img", limit)
        with raw.open("rb") as source:
            source.image_size = raw.stat().st_size
            yield source


def metadata(av, path, image):
    """Use avbtool's CLI and descriptor schema for fields omitted by info_image."""
    size = image.image_size
    tail = read_at(image, size - av.AvbFooter.SIZE, av.AvbFooter.SIZE)
    if path.stem in META:
        require(not tail.startswith(av.AvbFooter.MAGIC), "unexpected vbmeta footer")
        footer = None
        blob = read_at(image, 0, size)
    else:
        footer = av.AvbFooter(tail)
        require(0 < footer.vbmeta_size <= 65536 and
                footer.vbmeta_offset + footer.vbmeta_size <= size - BLOCK, "invalid vbmeta extent")
        result = subprocess.run([sys.executable, "-IB", av.__file__, "extract_vbmeta_image",
                                 "--image", path, "--output", "-"], capture_output=True)
        blob = result.stdout
        require(result.returncode == 0 and len(blob) == footer.vbmeta_size, "vbmeta extraction failed")
    h = av.AvbVBMetaHeader(blob[:av.AvbVBMetaHeader.SIZE])
    aux = h.SIZE + h.authentication_data_block_size
    end = aux + h.auxiliary_data_block_size
    start = aux + h.descriptors_offset
    require(start + h.descriptors_size <= end <= len(blob) and not any(blob[end:]),
            "invalid vbmeta bounds or padding")
    descriptors = av.parse_descriptors(blob[start:start + h.descriptors_size])
    return footer, h, descriptors, blob[:end]


def header_flags(name):
    # HASHTREE_DISABLED applies to the entire chain only at its root.
    return 1 if name == "vbmeta" else 0


def inspect_image(av, path, image, trust, *, parsed=None):
    name = path.stem
    check_capacity(name, image.image_size)
    size = image.image_size
    footer, h, descriptors, raw = parsed or metadata(av, path, image)
    algorithm = av.lookup_algorithm_by_type(h.algorithm_type)[0]
    require(algorithm == META.get(name, "NONE") and h.flags == header_flags(name), name + " algorithm or flags")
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
            "expanded_bytes": size, "algorithm": algorithm, "flags": h.flags,
            "rollback_index": h.rollback_index,
            "descriptors": {n: sha(d.encode()) for n, d in rows.items()}}
    if name in META:
        require(footer is None, name + " unexpected footer")
        check_signature(av, name, h, raw, *trust[name])
        info.update(public_key_sha256=trust[name][0])
    else:
        require(h.public_key_size == h.rollback_index == h.rollback_index_location == 0,
                name + " unexpected leaf signing settings")
        check_footer(name, size, footer, len(raw), rows[name])
        info.update(original_bytes=footer.original_image_size, vbmeta_offset=footer.vbmeta_offset,
                    vbmeta_bytes=footer.vbmeta_size)
    if name in MIN_FREE_INODES:
        info.update(check_ext4_inodes(name, image))
    if name in LOGICAL or Path(image.name) != path:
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


def lp_layout(path, required):
    """liblp validates geometry, tables and checksums. JSON omits physical extents."""
    def dump(*args):
        return subprocess.run(["lpdump", *args, path], check=True, capture_output=True, text=True).stdout

    text = dump()
    layout = json.loads(dump("--json"))
    devices = layout.get("block_devices", [])
    require(len(devices) == 1 and devices[0]["name"] == "super", "expected one super device")
    device = devices[0]
    require(int(device["size"]) == SUPER and int(device["alignment"]) == ALIGN
            and int(device.get("alignment_offset", 0)) == 0 and int(device["block_size"]) == BLOCK,
            "LP block device or alignment")
    limits = {"default": 0, **{"qti_dynamic_partitions_" + slot: GROUP for slot in "ab"}}
    groups = layout["groups"]
    require(len(groups) == len(limits) and
            {g["name"]: int(g.get("maximum_size", 0)) for g in groups} == limits, "LP groups")
    header, sep, body = text.partition("Partition table:\n")
    require(sep and re.search(r"^Metadata version: 10\.[012]$", header, re.M) and
            {f"Metadata max size: {SLOT_SIZE} bytes", f"Metadata slot count: {SLOTS}",
             "Header flags: none"} <= set(header.splitlines()), "LP metadata or slot layout")
    table, sep, tail = body.partition("Super partition layout:\n")
    require(sep and f"  First sector: {ALIGN // SECTOR}" in tail.splitlines() and
            re.findall(r"^  Flags: (.*)$", tail, re.M) == ["none"] * (1 + len(groups)),
            "LP device or group flags")
    allocations = {}
    for row in re.split(r"(?m)^-+\n", table):
        if not row.strip():
            continue
        match = re.fullmatch(r"  Name: (\w+)\n  Group: (\w+)\n  Attributes: readonly\n  Extents:\n(.*)",
                             row, re.S)
        require(match, "LP partition or attributes")
        name, group, extents = match.groups()
        require(name in required and name not in allocations and group == "qti_dynamic_partitions_" + name[-1],
                "LP partition name or group")
        allocations[name] = []
        next_sector = 0
        for line in extents.splitlines():
            extent = re.fullmatch(r" +(\d+) \.\. (\d+) linear super (\d+)", line)
            require(extent, "LP non-linear or invalid extent")
            first, last, offset = map(int, extent.groups())
            require(first == next_sector and last >= first, "LP extent order")
            next_sector = last + 1
            allocations[name].append((offset * SECTOR, (next_sector - first) * SECTOR))
    # lpdump lists referenced extents only. The packed v10 table size must
    # account for every partition, extent, group and the single super device.
    header_size = 256 if "Metadata version: 10.2" in header.splitlines() else 128
    size = header_size + 52 * len(allocations) + 24 * sum(map(len, allocations.values())) + 48 * len(groups) + 64
    require(f"Metadata size: {size} bytes" in header.splitlines(), "LP unaccounted metadata")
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
    return lp_layout(output, both)


def check_lp(root, reports):
    super_path = image_path(root, "super")
    sizes = {name: reports[name]["expanded_bytes"] for name in LOGICAL}
    contents = {name + "_a": reports[name]["expanded_sha256"] for name in LOGICAL}
    populated = {name + "_a": size for name, size in sizes.items()}
    populated.update({name + "_b": 0 for name in LOGICAL})
    other = root / "system_other.img"
    if other.exists():
        with opened_image(image_path(root, "system_other")) as alternate:
            check_capacity("system", alternate.image_size)
            populated["system_b"] = alternate.image_size
            contents["system_b"] = ranges_digest(alternate, [(0, alternate.image_size)])
    with tempfile.TemporaryDirectory() as tmp, opened_image(super_path) as image:
        compact = take_metadata(image)
        packed = Path(tmp) / "packed.lp"
        packed.write_bytes(compact)
        actual = lp_layout(packed, populated)
        for name, expected in contents.items():
            require(ranges_digest(image, actual[name]) == expected, name + " differs from source image")
        duplicate = simulate_dual(sizes, Path(tmp) / "both.lp")
    empty = root / "super_empty.img"
    if empty.exists():
        path = image_path(root, "super_empty")
        require(path.stat().st_size <= BLOCK + SLOT_SIZE, "oversize super_empty")
        lp_layout(path, dict.fromkeys(populated, 0))
    return {"super_sha256": file_digest(super_path), "expanded_bytes": SUPER,
            "lpdump_sha256": file_digest(Path(shutil.which("lpdump"))),
            "super_empty_sha256": file_digest(empty) if empty.exists() else None,
            "metadata_sha256": sha(compact), "metadata_copies": SLOTS * 2,
            "group_budget_bytes": GROUP, "per_slot_image_bytes": sum(sizes.values()),
            "per_slot_remaining_bytes": GROUP - sum(sizes.values()), "packed_extents": actual,
            "simulated_two_slot_extents": duplicate}


def release_index(spl, root_key, system_key):
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", spl), "expected platform SPL as YYYY-MM-DD")
    index = int(datetime.strptime(spl, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    require(index > ROW_SYSTEM_INDEX, "release SPL must be newer than ROW")
    require(all(re.fullmatch("[a-f0-9]{64}", key or "") for key in (root_key, system_key)) and
            root_key != system_key and not DEVELOPMENT_KEYS.intersection({root_key, system_key}),
            "independent release AVB keys required")
    return index


def audit(args):
    trust = {}
    names = list(PHYSICAL)
    if args.boot_only:
        require(not any(x is not None for x in (args.root_key_sha256, args.system_key_sha256,
                                                args.system_rollback, args.release_spl)), "chain inputs need full mode")
    else:
        require(all(re.fullmatch("[a-f0-9]{64}", x or "") for x in
                    [args.root_key_sha256, args.system_key_sha256]), "two trusted AVB key digests required")
        index = args.system_rollback
        if args.release_spl:
            index = release_index(args.release_spl, args.root_key_sha256, args.system_key_sha256)
        else:
            require(index == ROW_SYSTEM_INDEX, "expected the S630601 vbmeta_system rollback index")
        trust = {"vbmeta": (args.root_key_sha256, 0),
                 "vbmeta_system": (args.system_key_sha256, index)}
        names.extend([*LOGICAL, *META])
    tool_digest = file_digest(args.avbtool)
    av = load_avbtool(args.avbtool)
    reports = {}
    for name in names:
        path = image_path(args.images, name)
        with opened_image(path) as image:
            reports[name] = inspect_image(av, path, image, trust)
    if not args.boot_only:
        check_coverage(reports)
    for name in (PHYSICAL if args.boot_only else ["vbmeta"]):
        command = [sys.executable, "-IB", args.avbtool, "verify_image", "--image", image_path(args.images, name)]
        if not args.boot_only:
            command.append("--follow_chain_partitions")
        ret = subprocess.run(command, capture_output=True)
        require(ret.returncode == 0, name + " avbtool verify_image failed")
    lp = None if args.boot_only else check_lp(args.images, reports)
    require(file_digest(args.avbtool) == tool_digest, "avbtool changed during verification")
    return {"scope": "boot-footers-only" if args.boot_only else "avb-and-super",
            "verified_chain": not args.boot_only, "rollback_counters_on_device_checked": False,
            "avbtool_sha256": tool_digest, "images": reports, "lp": lp,
            "simg2img_sha256": file_digest(Path(tool)) if (tool := shutil.which("simg2img")) else None}


def audit_target(args):
    """Build the LP container and audit the final images from one target-files ZIP."""
    path = args.target_files.resolve()
    digest = file_digest(path)
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as archive:
        root = Path(tmp)
        names = archive.namelist()
        require(len(names) == len(set(names)), "duplicate target-files entries")
        for name in (*PHYSICAL, *LOGICAL, *META, "system_other", "super_empty"):
            member = f"IMAGES/{name}.img"
            if member not in names and name in ("system_other", "super_empty"):
                continue
            require(member in names, "missing " + member)
            item = archive.getinfo(member)
            limit = PHYSICAL.get(name, GROUP if name in (*LOGICAL, "system_other") else BLOCK + SLOT_SIZE)
            require(0 < item.file_size <= limit + 64 * ALIGN and not stat.S_ISLNK(item.external_attr >> 16),
                    "invalid " + member)
            with archive.open(item) as source, (root / (name + ".img")).open("xb") as dest:
                shutil.copyfileobj(source, dest, ALIGN)
        subprocess.run(["build_super_image", path, root / "super.img"], check=True, capture_output=True)
        result = audit(argparse.Namespace(**{**vars(args), "images": root}))
        require(file_digest(path) == digest, "target-files changed during verification")
        return dict(result, target_files_sha256=digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--images", type=Path)
    source.add_argument("--target-files", type=Path, help="verify final IMAGES and rebuild super.img")
    parser.add_argument("--avbtool", type=Path, default=Path("external/avb/avbtool.py"))
    parser.add_argument("--boot-only", action="store_true")
    parser.add_argument("--root-key-sha256")
    parser.add_argument("--system-key-sha256")
    policy = parser.add_mutually_exclusive_group()
    policy.add_argument("--system-rollback", type=int, help="S630601 vbmeta_system index (1691193600)")
    policy.add_argument("--release-spl", help="user build platform security patch date (YYYY-MM-DD)")
    args = parser.parse_args()
    if args.target_files and args.boot_only:
        parser.error("--target-files requires full AVB verification")
    try:
        result = audit_target(args) if args.target_files else audit(args)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Invalid) else type(exc).__name__
        parser.exit(1, "J706F partition verification failed: " + reason + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
