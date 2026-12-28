#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the packaged ARM64 modules against the exact Revanta build, offline."""

import argparse
from collections import Counter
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


def certificate_der(path):
    require(not path.is_symlink() and path.is_file(), "Missing public signing certificate")
    raw = path.read_bytes()
    require(b"PRIVATE KEY" not in raw, "Private key material in signing certificate")
    if b"-----BEGIN CERTIFICATE-----" in raw:
        require(raw.count(b"-----BEGIN CERTIFICATE-----") == 1 and
                raw.count(b"-----END CERTIFICATE-----") == 1,
                "Expected one DER certificate")
        result = subprocess.run(
            ["openssl", "x509", "-in", str(path), "-outform", "DER"],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        require(result.returncode == 0 and result.stdout, "Invalid signing certificate")
        return result.stdout
    result = subprocess.run(
        ["openssl", "x509", "-inform", "DER", "-in", str(path), "-outform", "DER"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    require(result.returncode == 0 and result.stdout == raw, "Expected one DER certificate")
    return raw


def public_certificate(obj, tmp):
    der = certificate_der(obj / "certs/signing_key.x509")
    image = obj / "arch/arm64/boot/Image"
    require(not image.is_symlink() and image.is_file(), "Missing kernel Image")
    require(der in image.read_bytes(), "Certificate absent from Image")
    pem = tmp / "certificate.pem"
    subprocess.run(["openssl", "x509", "-inform", "DER", "-outform", "PEM",
                    "-out", str(pem)], input=der, check=True, capture_output=True, timeout=30)
    return pem, sha256(der).hexdigest()


def signature_ok(pem, payload, signature):
    # Trust only the signer identified by Kbuild's public certificate.
    try:
        printed = subprocess.run(
            ["openssl", "cms", "-inform", "DER", "-cmsout", "-print"],
            input=signature, capture_output=True, timeout=30)
        require(printed.returncode == 0 and b"eContent: <ABSENT>" in printed.stdout,
                "Expected detached PKCS#7 signature")
        # Match Linux 4.14 VERIFYING_MODULE_SIGNATURE: detached pkcs7-data,
        # no authenticated attributes, RSA PKCS#1 v1.5 and SHA-512.
        for field in (rb"eContentType: pkcs7-data ", rb"signedAttrs:\s*<ABSENT>",
                      rb"signatureAlgorithm:\s*algorithm: rsaEncryption "):
            require(re.search(rb"(?m)^\s*" + field, printed.stdout),
                    "Incompatible module signature format")
        algorithms = re.findall(
            rb"(?m)^\s*digestAlgorithms?:\s*algorithm: (\S+)", printed.stdout)
        require(algorithms == [b"sha512", b"sha512"], "Expected SHA-512 module signature")
    except (ValueError, subprocess.SubprocessError):
        return False
    content = pem.parent / "content"
    sig = pem.parent / "signature.der"
    content.write_bytes(payload)
    sig.write_bytes(signature)
    check = subprocess.run(
        ["openssl", "cms", "-verify", "-binary", "-inform", "DER",
         "-in", str(sig), "-nointern", "-certfile", str(pem), "-CAfile", str(pem),
         "-no-CApath", "-no-CAstore", "-purpose", "any", "-no_check_time",
         "-content", str(content), "-out", "/dev/null"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    return check.returncode == 0


def cstring(data, start):
    end = data.find(b"\0", start)
    require(end >= start, "Unterminated ELF string")
    return data[start:end].decode("ascii")


def _module_metadata(data, stem):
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
        require(not name.startswith((".debug", ".zdebug")), "Module is not stripped")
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
    version_data = contents(lookup["__versions"])
    require(len(version_data) % 64 == 0, "Invalid module version section")
    for crc, buf in struct.iter_unpack("<Q56s", version_data):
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

    def entries(key):
        prefix = key.encode() + b"="
        return [x[len(prefix):].decode("ascii") for x in fields if x.startswith(prefix)]

    return versions, exports, deps, value("name"), entries("alias"), entries("softdep")


def module_info(data, stem):
    versions, exports, deps, *_ = _module_metadata(data, stem)
    return versions, exports, deps


def module_owner(name):
    return re.sub(r"(?:\.lto|\.ko)+$", "", name)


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
    owner = module_owner(owner)
    require(exports == {name for name, (_, provider) in symbols.items()
                        if module_owner(provider) == owner},
            "Export list differs from Module.symvers")
    needed = set()
    for name, expected in versions.items():
        require(name in symbols, "Unresolved import " + name)
        crc, provider = symbols[name]
        require(crc == expected, "Modversion CRC mismatch for " + name)
        if provider == "vmlinux":
            require(name in kernel_exports, "Missing kernel export " + name)
        else:
            needed.add(Path(module_owner(provider)).name)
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


def audio_load_rule():
    text = (HERE.parent / "audio/BoardConfigAudio.mk").read_text()
    text = re.sub(r"\\\r?\n", " ", text)
    text = re.sub(r"(?m)#.*$", "", text)
    match = re.search(
        r"^\s*BOARD_VENDOR_KERNEL_MODULES_LOAD\s*(?::=|\+=|\?=|=)\s*(.*)$", text, re.M)
    require(match, "Missing audio module load rule")
    expected = [Path(name).stem for name in match[1].split()]
    require(len(expected) == len(set(expected)), "Duplicate audio load entry")
    return expected


def check_load(directory, mode, audio, order=None):
    load = directory / "modules.load"
    require(not load.is_symlink() and (not load.exists() or load.is_file()),
            "Invalid modules.load file")
    actual = load.read_text().splitlines() if load.is_file() else []
    expected = []
    if mode == "m":
        expected = audio_load_rule()
        require(len(expected) == len(audio) and set(expected) == set(audio),
                "Audio load rule mismatch")
        if order is not None:
            require(expected == list(order), "Unexpected audio load rule order")
            expected = list(order)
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
    visiting, done = set(), set()

    def visit(stem):
        require(stem not in visiting, "Invalid dependency graph")
        if stem in done:
            return
        visiting.add(stem)
        for child in dependencies[stem]:
            require(child in dependencies, "Invalid dependency graph")
            visit(child)
        visiting.remove(stem)
        done.add(stem)

    for stem in dependencies:
        visit(stem)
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


def check_indexes(directory, expected):
    for filename, records in expected.items():
        path = directory / filename
        require(not path.is_symlink() and path.is_file(),
                "Missing or linked " + filename)
        actual = [line for line in path.read_text().splitlines()
                  if line.strip() and not line.startswith("#")]
        require(Counter(actual) == Counter(records), "Stale " + filename + " entries")


def verify(obj, directory, kernel, mode, negative):
    require(mode == "m", "Only the modular profile m is supported")
    sys.path.insert(0, str(kernel / "scripts/tb-j706f"))
    import module_order
    audio_order = [Path(item).stem for item in module_order.AUTOLOAD_ORDER]
    import row

    values = read_config(obj / ".config")
    check_profile(values, mode)
    require(values.get("MODVERSIONS") == "y", "Missing CONFIG_MODVERSIONS")
    require((obj / "include/config/kernel.release").read_text().strip() == RELEASE,
            "Wrong Kbuild release")
    expected = (set(row.REVANTA_MODULES) | set(row.AUDIO_MODULES) |
                set(row.AMP_MODULES) | {row.WLAN_MODULE})
    require(len(expected) == 44, "Unexpected contract module set")
    audio = {Path(n).stem for n in row.AUDIO_MODULES | row.AMP_MODULES}
    require(len(audio) == 32 and set(audio_order) == audio, "Unexpected audio autoload set")
    order = (obj / "modules.order").read_text().splitlines()
    require(len(order) == len(expected) and set(order) == {"kernel/" + n for n in expected},
            "Unexpected Kbuild modules.order")
    names = {Path(name).name for name in expected}
    require(len(names) == len(expected), "Duplicate module basenames")
    check_files(directory, names)
    load = check_load(directory, mode, audio, audio_order)
    symbols = symbol_table((obj / "Module.symvers").read_text().splitlines())
    kernel_exports = {s.removeprefix("__ksymtab_") for s in
                      re.findall(r"^\w+ \w (__ksymtab_\w+)$", (obj / "System.map").read_text(), re.M)}
    require({module_owner(provider) for _, provider in symbols.values()} <=
            {"vmlinux"} | {module_owner(p) for p in expected}, "Foreign symbol provider")
    records = {}
    deps = {}
    aliases, softdeps = [], []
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
                versions, exports, module_deps, modname, mod_aliases, mod_softdeps = \
                    _module_metadata(payload, f.stem)
                deps[f.stem] = check_symbols(
                    path.removesuffix(".ko"), (versions, exports, module_deps),
                    symbols, kernel_exports)
            except ValueError as exc:
                raise ValueError(f"{f.name}: {exc}") from exc
            name = modname.replace("-", "_")
            aliases.extend(f"alias {value} {name}" for value in mod_aliases)
            softdeps.extend(f"softdep {name} {value}" for value in mod_softdeps)
            records[f.name] = {"sha256": sha256(data).hexdigest(),
                               "versioned": len(versions), "exports": len(exports)}
        check_indexes(directory, {"modules.alias": aliases, "modules.softdep": softdeps})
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
    cli.add_argument("--profile", choices=["m"], required=True)
    cli.add_argument("--modules", type=Path, required=True, help="vendor/lib/modules")
    cli.add_argument("--negative-tests", action="store_true")
    args = cli.parse_args()
    try:
        print(json.dumps(verify(args.kernel_obj, args.modules, args.kernel_source,
                                args.profile, args.negative_tests), sort_keys=True))
    except (OSError, ValueError, struct.error, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from error
