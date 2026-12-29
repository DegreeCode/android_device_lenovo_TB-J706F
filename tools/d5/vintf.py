#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the J706F kernel with the T 4.14 FCM and run Android's VINTF checks.

Run from the pinned Android source root. The kernel-only result does not certify
a product. The complete check also needs the real target-files ZIP.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

BASE_VERSION = "4.14.357"
SHIPPING_API = "29"
FCM_DIR = Path("kernel/configs/t/android-4.14")
HOST_BIN = Path("out/host/linux-x86/bin")
# T 4.14 FCM 7 cannot be satisfied below this reviewed LTS floor.
FCM_MINIMUM_LTS = (4, 14, 336)
MAX_INPUT = 4 * 1024 * 1024


class InputError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise InputError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode_text(data, label):
    require(0 < len(data) <= MAX_INPUT, f"empty or oversized {label}")
    try:
        text = data.decode()
    except UnicodeDecodeError as exc:
        raise InputError(f"malformed {label}") from exc
    require(not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text), f"malformed {label}")
    return text


def settings(text):
    actual = {}
    for line in text.splitlines():
        match = re.fullmatch(r"(CONFIG_\w+)=(.+)|# (CONFIG_\w+) is not set", line, re.ASCII)
        if not match:
            require(not line.strip() or (line.startswith("#") and not re.match(r"#\s*CONFIG_", line)),
                    "malformed kernel configuration")
            continue
        name, value = match[1] or match[3], match[2] or "n"
        require(re.fullmatch(r'[ymn]|-?(?:0[xX][0-9a-fA-F]+|[0-9]+)|"(?:[^"\\]|\\.)*"', value),
                "malformed kernel configuration")
        require(name not in actual, "duplicate kernel setting")
        actual[name] = value
    return actual


def validate_base_config(data):
    values = settings(decode_text(data, "kernel base configuration"))
    require(any(v != "n" for v in values.values()), "empty or disabled kernel base configuration")
    return values


def validate_conditional(data):
    """Android ships an XML fragment with a minimum LTS and conditional groups."""
    text = decode_text(data, "kernel conditional requirements")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
    try:
        root = ET.fromstring("<base>" + text + "</base>")
    except ET.ParseError as exc:
        raise InputError("malformed kernel conditional requirements") from exc
    if len(root) == 1 and root[0].tag == "conditional":
        root = root[0]
    require(len(root) >= 2 and root[0].tag == "kernel" and set(root[0].attrib) == {"minlts"}
            and not len(root[0]), "missing kernel minimum LTS or groups")
    minimum = root[0].get("minlts")
    require(re.fullmatch(r"4\.14\.[0-9]+", minimum) and
            tuple(map(int, minimum.split("."))) >= FCM_MINIMUM_LTS, "unexpected kernel minimum LTS")
    for node in root.iter():
        require(not (node.tail or "").strip() and
                (node.tag in ("key", "value") or not (node.text or "").strip()) and
                (node.tag in ("kernel", "value") or not node.attrib), "malformed kernel requirement")

    def fields(items):
        result = {}
        for item in items:
            require(item.tag == "config" and [e.tag for e in item] == ["key", "value"]
                    and all(not len(e) for e in item), "malformed conditional config")
            key, value = item[0].text, item[1].text
            require(re.fullmatch(r"CONFIG_[A-Za-z0-9_]+", key or "") and key not in result,
                    "invalid or duplicate conditional key")
            allowed = {"bool": ("y", "n"), "tristate": ("y", "m", "n")}
            require(set(item[1].attrib) == {"type"} and value in allowed.get(item[1].get("type"), ()),
                    "unexpected conditional requirement")
            result[key] = value
        return result.items()

    groups = []
    for group in root[1:]:
        require(group.tag == "group" and len(group) >= 2 and group[0].tag == "conditions"
                and len(group[0]), "malformed kernel requirement group")
        groups.append((fields(group[0]), fields(group[1:])))
    return minimum, groups


def requirements(actual, common, conditional):
    """Handle the bool/tristate requirements in kernel_config_t_4.14."""
    required = validate_base_config(common)
    minimum, groups = validate_conditional(conditional)
    base_count = len(required)
    for conditions, items in groups:
        if all(actual.get(name, "n") == value for name, value in conditions):
            for name, value in items:
                require(name not in required, "ambiguous conditional requirement")
                required[name] = value
    differences = {}
    for name, expected in sorted(required.items()):
        if actual.get(name, "n") != expected:
            value = actual.get(name, "absent")
            differences[name] = {"expected": expected, "actual": value if value in
                                 ("y", "n", "m", "absent") else "other"}
    return dict(minimum=minimum, common=base_count, conditional=len(required) - base_count,
                mismatches=differences)


