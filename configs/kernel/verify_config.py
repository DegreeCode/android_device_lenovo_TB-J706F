#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare a Lineage KERNEL_OBJ to the independent Revanta --a17 configuration."""

import argparse
import hashlib
import json
from pathlib import Path
import re


RELEASE = "4.14.357-revanta.2026.12.1"
# Exact Kconfig closure of RD_XZ and RD_LZ4 on the pinned 4.14 tree.
# The independent Revanta comparison uses its original gzip profile.
RAMDISK_OPTIONS = {
    **dict.fromkeys(("RD_XZ", "RD_LZ4", "DECOMPRESS_XZ", "XZ_DEC", "XZ_DEC_BCJ",
                     "XZ_DEC_X86", "XZ_DEC_POWERPC", "XZ_DEC_IA64", "XZ_DEC_ARM",
                     "XZ_DEC_ARMTHUMB", "XZ_DEC_SPARC"), "y"),
    "XZ_DEC_TEST": "n",
}


def read_config(path):
    values = {}
    for number, line in enumerate(path.read_text().splitlines(), 1):
        assignment = re.fullmatch(r"CONFIG_(\w+)=(.+)", line)
        unset = re.fullmatch(r"# CONFIG_(\w+) is not set", line)
        if assignment:
            key, value = assignment.groups()
        elif unset:
            key, value = unset[1], "n"
        elif not line or line.startswith("#"):
            continue
        else:
            raise ValueError(f"Malformed Kconfig line {number}")
        if key in values:
            raise ValueError(f"Duplicate CONFIG_{key}")
        values[key] = value
    return values


def check_profile(values, mode):
    required = {
        "LOCALVERSION": '""',
        "LOCALVERSION_AUTO": "n",
        "TB_J706F_RAM_AUDIT": "n",
        "BUILD_ARM64_DT_OVERLAY": "n",
        "SND_SOC_CS35L41": "n",
        "SND_SOC_CS35L41_I2C": "n",
        "QCA_CLD_WLAN": mode,
        "QCA_CLD_WLAN_AUTOSTART": "y" if mode == "y" else "n",
        "TB_J706F_AUDIO": mode,
        "IKHEADERS": "m" if mode == "y" else "y",
        "MODULE_SIG_HASH": '"sha512"',
    }
    for key in (
        "ARM64", "ARCH_SM6150", "ARCH_SDMMAGPIE", "IKCONFIG", "MODULES",
        "MODULE_SIG", "MODULE_SIG_ALL", "MODULE_SIG_SHA512", "SECURITY_SELINUX",
        "BPF_SYSCALL", "BPF_JIT", "BPF_JIT_ALWAYS_ON", "CGROUP_BPF",
        "NET_CLS_BPF", "NET_ACT_BPF", "NET_CLS_MATCHALL", "NET_ACT_POLICE",
        "NET_SCH_TBF", "XFRM_MIGRATE", "NETFILTER_XT_MATCH_BPF",
    ):
        required[key] = "y"
    for key, value in required.items():
        # Kconfig omits symbols with unsatisfied parent dependencies.
        if values.get(key, "n") != value:
            raise ValueError(f"Expected CONFIG_{key}={value}")


def verify(obj, reference, mode, config_only=False):
    target = obj / ".config"
    if target.samefile(reference):
        raise ValueError("Supply the independent --a17 .config as the reference")
    actual = read_config(target)
    expected = read_config(reference)
    check_profile(actual, mode)
    if any(expected.get(key, "n") != "n" for key in RAMDISK_OPTIONS):
        raise ValueError("Expected the original Revanta compression profile")
    expected.update(RAMDISK_OPTIONS)
    changed = sorted(k for k in actual.keys() | expected.keys()
                     if actual.get(k) != expected.get(k))
    if changed:
        raise ValueError("Changed configuration options: " + ", ".join(changed))
    summary = {
        "profile": mode,
        "stage": "net",
        "options": len(actual),
        "module_options": sum(v == "m" for v in actual.values()),
        "ramdisk_options": RAMDISK_OPTIONS,
        "config_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "reference_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
    }
    if not config_only:
        release = (obj / "include/config/kernel.release").read_text().strip()
        uts = (obj / "include/generated/utsrelease.h").read_text().splitlines()
        if release != RELEASE or f'#define UTS_RELEASE "{RELEASE}"' not in uts:
            raise ValueError("Unexpected kernel release")
        info = (obj / "include/generated/compile.h").read_text()
        if not all(value in info for value in (
            'LINUX_COMPILE_BY "builder"', 'LINUX_COMPILE_HOST "localhost"',
            'Mon Aug 28 13:45:16 CST 2023', 'r377782d', 'clang version', 'GNU ld',
        )):
            raise ValueError("Unexpected build identity, timestamp or compiler")
        summary["release"] = release
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel_obj", type=Path)
    parser.add_argument("--reference", required=True, type=Path, help="standalone .config")
    parser.add_argument("--profile", choices=["y", "m"], required=True)
    parser.add_argument("--config-only", action="store_true",
                        help="check only Kconfig before the kernel has been built")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.kernel_obj, args.reference, args.profile,
                                args.config_only), sort_keys=True))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
