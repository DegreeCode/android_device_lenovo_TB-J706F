#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the packaged ARM64 modules against the exact Revanta build, offline."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from verify_config import RELEASE, check_profile, read_config

MAGIC = b"~Module signature appended~\n"
PREFIX = "/vendor/lib/modules/"
VERMAGIC = RELEASE + " SMP preempt mod_unload modversions aarch64"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def split_signature(data):
    # scripts/sign-file.c appends detached PKCS#7, a 12-byte descriptor and magic.
    require(data.endswith(MAGIC) and len(data) > len(MAGIC) + 12, "Missing module signature")
    end = len(data) - len(MAGIC) - 12
    kind, length = struct.unpack_from(">8sI", data, end)
    require(kind == b"\0\0\x02" + bytes(5) and 0 < length < end, "Invalid PKCS#7 trailer")
    return data[:end - length], data[end - length:end]


def public_certificate(obj, tmp):
    cert = obj / "certs/signing_key.x509"
    require(not cert.is_symlink() and cert.is_file(), "Missing public signing certificate")
    der = cert.read_bytes()
    require(der.startswith(b"\x30\x82") and len(der) == 4 + int.from_bytes(der[2:4], "big"),
            "Expected one DER certificate")
    require(der in (obj / "arch/arm64/boot/Image").read_bytes(), "Certificate absent from Image")
    pem = tmp / "certificate.pem"
    subprocess.run(["openssl", "x509", "-inform", "DER", "-out", pem], input=der,
                   check=True, capture_output=True)
    return pem, sha256(der).hexdigest()


def signature_ok(pem, payload, signature):
    # Trust only the signer identified by Kbuild's public certificate.
    content = pem.parent / "content"
    content.write_bytes(payload)
    check = subprocess.run(
        ["openssl", "cms", "-verify", "-binary", "-inform", "DER",
         "-nointern", "-certfile", pem, "-CAfile", pem, "-purpose", "any",
         "-content", content, "-out", "/dev/null"],
        input=signature, capture_output=True)
    return check.returncode == 0


def cstring(data, start):
    end = data.find(b"\0", start)
    require(end >= start, "Unterminated ELF string")
    return data[start:end].decode("ascii")


def module_info(data, stem):
    # Only little-endian AArch64 ET_REL modules from the 4.14 Kbuild are valid.
    require(len(data) >= 64 and data[:7] == b"\x7fELF\x02\x01\x01" and
            struct.unpack_from("<HH", data, 16) == (1, 183), "Unexpected module architecture")
    start, = struct.unpack_from("<Q", data, 40)
    size, count, string_idx = struct.unpack_from("<HHH", data, 58)
    require(size == 64 and 0 < string_idx < count and start + count * size <= len(data),
            "Invalid ELF section table")
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, start + i * size) for i in range(count)]

    def contents(idx):
        require(0 < idx < count, "Invalid section index")
        offset, length = sections[idx][4:6]
        require(offset + length <= len(data), "Truncated ELF section")
        return data[offset:offset + length]

    names = contents(string_idx)
    lookup = {}
    for i, section in enumerate(sections):
        name = cstring(names, section[0])
        if name in (".modinfo", ".symtab", "__versions"):
            require(name not in lookup, "Duplicate " + name)
            lookup[name] = i
    require(len(lookup) == 3, "Missing module metadata")
    fields = contents(lookup[".modinfo"]).split(b"\0")

    def value(key):
        prefix = key.encode() + b"="
        hits = [x[len(prefix):] for x in fields if x.startswith(prefix)]
        require(len(hits) == 1, "Invalid .modinfo key " + key)
        return hits[0].decode("ascii")

    require(value("vermagic") == VERMAGIC, "Wrong vermagic")
    require(value("name") == stem.replace("-", "_"), "Wrong module name")
    deps = value("depends").split(",") if value("depends") else []
    versions = {}
    for crc, buf in struct.iter_unpack("<Q56s", contents(lookup["__versions"])):
        name = cstring(buf, 0)
        require(name and name not in versions, "Duplicate or empty module version entry")
        versions[name] = crc
    symtab = lookup[".symtab"]
    require(sections[symtab][9] == 24, "Invalid ELF symbol table")
    strings = contents(sections[symtab][6])
    imports, exports = {"module_layout"}, set()
    for pos, info, _, idx, _, _ in struct.iter_unpack("<IBBHQQ", contents(symtab)):
        name = cstring(strings, pos)
        if idx == 0 and info >> 4 == 1:  # strong undefined reference
            imports.add(name)
        if idx and name.startswith("__ksymtab_"):
            exports.add(name.removeprefix("__ksymtab_"))
    require(imports <= versions.keys(), "Unversioned import in " + stem)
    return versions, exports, deps