def kernel_settings(raw, require_version=True):
    text = decode_text(raw, "kernel configuration")
    if require_version:
        require(f"# Linux/arm64 {BASE_VERSION} Kernel Configuration" in text.splitlines(),
                "wrong kernel version or architecture")
    actual = settings(text)
    require(actual.get("CONFIG_ARM64") == "y", "ARM64 kernel configuration required")
    return actual


def compare_config(raw, fcm_dir):
    actual = kernel_settings(raw)
    fcm_dir = Path(fcm_dir)
    common = (fcm_dir / "android-base.config").read_bytes()
    conditional = (fcm_dir / "android-base-conditional.xml").read_bytes()
    result = requirements(actual, common, conditional)
    require(result["conditional"] > 0, "no conditional kernel requirements applied")
    current = tuple(map(int, BASE_VERSION.split(".")))
    minimum = tuple(map(int, result["minimum"].split(".")))
    result.update(config_sha256=digest(raw), common_sha256=digest(common),
                  conditional_sha256=digest(conditional), version=BASE_VERSION,
                  fcm=7, minimum_satisfied=current[:2] == minimum[:2] and current >= minimum)
    return result


def release_text(raw):
    value = decode_text(raw, "kernel release").rstrip("\n")
    require(re.fullmatch(r"4\.14\.357[.-]revanta\.\d{4}\.\d{1,2}\.\d+", value),
            "missing or unexpected Revanta release")
    return value


def run(host, binary, args):
    cmd = (host / binary).resolve(strict=True)
    env = dict(os.environ, PATH=str(host.resolve()) + os.pathsep + os.environ["PATH"])
    proc = subprocess.run([cmd, *args], capture_output=True, text=True, errors="replace", env=env)
    return proc.returncode, proc.stdout, proc.stderr


def parser_probe(host, config, release):
    # check_vintf.cpp parses --kernel before it checks for a missing dirmap.
    # Both inputs intentionally stop before any filesystem compatibility check.
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        version = Path(tmp) / "kernel_version.txt"
        version.write_text(release)
        for label, value in (("numeric", BASE_VERSION), ("actual", version)):
            rc, _, err = run(host, "checkvintf", ["--check-compat", "--kernel", f"{value}:{config}"])
            parsed = "Missing --rootdir or --dirmap option" in err
            rejected = "Cannot parse content of" in err
            require(rc == 64 and parsed != rejected, "inconclusive kernel argument probe")
            results[label] = {"exit": rc, "parsed": parsed}
    require(results["numeric"]["parsed"], "numeric probe failed")
    return results


def property_values(text, key):
    return [s.partition("=")[2] for line in text.splitlines()
            if (s := line.strip()).startswith(key + "=")]


def property_is(text, key, expected):
    values = property_values(text, key)
    require(values == [expected], f"missing, repeated or unexpected {key}")


def vendor_properties(text):
    property_is(text, "ro.product.first_api_level", SHIPPING_API)
    property_is(text, "ro.product.vendor.device", "J706F")


def xml_root(data, label):
    require(isinstance(data, (bytes, bytearray)) and len(data) <= MAX_INPUT and
            not re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", bytes(data), re.I),
            f"malformed {label}")
    try:
        return ET.fromstring(data)
    except ET.ParseError as error:
        raise InputError(f"malformed {label}") from error


def validate_vendor_manifest(root):
    require(root.tag == "manifest" and root.get("type") == "device" and
            root.get("target-level") == "7", "J706F vendor target level changed")
    # Level T and newer derive the kernel FCM level from target-level; libvintf
    # rejects an explicit kernel level in the device manifest (AssembleVintf.cpp).
    require(root.find("kernel[@target-level]") is None,
            "device manifest must not set an explicit kernel target-level")


def validate_vendor_matrix(root):
    require(root.tag == "compatibility-matrix" and root.get("type") in (None, "device"),
            "unexpected vendor compatibility matrix")


def validate_system_manifest(root):
    require(root.tag == "manifest" and root.get("type") in (None, "framework"),
            "unexpected framework manifest")


