#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check installed ROW Wi-Fi binaries and query Android's compiled policy."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import sys

DRIVER = "/vendor/lib/modules/wlan.ko"
MODULE_TYPE = "vendor_j706f_wlan_module"
DOMAIN = "hal_wifi_default"


def require(condition, error):
    if not condition:
        raise ValueError(error)


def soong(values):
    require(values["DeviceName"] == "J706F" and values["DeviceArch"] == "arm64",
            "Wrong Soong product")
    require(str(values["DeviceMaxPageSizeSupported"]) == "4096", "Unexpected page size")
    variables = values["VendorVars"]
    for name, value in (("driver_module_path", DRIVER), ("driver_module_name", "wlan"),
                        ("driver_state_ctrl_param", "/dev/wlan")):
        require(variables["wifi"].get(name) == f'"{value}"', f"Wrong wifi.{name}")
    require(variables.get("j706f", {}).get("bpf_backport") == "true" and
            values.get("VendorVarTypes", {}).get("j706f", {}).get("bpf_backport") == "bool",
            "J706F Connectivity objects disabled")


def regular(path):
    require(path.is_file() and not path.is_symlink(), f"Missing or linked {path.name}")
    return path.read_bytes()


def arm64(data, label):
    require(data[:6] == b"\x7fELF\x02\x01" and data[16:20] == b"\x03\x00\xb7\x00",
            f"Expected an ARM64 shared object or PIE for {label}")


def library(data):
    arm64(data, "libwifi-hal.so")
    for marker in (DRIVER.encode() + b"\0", b"/dev/wlan\0", b"/proc/modules\0",
                   b"finit_module return:"):
        require(marker in data, f"Missing modular HAL marker {marker!r}")


def policy_rules(text):
    # checkpolicy -b -F emits both direct grants and retained attributes.
    # Match the complete permission name, including high capability bits.
    groups = {}
    for subject, fields in re.findall(r"^typeattribute (\w+) ([^;]+);", text, re.M):
        groups.setdefault(subject, set()).update(re.findall(r"\w+", fields))
    sources = groups.get(DOMAIN, set()) | {DOMAIN}
    targets = {}
    for subject, target, kind, fields in re.findall(
            r"^allow (\w+) (\w+):(\w+) \{ ([^}]+) \};", text, re.M):
        if subject in sources:
            targets.setdefault((target, kind), set()).update(fields.split())

    def allows(target, kind, permission):
        labels = groups.get(target, set()) | {target}
        return any(permission in targets.get((label, kind), ()) for label in labels)

    require("vendor_file_type" in groups.get(MODULE_TYPE, ()), "Wrong WLAN file type")
    require(allows("self", "capability", "sys_module"), "Missing Wi-Fi HAL sys_module")
    for target, kind, perm in ((MODULE_TYPE, "system", "module_load"),
                               (MODULE_TYPE, "file", "open"),
                               (MODULE_TYPE, "file", "read"),
                               (MODULE_TYPE, "file", "getattr"),
                               ("proc_modules", "file", "read"),
                               ("proc_modules", "file", "open"),
                               ("vendor_wlan_device", "chr_file", "write"),
                               ("wifi_hal_prop", "property_service", "set")):
        require(allows(target, kind, perm), f"Missing {kind} {perm} on {target}")
    require(not allows("vendor_file", "system", "module_load"),
            "Unexpected generic vendor module permission")


def check_policy(checker, policy):
    with tempfile.TemporaryDirectory() as tmp:
        conf = Path(tmp) / "policy.conf"
        subprocess.run([checker, "-b", "-M", "-F", "-o", conf, policy],
                       capture_output=True, check=True, timeout=120)
        policy_rules(conf.read_text())


def check_label(contexts):
    expected = f"u:object_r:{MODULE_TYPE}:s0"
    dedicated = False
    labels = {DRIVER: None, "/system" + DRIVER: None}
    for line in contexts.splitlines():
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        require(len(fields) in (2, 3), "Malformed file_contexts entry")
        pattern, label = fields[0], fields[-1]
        if label == expected:
            require(not dedicated and pattern == r"/(vendor|system/vendor)/lib/modules/wlan\.ko",
                    "Dedicated WLAN type must only label wlan.ko")
            dedicated = True
        if len(fields) == 3 and fields[1] != "--":
            require(fields[1] in {"-b", "-c", "-d", "-l", "-p", "-s"}, "Unknown file type")
            continue
        try:
            regex = re.compile(pattern)
        except re.error as error:
            raise ValueError("Invalid file_contexts pattern") from error
        for path in labels:
            if regex.fullmatch(path):
                labels[path] = label
    require(all(label == expected for label in labels.values()),
            "Unexpected or missing wlan.ko file context")


def modules(product):
    # Reuse the full checker so the module, certificate and symbol versions
    # are tied to the same Kbuild and the same vendor directory.
    verifier = Path(__file__).resolve().parents[2] / "configs/kernel/verify_modules.py"
    proc = subprocess.run([sys.executable, "-IB", verifier, "--profile", "m",
                           "--modules", product / "vendor/lib/modules", product / "obj/KERNEL_OBJ"],
                          text=True, capture_output=True)
    require(proc.returncode == 0, "Signed module checks failed: " + proc.stderr.strip())
    result = json.loads(proc.stdout)
    require("wlan" not in result["modules_load"], "Wi-Fi must remain on demand")
    return {"release": result["release"], "wlan_sha256": result["modules"]["wlan.ko"]["sha256"],
            "certificate_sha256": result["public_cert_sha256"]}


def verify(out, hal_only=False):
    product = out / "target/product/J706F"
    vendor = product / "vendor"
    checker = out / "host/linux-x86/bin/checkpolicy"
    soong(json.loads((out / "soong/soong.lineage_J706F.variables").read_text()))
    hal = regular(vendor / "lib64/libwifi-hal.so")
    service = regular(vendor / "bin/hw/android.hardware.wifi-service")
    library(hal)
    arm64(service, "Wi-Fi service")
    require(b"libwifi-hal.so\0" in service, "Wi-Fi service is missing the HAL dependency")
    init = regular(vendor / "etc/init/android.hardware.wifi-service.rc").decode()
    require(any("SYS_MODULE" in line.split()[1:] for line in init.splitlines()
                if line.strip().startswith("capabilities ")), "Missing Wi-Fi service SYS_MODULE")
    policy = vendor / "etc/selinux/precompiled_sepolicy"
    blob = regular(policy)
    check_label(regular(policy.parent / "vendor_file_contexts").decode())
    check_policy(checker, policy)
    return {"driver": DRIVER, "modules": None if hal_only else modules(product), "hal_sha256": hashlib.sha256(hal).hexdigest(),
            "service_sha256": hashlib.sha256(service).hexdigest(),
            "policy_sha256": hashlib.sha256(blob).hexdigest(),
            "module_type": MODULE_TYPE, "generic_vendor_module_load": False,
            "runtime_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--hal-only", action="store_true",
                        help="check binaries and policy before building the vendor module set")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.out, args.hal_only), indent=2))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