def symbol_table(lines):
    symbols = {}
    for line in lines:
        parts = line.split()
        require(len(parts) == 4 and re.fullmatch(r"0x[0-9a-fA-F]{8}", parts[0]),
                "Malformed Module.symvers")
        crc, symbol, owner, kind = parts
        require(symbol not in symbols and kind.startswith("EXPORT_"), "Invalid exported symbol")
        symbols[symbol] = (int(crc, 16), owner)
    return symbols


def check_symbols(owner, info, symbols, kernel_exports):
    versions, exports, deps = info
    require(exports == {name for name, (_, provider) in symbols.items() if provider == owner},
            "Export list differs from Module.symvers")
    needed = set()
    for name, expected in versions.items():
        require(name in symbols, "Unresolved import " + name)
        crc, provider = symbols[name]
        require(crc == expected, "Modversion CRC mismatch for " + name)
        if provider == "vmlinux":
            require(name in kernel_exports, "Missing kernel export " + name)
        else:
            needed.add(Path(provider).name)
    require(needed == set(deps) and len(deps) == len(needed), "Incorrect module dependencies")
    return needed


def check_files(directory, expected):
    require(directory.is_dir() and not directory.is_symlink(), "Missing or linked module directory")
    present = set()
    for f in directory.rglob("*.ko"):
        require(not f.is_symlink() and f.is_file() and f.parent == directory,
                "Expected flat, regular module files")
        present.add(f.name)
    require(present == expected, "Missing or unexpected packaged kernel modules")


def check_load(directory, mode, audio):
    load = directory / "modules.load"
    require(not load.is_symlink() and (not load.exists() or load.is_file()),
            "Invalid modules.load file")
    actual = load.read_text().splitlines() if load.is_file() else []
    expected = []
    if mode == "m":
        text = (HERE.parent / "audio/BoardConfigAudio.mk").read_text().replace("\\\n", " ")
        match = re.search(r"^\s*BOARD_VENDOR_KERNEL_MODULES_LOAD\s*:= *(.+)$", text, re.M)
        require(match, "Missing audio module load rule")
        expected = [Path(name).stem for name in match[1].split()]
        require(len(expected) == len(audio) and set(expected) == audio, "Audio load rule mismatch")
    require(actual == expected, "Unexpected modules.load")
    return actual


def check_dep(lines, dependencies):
    index = {}
    for line in lines:
        module, colon, others = line.partition(":")
        require(colon and module not in index, "Invalid modules.dep")
        index[module] = set(others.split())
        require(len(index[module]) == len(others.split()), "Duplicate dependency")
    require(set(index) == {PREFIX + stem + ".ko" for stem in dependencies}, "Wrong module paths")
    for stem, names in dependencies.items():
        pending = list(names)
        seen = set()
        while pending:
            name = pending.pop()
            require(name in dependencies and name != stem, "Invalid dependency graph")
            if name not in seen:
                pending.extend(dependencies[name])
                seen.add(name)
        require(index[PREFIX + stem + ".ko"] == {PREFIX + n + ".ko" for n in seen},
                "Incorrect modules.dep for " + stem)