def validate_framework_matrix(root):
    require(root.tag == "compatibility-matrix" and root.get("type") in (None, "framework"),
            "unexpected framework compatibility matrix")
    versions = [tuple(map(int, version.split("."))) for node in root.findall("kernel")
                if re.fullmatch(r"4\.14\.[0-9]+", version := node.get("version", ""))]
    require(root.get("level") == "7" and versions and
            all(FCM_MINIMUM_LTS <= v <= tuple(map(int, BASE_VERSION.split("."))) for v in versions),
            "missing or incompatible 4.14 framework matrix requirements")


def kernel_inputs(version, config, release, raw):
    require(version == release.encode(), "packaged kernel release mismatch")
    require(config == raw, "packaged kernel configuration mismatch")


def product_inputs(product, release, raw):
    meta = product / "obj/PACKAGING/check_vintf_all_intermediates"
    kernel_inputs((meta / "kernel_version.txt").read_bytes(),
                  (meta / "kernel_configs.txt").read_bytes(), release, raw)
    maps = {name: product / name for name in ("system", "vendor", "product", "system_ext")}
    require(all(p.is_dir() and any(p.iterdir()) for p in maps.values()),
            "incomplete system, vendor, product or system_ext inputs")
    # The ROW product has no standalone ODM image.
    odm = product / "odm"
    maps["odm"] = odm if odm.is_dir() else maps["vendor"] / "odm"
    maps["apex"] = meta / "apex"
    apex = xml_root((maps["apex"] / "apex-info-list.xml").read_bytes(), "apex metadata")
    require(apex.find("apex-info[@isActive='true']") is not None, "no active APEX metadata")
    props = maps["vendor"] / "etc/build.prop"
    props = props if props.is_file() else maps["vendor"] / "build.prop"
    vendor_properties(decode_text(props.read_bytes(), "vendor properties"))
    vendor = maps["vendor"] / "etc/vintf"
    validate_vendor_manifest(xml_root((vendor / "manifest.xml").read_bytes(), "vendor manifest"))
    matrix = vendor / "compatibility_matrix.xml"
    require(matrix.is_file(), "missing vendor matrix")
    validate_vendor_matrix(xml_root(matrix.read_bytes(), "vendor matrix"))
    system = maps["system"] / "etc/vintf"
    manifest = system / "manifest.xml"
    require(manifest.is_file(), "missing framework manifest")
    validate_system_manifest(xml_root(manifest.read_bytes(), "framework manifest"))
    matrix = system / "compatibility_matrix.7.xml"
    require(matrix.is_file(), "missing framework matrix")
    validate_framework_matrix(xml_root(matrix.read_bytes(), "framework matrix"))
    for part in ("vendor", "odm"):
        require(not any((maps[part] / "etc/vintf").glob("manifest_*.xml")),
                "new SKU requires an explicit check matrix")
    return meta, maps


def terminal_marker(output, marker):
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    verdicts = [line for line in lines if line in ("COMPATIBLE", "INCOMPATIBLE")]
    return verdicts == [marker] and lines[-1] == marker


def check_product(host, product, release, raw):
    meta, maps = product_inputs(product, release, raw)
    args = ["--check-compat"]
    for part, path in maps.items():
        args.extend(["--dirmap", f"/{part}:{path}"])
    for prop in ("ro.product.first_api_level=" + SHIPPING_API, "ro.boot.product.hardware.sku=",
                 "ro.boot.product.vendor.sku="):
        args.extend(["--property", prop])
    results = {"shipping_api": SHIPPING_API, "partitions": list(maps),
               "odm_present": maps["odm"].is_dir()}
    for label, version in (("numeric", BASE_VERSION), ("actual", meta / "kernel_version.txt")):
        kernel = f"{version}:{meta / 'kernel_configs.txt'}"
        rc, out, err = run(host, "checkvintf", [*args, "--kernel", kernel])
        results[label] = {
            "exit": rc,
            "compatible": rc == 0 and terminal_marker(out, "COMPATIBLE"),
            "release_rejected": "Cannot parse content of" in err,
            "kernel_config_error": "Kernel config errors:" in err,
            "incompatible": terminal_marker(out, "INCOMPATIBLE"),
        }
    return results


