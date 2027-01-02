#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare a Lineage KERNEL_OBJ to the independent Revanta --a17 configuration."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


RELEASE = "4.14.357-revanta.2026.12.32"
COMPILER = "clang-r416183b"
VERSION = "12.0.5"
OPTIMIZATION = "-O2"
# fcm7 already requires LZ4. Only XZ is extra in the Lineage ramdisk.
RAMDISK_OPTIONS = {
    **dict.fromkeys(("RD_XZ", "DECOMPRESS_XZ", "XZ_DEC", "XZ_DEC_BCJ",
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
    if mode != "m":
        raise ValueError("Unsupported WLAN profile")
    required = {
        "LOCALVERSION": '""',
        "LOCALVERSION_AUTO": "n",
        "TB_J706F_ZUI12": "n",
        "MODULE_FORCE_LOAD": "n",
        "PROVE_LOCKING": "n",
        "TB_J706F_RAM_AUDIT": "n",
        "TB_J706F_AUDIO_DIAG": "n",
        "BUILD_ARM64_DT_OVERLAY": "n",
        "SND_SOC_CS35L41": "m",
        "SND_SOC_CS35L41_I2C": "m",
        "QCA_CLD_WLAN": mode,
        "QCA_CLD_WLAN_AUTOSTART": "n",
        "TB_J706F_AUDIO": mode,
        "TB_J706F_AUDIO_BUILTIN": "n",
        "IKHEADERS": "y",
        "MODULE_SIG_HASH": '"sha512"',
        "KFENCE_SAMPLE_INTERVAL": "100",
        "KFENCE_NUM_OBJECTS": "255",
        "ANDROID_LOW_MEMORY_KILLER": "n",
        "PSI_DEFAULT_DISABLED": "n",
        "BPF_UNPRIV_DEFAULT_OFF": "n",
        "CC_OPTIMIZE_FOR_PERFORMANCE": "y",
        "CC_OPTIMIZE_FOR_SIZE": "n",
        "LTO_NONE": "n",
        "ROP_PROTECTION_NONE": "n",
        "CFI_PERMISSIVE": "n",
        "SERIAL_AMBA_PL011": "n",
        "SERIAL_AMBA_PL011_CONSOLE": "n",
    }
    for key in (
        "MODULE_SIG_FORCE", "MODULE_UNLOAD", "WIREGUARD", "USERFAULTFD_MOVE",
        "FUSE_FS", "FUSE_PASSTHROUGH", "REFCOUNT_FULL", "SECURITY_DMESG_RESTRICT",
        "SECURITY_PERF_EVENTS_RESTRICT", "PSTORE", "PSTORE_RAM", "PSTORE_CONSOLE",
        "PSTORE_PMSG", "TB_J706F_RAMOOPS",
        "EROFS_FS_ZIP_ZSTD", "F2FS_FS_COMPRESSION", "F2FS_FS_LZO", "F2FS_FS_LZ4",
        "F2FS_FS_ZSTD", "UNICODE", "ZSTD_COMPRESS", "ZSTD_DECOMPRESS",
        "ARM64", "ARCH_SM6150", "ARCH_SDMMAGPIE", "IKCONFIG", "MODULES",
        "MODULE_SIG", "MODULE_SIG_ALL", "MODULE_SIG_SHA512", "SECURITY_SELINUX",
        "BPF_SYSCALL", "BPF_JIT", "BPF_JIT_ALWAYS_ON", "CGROUP_BPF",
        "NET_CLS_BPF", "NET_ACT_BPF", "NET_CLS_MATCHALL", "NET_ACT_POLICE",
        "NET_SCH_TBF", "XFRM_MIGRATE", "NETFILTER_XT_MATCH_BPF",
        "CGROUPS", "CGROUP_FREEZER", "MEMCG", "BLK_CGROUP", "CGROUP_SCHED", "PSI",
        "DMA_SHARED_BUFFER", "CMA", "DMA_CMA", "ION", "DMABUF_HEAPS", "DMABUF_HEAPS_SYSTEM",
        "DMABUF_HEAPS_CMA", "ANDROID_BINDER_IPC", "ANDROID_BINDERFS", "F2FS_FS",
        "F2FS_FS_ENCRYPTION", "FS_ENCRYPTION_INLINE_CRYPT", "BLK_INLINE_ENCRYPTION",
        "FS_VERITY", "FS_VERITY_BUILTIN_SIGNATURES", "INCREMENTAL_FS", "EROFS_FS",
        "EROFS_FS_XATTR", "EROFS_FS_POSIX_ACL", "EROFS_FS_SECURITY", "EROFS_FS_ZIP",
        "EROFS_FS_PCPU_KTHREAD", "EROFS_FS_PCPU_KTHREAD_HIPRI", "LIBCRC32C", "LZ4_DECOMPRESS",
        "CRYPTO_LZ4", "CRYPTO_ZSTD", "CRYPTO_CHACHA20POLY1305", "RD_LZ4", "DECOMPRESS_LZ4",
        "HIDRAW", "HID_PLAYSTATION", "PLAYSTATION_FF", "HID_SONY", "SONY_FF",
        "TB_J706F_GPU_MEM", "TRACE_GPU_MEM", "TB_J706F_RENDER_WALT",
        "CC_IS_CLANG", "AS_IS_LLVM", "LD_IS_LLD",
        "CFI_CLANG", "CFI", "CFI_CLANG_SHADOW", "LTO", "LTO_CLANG", "THINLTO",
        "SHADOW_CALL_STACK", "HAVE_MOVE_PMD", "HAVE_MOVE_PUD", "KFENCE", "USERFAULTFD",
        "MEMCG_SWAP", "ARM64_4K_PAGES", "STRICT_MODULE_RWX", "CC_STACKPROTECTOR_STRONG",
        "VMAP_STACK", "RANDOMIZE_BASE", "STRICT_KERNEL_RWX", "MODVERSIONS",
    ):
        required[key] = "y"
    # Kconfig omits hidden options. The netd default must be explicit.
    if "BPF_UNPRIV_DEFAULT_OFF" not in values:
        raise ValueError("Missing CONFIG_BPF_UNPRIV_DEFAULT_OFF")
    for key, value in required.items():
        if values.get(key, "n") != value:
            raise ValueError(f"Expected CONFIG_{key}={value}")


def check_linked(obj):
    # Kbuild writes the probed tool identities into auto.conf.cmd. These
    # checks are independent of the options requested in revanta.config.
    probe = (obj / "include/config/auto.conf.cmd").read_text().splitlines()
    for key, name in (("CC", "clang"), ("AS", "llvm"), ("LD", "lld")):
        if f'ifneq "$(KBUILD_{key}_NAME)" "{name}"' not in probe:
            raise ValueError(f"Unexpected Kbuild {key} probe")
    compile_lines = (obj / "fs/.userfaultfd.o.cmd").read_text().splitlines()
    command = compile_lines[0].split() if compile_lines else []
    flags = {"--target=aarch64-linux-gnu", "-fintegrated-as", "-flto=thin",
             "-ffixed-x18", "-fsanitize=shadow-call-stack", "-fsanitize=cfi",
             "-fsanitize-cfi-cross-dso", "-fno-sanitize-cfi-canonical-jump-tables"}
    stack_flags = [f for f in command if f.startswith(("-fstack-protector", "-fno-stack-protector"))]
    optimizations = [f for f in command if re.fullmatch(r"-O[0123szg]|-Ofast", f)]
    if (not flags.issubset(command) or
            not any(f.endswith(f"/{COMPILER}/bin/clang.real") for f in command) or
            optimizations[-1:] != [OPTIMIZATION] or
            stack_flags[-1:] != ["-fstack-protector-strong"] or
            any(f.startswith(("-fno-sanitize=cfi", "-fno-sanitize=shadow-call-stack",
                              "-fno-lto", "-no-integrated-as")) for f in command)):
        raise ValueError("Missing USERFAULTFD instrumentation")
    symbols = (obj / "System.map").read_text()
    for name in ("sys_userfaultfd", "userfaultfd_ioctl", "userfaultfd_init"):
        pattern = name.replace("sys_", "(?:sys|SyS)_")
        if not re.search(r"^[0-9a-f]+ [Tt] " + pattern +
                         r"(?:\$[0-9a-f]{32})?(?:\.cfi|\.llvm\.[0-9]+)*$", symbols, re.M):
            raise ValueError(f"Missing linked {name}")


def inspect_elf(obj, kernel):
    # Reuse the kernel's ARM64 ELF inspection, including actual CFI entry
    # alignment, SCS instruction counts and genksyms/modpost agreement.
    checker = kernel / "scripts/tb-j706f/fcm7/cfi/verify.py"
    result = subprocess.run([sys.executable, "-IB", checker, obj], capture_output=True, text=True)
    if result.returncode:
        raise ValueError("FCM 7 ELF checks failed: " + result.stderr.strip().split("\n")[-1])
    return result.stdout.splitlines()


def verify(obj, reference, mode, config_only=False):
    target = obj / ".config"
    if target.samefile(reference):
        raise ValueError("Supply the independent --a17 .config as the reference")
    actual = read_config(target)
    expected = read_config(reference)
    check_profile(actual, mode)
    check_profile(expected, mode)
    if any(expected.get(key, "n") != "n" for key in RAMDISK_OPTIONS):
        raise ValueError("Expected the original Revanta compression profile")
    expected.update(RAMDISK_OPTIONS)
    changed = sorted(k for k in actual.keys() | expected.keys()
                     if actual.get(k) != expected.get(k))
    if changed:
        raise ValueError("Changed configuration options: " + ", ".join(changed))
    summary = {
        "profile": mode,
        "stage": "fcm7",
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
            'LINUX_COMPILE_BY "builder"', 'LINUX_COMPILE_HOST "j706f.local"',
            'Mon Aug 28 13:45:16 CST 2023', 'r416183b', f'clang version {VERSION}', f'LLD {VERSION}',
        )):
            raise ValueError("Unexpected build identity, timestamp or compiler")
        check_linked(obj)
        summary["release"] = release
        summary["compiler"] = COMPILER
        summary["optimization"] = OPTIMIZATION
        summary["userfaultfd_linked"] = True
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel_obj", type=Path)
    parser.add_argument("--kernel-source", type=Path, default=Path("kernel/lenovo/sm6150"))
    parser.add_argument("--reference", required=True, type=Path, help="standalone .config")
    parser.add_argument("--profile", choices=["m"], required=True)
    parser.add_argument("--config-only", action="store_true",
                        help="check only Kconfig before the kernel has been built")
    args = parser.parse_args()
    try:
        report = verify(args.kernel_obj, args.reference, args.profile, args.config_only)
        if not args.config_only:
            report["cfi_scs"] = inspect_elf(args.kernel_obj, args.kernel_source)
        print(json.dumps(report, sort_keys=True))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