def verify(obj, directory, kernel, mode, negative):
    sys.path.insert(0, str(kernel / "scripts/tb-j706f"))
    import row

    values = read_config(obj / ".config")
    check_profile(values, mode)
    require(values.get("MODVERSIONS") == "y", "Missing CONFIG_MODVERSIONS")
    require((obj / "include/config/kernel.release").read_text().strip() == RELEASE,
            "Wrong Kbuild release")
    expected = set(row.REVANTA_MODULES)
    if mode == "m":
        expected.update(row.AUDIO_MODULES | {row.WLAN_MODULE})
    else:
        expected.add(row.KHEADERS_MODULE)
    order = (obj / "modules.order").read_text().splitlines()
    require(len(order) == len(expected) and set(order) == {"kernel/" + n for n in expected},
            "Unexpected Kbuild modules.order")
    names = {Path(name).name for name in expected}
    require(len(names) == len(expected), "Duplicate module basenames")
    check_files(directory, names)
    load = check_load(directory, mode, {Path(n).stem for n in row.AUDIO_MODULES})
    symbols = symbol_table((obj / "Module.symvers").read_text().splitlines())
    kernel_exports = {s.removeprefix("__ksymtab_") for s in
                      re.findall(r"^\w+ \w (__ksymtab_\w+)$", (obj / "System.map").read_text(), re.M)}
    require({provider for _, provider in symbols.values()} <=
            {"vmlinux"} | {p.removesuffix(".ko") for p in expected}, "Foreign symbol provider")
    records = {}
    deps = {}
    with tempfile.TemporaryDirectory() as tmp:
        pem, cert_hash = public_certificate(obj, Path(tmp))
        for path in sorted(expected):
            f = directory / Path(path).name
            data = f.read_bytes()
            require(not any(marker in data for marker in (b"/home/", b"/Users/", b"j706f-rtc",
                                                          b"-----BEGIN PRIVATE KEY")),
                    "Unpublishable module " + f.name)
            payload, sig = split_signature(data)
            require(signature_ok(pem, payload, sig), "Invalid module signature for " + f.name)
            try:
                info = module_info(payload, f.stem)
                deps[f.stem] = check_symbols(path.removesuffix(".ko"), info, symbols, kernel_exports)
            except ValueError as exc:
                raise ValueError(f"{f.name}: {exc}") from exc
            records[f.name] = {"sha256": sha256(data).hexdigest(), "versioned": len(info[0]),
                               "exports": len(info[1])}
        depfile = directory / "modules.dep"
        require(depfile.is_file() and not depfile.is_symlink(), "Missing or linked modules.dep")
        check_dep(depfile.read_text().splitlines(), deps)
        if negative:
            # Only mutate an in-memory copy. Never alter a packaged module or output directory.
            altered = bytes([payload[0] ^ 1]) + payload[1:]
            require(not signature_ok(pem, altered, sig), "Accepted modified module")
            partial = Path(tmp) / "incomplete"
            partial.mkdir()
            for n in sorted(names)[1:]:
                (partial / n).write_bytes((directory / n).read_bytes())
            try:
                check_files(partial, names)
            except ValueError:
                pass
            else:
                raise ValueError("Accepted incomplete module set")
    return {"release": RELEASE, "profile": mode, "modules": records, "modules_load": load,
            "public_cert_sha256": cert_hash, "vermagic": VERMAGIC,
            "negative_tests": ["modified_payload", "missing_module"] if negative else []}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kernel_obj", type=Path)
    cli.add_argument("--kernel-source", type=Path, default=Path("kernel/lenovo/sm6150"))
    cli.add_argument("--profile", choices=["y", "m"], required=True)
    cli.add_argument("--modules", type=Path, required=True, help="vendor/lib/modules")
    cli.add_argument("--negative-tests", action="store_true")
    args = cli.parse_args()
    try:
        print(json.dumps(verify(args.kernel_obj, args.modules, args.kernel_source,
                                args.profile, args.negative_tests), sort_keys=True))
    except (OSError, ValueError, struct.error, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