def check_target(host, path, release=None, raw=None, fcm_root=None):
    # The standard wrapper can return success without checking VINTF or the
    # kernel. Check its inputs before invoking it and verify its command log.
    require((release is None) == (raw is None),
            "supply both kernel release and configuration")
    with zipfile.ZipFile(path) as package:
        names = package.namelist()
        require(len(names) == len(set(names)), "duplicate target-files entries")

        def read(name):
            require(name in names and 0 < package.getinfo(name).file_size <= MAX_INPUT and
                    not stat.S_ISLNK(package.getinfo(name).external_attr >> 16),
                    f"missing or oversized {name}")
            return package.read(name)

        version = read("META/kernel_version.txt")
        config = read("META/kernel_configs.txt")
        if release is None:
            release = release_text(version)
            raw = config
        if fcm_root is None:
            kernel_settings(raw, require_version=False)
        else:
            fcm = compare_config(raw, fcm_root)
            require(fcm["minimum_satisfied"] and not fcm["mismatches"],
                    "packaged kernel configuration does not satisfy FCM")
        misc = decode_text(read("META/misc_info.txt"), "misc info")
        property_is(misc, "vintf_enforce", "true")
        for key in ("vintf_vendor_manifest_skus", "vintf_odm_manifest_skus"):
            require(not any(value.strip() for value in property_values(misc, key)),
                    "new SKU requires an explicit check matrix")
        kernel_inputs(version, config, release, raw)
        props = "VENDOR/etc/build.prop" if "VENDOR/etc/build.prop" in names else "VENDOR/build.prop"
        vendor_properties(decode_text(read(props), "vendor properties"))
        require(not any(name.startswith(("VENDOR/etc/vintf/manifest_",
                                         "VENDOR/odm/etc/vintf/manifest_",
                                         "ODM/etc/vintf/manifest_")) for name in names),
                "new SKU requires an explicit check matrix")
        if "VENDOR/etc/vintf/manifest.xml" in names:
            validate_vendor_manifest(xml_root(read("VENDOR/etc/vintf/manifest.xml"),
                                              "vendor manifest"))
        if "VENDOR/etc/vintf/compatibility_matrix.xml" in names:
            validate_vendor_matrix(xml_root(read("VENDOR/etc/vintf/compatibility_matrix.xml"),
                                            "vendor matrix"))
    rc, out, err = run(host, "check_target_files_vintf", ["-v", "-p", host.resolve().parent, path])
    logs = out + "\n" + err
    # No SKU variants are allowed above, so expect one unambiguous verdict.
    verdicts = re.findall(r"Command `(checkvintf --check-compat [^`\n]+)` returns '(incompatible|compatible)'", logs)
    required = ["checkvintf --check-compat", "--kernel ", "/META/kernel_version.txt:",
                "/META/kernel_configs.txt", "--property ro.product.first_api_level=29"]
    required += ["--dirmap /" + part + ":" for part in ("vendor", "system", "system_ext",
                                                       "product", "odm", "apex")]
    confirmed = (len(verdicts) == 1 and verdicts[0][1] == "compatible" and
                 all(token in verdicts[0][0] for token in required) and
                 re.search(r"--property ro\.product\.first_api_level=29(?:\s|$)", verdicts[0][0]) is not None)
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"exit": rc, "compatible": rc == 0 and confirmed, "commands": len(verdicts),
            "kernel_release": release, "sha256": sha}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--kernel-only", action="store_true")
    mode.add_argument("--product", type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--release-file", type=Path)
    parser.add_argument("--fcm-root", type=Path, default=FCM_DIR)
    parser.add_argument("--host-bin", type=Path, default=HOST_BIN)
    parser.add_argument("--target-files", type=Path)
    parser.add_argument("--probe-parser", action="store_true")
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    if args.kernel_only and args.target_files:
        parser.error("--target-files requires --product")
    report = {"scope": "config" if args.kernel_only else "product", "product": None,
              "target_files": None, "runtime_verified": False}
    try:
        raw = args.config.read_bytes()
        fcm = report["kernel"] = compare_config(raw, args.fcm_root)
        good = fcm["minimum_satisfied"] and not fcm["mismatches"]
        if args.release_file or args.probe_parser or args.product:
            release_file = args.release_file or args.config.parent / "include/config/kernel.release"
            release = report["release"] = release_text(release_file.read_bytes())
            if args.probe_parser:
                probe = report["parser"] = parser_probe(args.host_bin, args.config, release)
                good &= probe["actual"]["parsed"]
            if args.product:
                data = report["product"] = check_product(args.host_bin, args.product, release, raw)
                good &= data["numeric"]["compatible"] and data["actual"]["compatible"]
                if args.target_files:
                    report["scope"] = "product-and-target-files"
                    ota = report["target_files"] = check_target(args.host_bin, args.target_files, release, raw)
                    good &= ota["compatible"]
        code = 0 if good else 1
    except (OSError, ValueError, KeyError, ET.ParseError, zipfile.BadZipFile) as error:
        report["error"] = str(error) if isinstance(error, InputError) else type(error).__name__
        code = 2
    report["exit"] = code
    args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
