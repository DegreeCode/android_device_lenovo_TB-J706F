#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Inspect J706F ARM64 Connectivity ELF files, optionally inside the shipped APEX."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

KIT = Path("kernel/lenovo/sm6150/scripts/tb-j706f/lineage24")
CONNECTIVITY = Path("packages/modules/Connectivity")
APEX = "com.android.tethering"
CLIENTS = {
    "bin/netbpfload": (b"J706F: requiring full API 37 BPF objects", b"Incomplete J706F API 37 BPF object"),
    "lib64/libnetd_updatable.so": (b"Unexpected cgroup program for ", b"Required network BPF objects were not published"),
}
BPF = Path("etc/bpf/mainline")
RING = "etc/bpf/bpfRingbufProg.bpf"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file(root, name):
    path = root / name
    require(path.is_file() and path.resolve() == root.resolve() / name, f"Missing or linked {name}")
    return path


def check_clients(root):
    for name, tokens in CLIENTS.items():
        raw = file(root, name).read_bytes()
        require(raw[:6] == b"\x7fELF\x02\x01" and raw[18:20] == b"\xb7\x00" and
                all(t in raw for t in tokens), f"Wrong ABI or missing J706F checks in {name}")


def payload(root, system, packaged):
    check_clients(root)
    names = list(CLIENTS)
    names += [BPF / f"{base}{suffix}.o" for base in ("netd", "offload") for suffix in ("", "@j706f")]
    if packaged:
        names += [BPF / name for name in ("clatd.o", "test.o", "dscpPolicy.o")]
        rc = "etc/netbpfload.35rc"
        names.append(rc)
        require(sha(file(root, rc)) == sha(CONNECTIVITY / "bpf/loader/netbpfload.35rc"), "APEX init mismatch")
        require(sha(file(system, "etc/init/netbpfload.rc")) == sha(CONNECTIVITY / "bpf/loader/netbpfload.rc"),
                "Platform init mismatch")
        require(not (system / "etc/init/bpfloader.rc").exists(), "Duplicate platform loader")
        file(system, "bin/bpfloader")
    hashes = {str(n): sha(file(root, n)) for n in names}
    checker = KIT / "objects/qa/check_elf.py"
    def check(script, *args):
        return subprocess.check_output([sys.executable, "-B", script, *args], text=True)
    programs = json.loads(check(checker, root / BPF))
    require({k: (v["maps"], v["programs"]) for k, v in programs.items()} ==
            {"netd": (35, 19), "offload": (9, 8)}, "Unexpected program or map count")
    check(KIT / "connectivity/verify-loader.py", CONNECTIVITY, checker, "--objects", root / BPF)
    ring = file(system, RING)
    check(KIT / "platform/check_elf.py", ring)
    return {"sha256": hashes, "programs": programs, "platform_ringbuf_sha256": sha(ring),
            "apex_verified": packaged, "runtime_verified": False}


def verify(out, staged):
    product = out / "target/product/J706F"
    system = product / "system"
    if staged:
        return payload(product / "apex" / APEX, system, False)
    packages = [system / "apex" / (APEX + suffix) for suffix in (".apex", ".capex")]
    installed = [p for p in packages if p.is_file() and not p.is_symlink()]
    require(len(installed) == 1, "Expected one installed Tethering APEX")
    package = installed[0]
    digest = sha(package)
    intermediate = out / "soong/.intermediates" / CONNECTIVITY / "Tethering/apex" / APEX
    require(any(not p.is_symlink() and p.is_file() and sha(p) == digest
                for p in intermediate.rglob(package.name)), "APEX differs from the source build")
    host = out / "host/linux-x86/bin"
    debugfs = host / "debugfs"
    if not debugfs.exists():
        debugfs = host / "debugfs_static"
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "apex"
        subprocess.run([host / "deapexer", "--debugfs_path", debugfs, "--fsckerofs_path", host / "fsck.erofs",
                        "extract", package, dest], check=True, stdout=subprocess.DEVNULL)
        result = payload(dest, system, True)
    return dict(result, package_sha256=digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--staged", action="store_true", help="check native staging before APEX assembly")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.out.resolve(), args.staged), indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
