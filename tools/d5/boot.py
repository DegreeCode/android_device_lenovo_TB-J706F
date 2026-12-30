#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check J706F v2 boot images in a LineageOS source tree, without a device.

The v2 and AVB parsers check layout. Verify the full AVB chain, kernel config
and the build-time DT order separately. Output never includes property values,
raw command lines or paths from the ramdisk.
"""

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib


DEVICE = Path(__file__).resolve().parents[2]
# Both slots in the S630601 Wi-Fi GPT. The stock dtbo file uses only 8 MiB.
LIMIT = {"boot": 64 << 20, "recovery": 96 << 20, "dtbo": 24 << 20}
PAGE = 4096
HEADER = 1660
ADDRESSES = (0x8000, 0x1000000, 0, 0x100, 0x1F00000)
RELEASE = "4.14.357-revanta.2026.12.29"
# The ROW user build's buildvariant suffix is not part of this set.
ROW_ARGS = (
    "console=ttyMSM0,115200n8 androidboot.hardware=qcom androidboot.console=ttyMSM0 "
    "androidboot.memcg=1 lpm_levels.sleep_disabled=1 video=vfb:640x400,bpp=32,memsize=3072000 "
    "msm_rtb.filter=0x237 service_locator.enable=1 swiotlb=1 androidboot.usbcontroller=a600000.dwc3 "
    "earlycon=msm_geni_serial,0x880000 loop.max_part=7"
)
UFS_ARG = "androidboot.boot_devices=soc/1d84000.ufshc"
MAX_UNPACKED = 512 << 20


class Invalid(ValueError):
    """A diagnostic that contains no private input values."""


def require(valid, reason):
    if not valid:
        raise Invalid(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def align(n, unit=PAGE):
    return ((n + unit - 1) // unit) * unit


def read_image(path, limit):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
            "missing, linked or oversized image")
    return path.read_bytes()


def avb_payload(image, partition):
    """Get the raw section before the padding and standard AVB hash footer."""
    size = len(image)
    require(2 * PAGE <= size <= LIMIT[partition] and size % PAGE == 0, "partition capacity")
    magic, major, minor, end, off, n = struct.unpack_from(">4sIIQQQ", image, size - 64)
    require((magic, major, minor) == (b"AVBf", 1, 0), "missing AVB hash footer")
    require(0 < end <= off == align(end) and n >= 256 and off + n <= size - PAGE,
            "AVB footer range")
    require(image[off:off + 4] == b"AVB0", "missing vbmeta block")
    require(not any(image[end:off]) and not any(memoryview(image)[off + n:-64])
            and not any(image[-28:]), "nonzero AVB padding")
    return image[:end], {"bytes": size, "sha256": digest(image), "capacity": LIMIT[partition],
                         "payload_bytes": end, "vbmeta_offset": off, "vbmeta_bytes": n}


def sibling(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_dt(dtb, table):
    dt = sibling("dt")
    try:
        dt.bases(dtb)
        dt.entries(table)
    except ValueError as error:
        raise Invalid(str(error)) from error


def check_payload_privacy(data):
    # Binary payloads can legitimately contain contact addresses and IP constants.
    # Scan them for build paths, calibration names and PEM private key headers.
    require(not any(marker in data for marker in (b"/home/", b"/Users/", b"j706f-rtc", b"j706f_rtc"))
            and not re.search(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", data),
            "unexpected private data in boot payload")


def reject_private(data):
    require(not re.search(rb"(?:^|/)(?:home|Users|content|root)/|j706f[-_]rtc|"
                          rb"-----BEGIN [A-Z ]*PRIVATE KEY|[\w.+-]+@(?!\d+\.\d+)[\w.-]+\.[A-Za-z]{2,}\b|"
                          rb"(?<![\d.])(?:10\.\d+|192\.168|172\.(?:1[6-9]|2\d|3[01])|"
                          rb"100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))(?:\.\d+){2}\b",
                          data, re.M | re.I), "unexpected private metadata or calibration")


def parse_header(payload, recovery, variant="userdebug"):
    require(len(payload) >= PAGE and payload[:8] == b"ANDROID!", "boot magic")
    ks, ka, rs, ra, ss, sa, tags, page, ver, osv = struct.unpack_from("<10I", payload, 8)
    osz, oo, hs, ds, da = struct.unpack_from("<IQIIQ", payload, 1632)
    require((page, ver, hs) == (PAGE, 2, HEADER) and (ka, ra, sa, tags, da) == ADDRESSES,
            "unexpected ROW header or load addresses")
    require(not any(payload[48:64]) and not any(payload[HEADER:PAGE]), "board or header padding")
    require(ks and rs and ds and not ss, "invalid v2 sections")
    require((osz > 0 and oo == PAGE + align(ks) + align(rs)) if recovery
            else (osz == oo == 0), "recovery DTBO offset or size")
    layout = {}
    position = PAGE
    for label, size in (("kernel", ks), ("ramdisk", rs), ("recovery_dtbo", osz), ("dtb", ds)):
        if size:
            end = position + size
            require(align(end) <= len(payload) and not any(memoryview(payload)[end:align(end)]),
                    "v2 section bounds or padding")
            layout[label] = (position, size)
            position = align(end)
    require(position == len(payload), "v2 payload length")
    cmd = b"".join(field.rstrip(b"\0") for field in (payload[64:576], payload[608:1632]))
    require(b"\0" not in cmd and cmd.isascii(), "cmdline encoding")
    tokens = cmd.decode().split()
    required = set(ROW_ARGS.split()) | {UFS_ARG}
    require(required <= set(tokens) <= required | {"buildvariant=" + variant}
            and len(tokens) == len(set(tokens)), "unexpected J706F command line")
    require(osv >> 25 == 17 and 1 <= osv & 15 <= 12, "Android version or patch month")
    info = {"header_version": ver, "page": page, "header_bytes": hs, "load_addresses": ADDRESSES,
            "os_version": [osv >> shift & 127 for shift in (25, 18, 11)],
            "patch_month": f"{2000 + (osv >> 4 & 127):04}-{osv & 15:02}",
            "cmdline_sha256": digest(cmd), "recovery_dtbo_offset": oo,
            "sections": {k: {"offset": off, "bytes": size}
                         for k, (off, size) in layout.items()}}
    # This is the gap implied by header addresses before any bootloader relocation.
    info["compressed_load_gaps"] = {"kernel_to_ramdisk": ra - ka - ks, "ramdisk_to_dtb": da - ra - rs}
    require(all(gap >= 0 for gap in info["compressed_load_gaps"].values()), "compressed load address overlap")
    return info, layout


def decompress(data, lz4):
    if data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
            raw = gz.read(MAX_UNPACKED + 1)
        codec = "gzip"
    elif data.startswith(b"\xfd7zXZ\0"):
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 << 20)
        raw = decoder.decompress(data, max_length=MAX_UNPACKED + 1)
        require(decoder.eof and not decoder.unused_data and decoder.check == lzma.CHECK_CRC32,
                "expected one XZ stream with CRC32")
        codec = "xz-crc32"
    else:
        require(data.startswith(b"\x02\x21\x4c\x18") and lz4, "unexpected compression")
        with tempfile.TemporaryFile() as compressed:
            compressed.write(data)
            compressed.seek(0)
            with subprocess.Popen([lz4, "-dc"], stdin=compressed, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as proc:
                raw = proc.stdout.read(MAX_UNPACKED + 1)
                if len(raw) > MAX_UNPACKED:
                    proc.kill()
                require(proc.wait() == 0, "ramdisk decompression")
        codec = "lz4-legacy"
    require(len(raw) <= MAX_UNPACKED, "unpacked size")
    return codec, raw


def cpio(raw):
    """Parse mkbootfs newc records in memory and never follow archive links."""
    pos = 0
    entries = {}
    while True:
        hdr = raw[pos:pos + 110]
        require(re.fullmatch(rb"070701[0-9a-fA-F]{104}", hdr), "invalid newc header")
        mode, size, nlen = (int(hdr[i:i + 8], 16) for i in (14, 54, 94))
        start = pos + 110
        end = start + nlen
        pos = align(end, 4)
        require(1 < nlen <= 4096 and align(pos + size, 4) <= len(raw)
                and raw[end - 1] == 0, "newc bounds")
        name = raw[start:end - 1]
        value = raw[pos:pos + size]
        pos = align(pos + size, 4)
        if name == b"TRAILER!!!":
            require(size == 0 and not any(raw[pos:]), "unexpected ramdisk tail")
            return entries
        require(b"\0" not in name and not set(name.split(b"/")) & {b"", b".", b".."},
                "invalid newc entry")
        # mkbootfs -n creates dev before archiving the staged dev directory.
        if name in entries:
            require(name == b"dev" and stat.S_ISDIR(mode) and not value
                    and entries[name] == (mode, value), "duplicate newc entry")
        reject_private(name)
        if stat.S_ISLNK(mode):
            reject_private(value)
        entries[name] = mode, value


def check_props(data, recovery, variant="userdebug"):
    reject_private(data)
    props = {}
    for line in data.splitlines():
        key, sep, value = line.partition(b"=")
        if not sep or key.lstrip().startswith(b"#"):
            continue
        key, value = key.strip(), value.strip()
        if key.endswith(b".build.user"):
            require(value == b"builder", "unexpected build identity")
        if key.endswith(b".build.host"):
            # Earlier development builds used the generic host "builder".
            require(value in (b"builder", b"j706f.local"), "unexpected build identity")
        require(not re.search(rb"(?:serialno|serialnumber|password|api_key|private_key)$", key, re.I)
                or not value, "private build property")
        props.setdefault(key, set()).add(value)
    if recovery:
        require(len(props.get(b"ro.build.host", ())) == 1, "missing or inconsistent build host")
        for key, want in ((b"ro.product.vendor.device", b"J706F"),
                          (b"ro.product.vendor.model", b"Lenovo TB-J706F"),
                          (b"ro.build.version.sdk", b"37"),
                          (b"ro.build.user", b"builder"),
                          (b"ro.build.type", variant.encode()), (b"ro.build.ab_update", b"true")):
            require(props.get(key) == {want}, "unexpected product or variant")


def check_boot_control(data):
    # The pinned CAF implementation has separate BSG, SG and no-op builds.
    # Require the diagnostic from the actual SG ioctl branch in both HALs.
    require(data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\xb7\0"
            and b"UFS query ioctl failed" in data
            and b"could not find the ufs-bsg dev" not in data,
            "expected the ARM64 CAF SG boot control implementation")


def check_boot_service(rc, recovery):
    binary = ("/system/bin/hw/android.hardware.boot-service.qti.recovery" if recovery else
              "/vendor/bin/hw/android.hardware.boot-service.qti")
    lines = [line.split() for line in rc.decode().splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    expected = [["service", "vendor.boot-qti", binary], ["class", "early_hal"],
                ["user", "root"], ["group", "root"]]
    if recovery:
        expected.append(["seclabel", "u:r:hal_bootctl_default:s0"])
    expected.append(["interface", "aidl", "android.hardware.boot.IBootControl/default"])
    require(lines == expected, "unexpected Boot Control init service or AIDL interface")


def check_vendor_init(read):
    check_boot_service(read("etc/init/android.hardware.boot-service.qti.rc"), False)
    require(read("etc/init/hw/init.qcom.rc") ==
            (DEVICE / "rootdir/etc/init.qcom.rc").read_bytes(), "unexpected vendor boot sequence")


def check_ramdisk(data, recovery, lz4, variant="userdebug"):
    codec, raw = decompress(data, lz4)
    check_payload_privacy(raw)
    entries = cpio(raw)

    def regular(name):
        mode, content = entries.get(name, (0, b""))
        require(stat.S_ISREG(mode) and content, "missing regular ramdisk input")
        return content

    def executable(name):
        elf = regular(name)
        require(entries[name][0] & 0o111 and elf[:6] == b"\x7fELF\x02\x01"
                and elf[18:20] == b"\xb7\0", "expected an arm64 executable")

    props = {}
    for name, (mode, value) in entries.items():
        if stat.S_ISREG(mode) and name.split(b"/")[-1] in (b"prop.default", b"default.prop", b"build.prop"):
            check_props(value, recovery and name == b"prop.default", variant)
            props[name] = digest(value)
    if recovery:
        regular(b"prop.default")
        require(stat.S_ISLNK(entries.get(b"init", (0,))[0]) and entries[b"init"][1] == b"/system/bin/init",
                "recovery init symlink")
        executable(b"system/bin/init")
        executable(b"system/bin/recovery")
        require(regular(b"init.recovery.qcom.rc") ==
                (DEVICE / "rootdir/etc/init.recovery.qcom.rc").read_bytes(),
                "recovery bootdevice setup differs from product")
        require(b"import /init.recovery.${ro.hardware}.rc" in
                regular(b"system/etc/init/hw/init.rc").splitlines(),
                "missing device recovery init import")
        service = b"system/bin/hw/android.hardware.boot-service.qti.recovery"
        executable(service)
        check_boot_control(regular(service))
        check_boot_service(regular(b"system/etc/init/android.hardware.boot-service.qti.recovery.rc"), True)
        names, expected = (b"system/etc/recovery.fstab",), "recovery.fstab"
    else:
        executable(b"init")
        names, expected = (b"fstab.default", b"fstab.qcom"), "fstab.qcom"
    source = (DEVICE / "rootdir/etc" / expected).read_bytes()
    require(all(regular(n) == source for n in names), "ramdisk fstab differs from product")
    return {"compression": codec, "entries": len(entries), "raw_bytes": len(raw),
            "file_list_sha256": digest(b"\0".join(sorted(entries))), "fstab_sha256": digest(source),
            "prop_default_sha256": props.get(b"prop.default"), "property_files": len(props)}


def inspect(product, kernel, dtb, unpack, lz4, variant="userdebug"):
    kernel = read_image(kernel, LIMIT["boot"])
    dtb = read_image(dtb, LIMIT["boot"])
    codec, arm = decompress(kernel, None)
    require(codec == "gzip" and arm[56:60] == b"ARM\x64", "expected arm64 Image.gz")
    check_payload_privacy(arm)
    release = re.search(rb"Linux version (" + re.escape(RELEASE).encode() +
                        rb") \(builder@j706f\.local\)", arm)
    require(release, "expected Revanta release and generic Kbuild identity")
    banner = arm[release.start():release.start() + 1024].split(b"\n", 1)[0]
    require(b"r416183b" in banner and b"clang version 12.0.5" in banner and
            b"LLD 12.0.5" in banner, "expected AOSP Clang 12 compiler identity")
    overlay, dtbo = avb_payload(read_image(product / "dtbo.img", LIMIT["dtbo"]), "dtbo")
    check_payload_privacy(dtb)
    check_payload_privacy(overlay)
    check_dt(dtb, overlay)
    dtbo.update(table_sha256=digest(overlay), overlays=32)
    report = {"dtbo": dtbo, "base_trees": 15, "kernel_sha256": digest(kernel),
              "kernel_release": release[1].decode("ascii"),
              "avb_chain_verified": False, "runtime_verified": False}
    for partition in ("boot", "recovery"):
        path = product / (partition + ".img")
        payload, image = avb_payload(read_image(path, LIMIT[partition]), partition)
        info, layout = parse_header(payload, partition == "recovery", variant)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-IB", unpack, "--boot_img", path, "--out", tmp],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            parts = {}
            for label, (off, size) in layout.items():
                extracted = Path(tmp) / label
                require(extracted.is_file() and not extracted.is_symlink()
                        and extracted.stat().st_size == size, "unpack_bootimg output")
                data = extracted.read_bytes()
                require(data == memoryview(payload)[off:off + size], "unpack_bootimg mismatch")
                info["sections"][label]["sha256"] = digest(data)
                parts[label] = data
        # Recompression happens before the shared product kernel is copied.
        require(parts["kernel"] == kernel and parts["dtb"] == dtb, "kernel or DTB mismatch")
        if partition == "recovery":
            require(parts["recovery_dtbo"] == overlay, "embedded DTBO differs from raw table")
        image.update(info)
        image["ramdisk"] = check_ramdisk(parts["ramdisk"], partition == "recovery", lz4, variant)
        require(image["ramdisk"]["compression"] == "xz-crc32", "unexpected ramdisk format")
        report[partition] = image
    for field in ("cmdline_sha256", "os_version", "patch_month"):
        require(report["boot"][field] == report["recovery"][field], "boot/recovery metadata differ")
    return report


def unpack_target(archive, directory):
    """Read named members only. Never extract paths supplied by the ZIP."""
    partitions = sibling("partitions")
    for part, capacity in LIMIT.items():
        member = "IMAGES/" + part + ".img"
        require(archive.namelist().count(member) == 1, "missing or duplicate target-files image")
        record = archive.getinfo(member)
        require(0 < record.file_size <= capacity + (1 << 20) and not stat.S_ISLNK(record.external_attr >> 16),
                "oversized or linked target-files image")
        target = directory / (part + ".img")
        with archive.open(record) as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        raw = partitions.expand_image(target, directory / "raw.img", capacity)
        if raw != target:
            raw.replace(target)
        require(target.stat().st_size <= capacity, "oversized target-files image")


def check_target_vendor(archive):
    checked = {}

    def read(name):
        require(archive.namelist().count(name) == 1, "missing or duplicate target-files vendor file")
        entry = archive.getinfo(name)
        require(0 < entry.file_size <= 16 << 20 and not stat.S_ISLNK(entry.external_attr >> 16),
                "invalid target-files vendor file")
        data = archive.read(entry)
        checked[name] = digest(data)
        return data

    check_boot_control(read("VENDOR/bin/hw/android.hardware.boot-service.qti"))
    check_vendor_init(lambda name: read("VENDOR/" + name))
    return checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", required=True, type=Path)
    parser.add_argument("--variant", choices=("userdebug", "user"), default="userdebug")
    parser.add_argument("--kernel", type=Path)
    parser.add_argument("--dtb", type=Path)
    parser.add_argument("--target-files", type=Path, help="check ZIP images against built kernel and DTB")
    parser.add_argument("--json", type=Path, help="new report file, defaults to stdout")
    parser.add_argument("--unpack", type=Path, default=Path("system/tools/mkbootimg/unpack_bootimg.py"))
    parser.add_argument("--lz4", type=Path)
    args = parser.parse_args()
    kernel = args.kernel or args.product / "kernel"
    dtb = args.dtb or args.product / "dtb.img"
    lz4 = Path("out/host/linux-x86/bin/lz4")
    lz4 = args.lz4 or (lz4 if lz4.is_file() else shutil.which("lz4"))
    try:
        if args.target_files:
            with args.target_files.open("rb") as stream, tempfile.TemporaryDirectory() as tmp:
                before = os.fstat(stream.fileno())
                with zipfile.ZipFile(stream) as archive:
                    check_target_vendor(archive)
                    unpack_target(archive, Path(tmp))
                stream.seek(0)
                target_hash = hashlib.file_digest(stream, "sha256").hexdigest()
                after = os.fstat(stream.fileno())
                require((before.st_size, before.st_ctime_ns) == (after.st_size, after.st_ctime_ns),
                        "target-files changed during verification")
                report = inspect(Path(tmp), kernel, dtb, args.unpack, lz4, args.variant)
                report["target_files_sha256"] = target_hash
            report["scope"] = "target-files"
        else:
            vendor_hal = args.product / "vendor/bin/hw/android.hardware.boot-service.qti"
            check_boot_control(vendor_hal.read_bytes())
            check_vendor_init(lambda name: (args.product / "vendor" / name).read_bytes())
            report = inspect(args.product, kernel, dtb, args.unpack, lz4, args.variant)
            report["scope"] = "product"
        report["variant"] = args.variant
        report["boot_control"] = {"sg_markers_verified": True, "init_services_verified": True,
                                  "live_switch_verified": False}
        text = json.dumps(report, indent=2, sort_keys=True)
        if args.json:
            with args.json.open("x", encoding="utf-8") as f:
                print(text, file=f)
        else:
            print(text)
    except Invalid as exc:
        parser.exit(1, f"J706F boot check failed ({exc})\n")
    except (OSError, ValueError, KeyError, EOFError, subprocess.SubprocessError, zlib.error, lzma.LZMAError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"J706F boot input or tool failure ({type(exc).__name__})\n")


if __name__ == "__main__":
    os.umask(0o077)
    main()
