#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the J706F target-files archive and an optional full, signed A/B OTA.

Run at the Android source root with Python 3.11+, protobuf 4.25+ and the
matching host tools. Trust the supplied public certificate independently of
the package. Only regular input files and temporary output images are used.
"""

import argparse
import base64
import hashlib
import importlib.util
import json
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


DEVICE = "J706F"
MODEL = "Lenovo TB-J706F"
LOGICAL = {"system", "product", "vendor", "system_ext"}
GROUP = "qti_dynamic_partitions"
GROUP_SIZE = 6438256640
CAPACITY = {"boot": 67108864, "recovery": 100663296, "dtbo": 25165824,
            "vbmeta": 65536, "vbmeta_system": 65536,
            **dict.fromkeys(LOGICAL, GROUP_SIZE)}
METADATA = "META-INF/com/android/metadata"
PAYLOAD = "payload.bin"
PROPERTIES = "payload_properties.txt"
HEADER = struct.Struct(">4sQQI")
CHUNK = 1024 * 1024
POSTINSTALL = {
    "RUN_POSTINSTALL_system": "true",
    "POSTINSTALL_PATH_system": "system/bin/backuptool_postinstall.sh",
    "FILESYSTEM_TYPE_system": "ext4",
    "POSTINSTALL_OPTIONAL_system": "true",
}
UPDATER_FILES = (
    "SYSTEM/bin/otapreopt_script",
    "SYSTEM/bin/update_engine",
    "SYSTEM/bin/update_verifier",
    "SYSTEM/bin/backuptool_ab.sh",
    "SYSTEM/bin/backuptool_ab.functions",
    "SYSTEM/bin/backuptool_postinstall.sh",
    "SYSTEM/addon.d/50-lineage.sh",
    "SYSTEM_EXT/priv-app/Updater/Updater.apk",
    "SYSTEM_EXT/etc/init/init.lineage-updater.rc",
)


class InvalidPackage(ValueError):
    """Failure messages contain no input paths, raw build properties or keys."""


def require(condition, message):
    if not condition:
        raise InvalidPackage(message)


def sha256(path):
    require(path.is_file() and not path.is_symlink(), "Expected a regular file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique_entries(archive):
    names = set()
    for item in archive.infolist():
        name = item.filename
        require(name == item.orig_filename and name not in names and
                not name.startswith("/") and "\\" not in name and
                ".." not in name.split("/"), "Ambiguous ZIP entry")
        names.add(name)
    return names


def small(archive, name):
    info = archive.getinfo(name)
    require(0 < info.file_size <= 4 * CHUNK and not stat.S_ISLNK(info.external_attr >> 16),
            "Invalid metadata file")
    return archive.read(info)


def runtime_pins():
    """These files are requested by name, outside the normal ELF dependency graph."""
    source = Path(__file__).resolve().parents[2] / "row-files.sha256"
    wanted = {"lib/libsdedrm.so", "lib64/libsdedrm.so",
              "firmware/cs35l41-dsp1-spk-prot.wmfw",
              "lib/libspkrprot.so", "etc/mixer_paths_idp.xml",
              "etc/audio_platform_info_intcodec.xml", "bin/cnss-daemon",
              "bin/hw/android.hardware.bluetooth@1.0-service-qti",
              "lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so",
              "lib64/hw/vendor.qti.hardware.bluetooth_sar@1.1-impl.so",
              "lib64/hw/vendor.qti.hardware.btconfigstore@2.0-impl.so",
              "lib64/hw/vendor.qti.hardware.btconfigstore@1.0-impl.so",
              "lib64/hw/com.dsi.ant@1.0-impl.so", "lib64/hw/vendor.qti.hardware.fm@1.0-impl.so"}
    for amp in range(1, 5):
        wanted.add(f"firmware/cs35l41-dsp1-spk-prot{amp}.bin")
        wanted.update(f"firmware/spk{amp}_fast_switch{n}.txt" for n in range(1, 4))
    pins = {}
    for line in source.read_text().splitlines():
        digest, name = line.split()
        if name.startswith("vendor/") and name[7:] in wanted:
            pins["VENDOR/" + name[7:]] = digest
    require(len(pins) == len(wanted), "Incomplete ROW runtime pins")
    return pins


def check_runtime_files(archive, names):
    pins = runtime_pins()
    for name, digest in pins.items():
        require(name in names, f"Missing runtime dependency {name}")
        require(hashlib.sha256(small(archive, name)).hexdigest() == digest,
                f"Wrong ROW runtime dependency {name}")
    return pins


def dms_digest():
    # Use the extractor's output pin even with Python's isolated (-I) mode.
    source = Path(__file__).resolve().parents[2] / "configs/peripherals/row_elf.py"
    spec = importlib.util.spec_from_file_location("row_elf", source)
    edits = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(edits)
    return edits.DMS_RESULT


def dolby_pins(archive, names):
    """Reject old vendor extractions, including an unmodified DMS plus both libraries."""
    service = "VENDOR/lib64/libdlbdsservice.so"
    foundation = "VENDOR/lib64/libstagefright_dms_legacy.so"
    require({service, foundation} <= names, "Missing Dolby compatibility libraries")
    digest = dms_digest()
    require(hashlib.sha256(small(archive, service)).hexdigest() == digest,
            "Stale Dolby service library, regenerate the ROW vendor tree")
    library = small(archive, foundation)
    require(library.startswith(b"\x7fELF\x02\x01") and library[18:20] == b"\xb7\0"
            and b"libstagefright_dms_legacy.so\0" in library, "Invalid Dolby foundation library")
    return {service: digest, foundation: hashlib.sha256(library).hexdigest()}


def charge_policy_pins(archive, names):
    """A disabled charger service requires the matching presence publisher."""
    hal = "VENDOR/bin/hw/android.hardware.health-service.qti"
    hal_rc = "VENDOR/etc/init/android.hardware.health-service.qti.rc"
    rc = "VENDOR/etc/init/init.j706f.hvdcp.rc"
    daemon = "VENDOR/bin/hvdcp_opti"
    require({hal, hal_rc, rc, daemon} <= names, "Missing J706F charge policy component")
    source = Path(__file__).resolve().parents[2] / "configs/power/init.j706f.hvdcp.rc"
    require(small(archive, rc) == source.read_bytes(), "Stale J706F charge policy init")
    normal_service = small(archive, hal_rc).split(b"\nservice ", 1)[0]
    require(b"group system wakelock" in normal_service, "Stale QTI Health service init")
    health = small(archive, hal)
    require(b"vendor.j706f.hvdcp.present\0" in health and
            b"/sys/class/power_supply/usb/present\0" in health,
            "Missing J706F Health USB presence publisher")
    return {name: hashlib.sha256(small(archive, name)).hexdigest() for name in (hal, hal_rc, rc, daemon)}


def check_vendor_runtime(image, tools, pins):
    """Bind the staged inputs to the expanded ext4 image used for OTA comparison."""
    debugfs = (tools / "debugfs").resolve()
    require(debugfs.is_file(), "Build the debugfs host tool")
    with tempfile.TemporaryDirectory() as tmp:
        for i, (name, digest) in enumerate(pins.items()):
            # The path is from the fixed ROW list, never supplied by the archive.
            dest = f"blob-{i}"
            command = f"dump /{name.removeprefix('VENDOR/')} {dest}"
            result = subprocess.run([debugfs, "-R", command, image.resolve()], cwd=tmp,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=30)
            blob = Path(tmp) / dest
            # debugfs may exit successfully even if the source file was missing.
            require(result.returncode == 0 and blob.is_file() and sha256(blob) == digest,
                    f"Missing or incorrect ROW dependency in vendor.img: {name}")


def properties(content, wanted=None):
    result = {}
    for line in content.decode("utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if wanted is not None and key not in wanted:
            continue
        require(sep and key and key not in result, "Malformed or duplicate property")
        result[key] = value.strip()
    return result


def exact(items, expected, message):
    values = list(items)
    require(len(values) == len(expected) and set(values) == set(expected), message)


DISPLAY_PROPERTIES = {
    "VENDOR": {"vendor.gralloc.disable_ubwc": "0", "vendor.display.disable_skip_validate": "0"},
    "SYSTEM": {"ro.surface_flinger.has_wide_color_display": "true",
               "ro.surface_flinger.has_HDR_display": "true",
               "ro.surface_flinger.use_color_management": "true",
               "ro.surface_flinger.wcg_composition_dataspace": "143261696",
               "ro.surface_flinger.protected_contents": "true",
               "ro.surface_flinger.max_frame_buffer_acquired_buffers": "3",
               "debug.sf.predict_hwc_composition_strategy": "1",
               "debug.sf.use_phase_offsets_as_durations": "false",
               "ro.surface_flinger.vsync_event_phase_offset_ns": "1000000",
               "ro.surface_flinger.vsync_sf_event_phase_offset_ns": "4000000",
               "debug.sf.early_app_phase_offset_ns": "1000000",
               "debug.sf.early_gl_app_phase_offset_ns": "1000000",
               "debug.sf.early_phase_offset_ns": "1000000",
               "debug.sf.early_gl_phase_offset_ns": "1000000"},
}


def check_display_properties(archive, names):
    # Reject stale system/vendor pairs and overrides in later property sources.
    keys = set().union(*DISPLAY_PROPERTIES.values())
    for partition in ("SYSTEM", "SYSTEM_EXT", "VENDOR", "ODM", "PRODUCT"):
        found = {}
        for suffix in ("etc/build.prop", "build.prop"):
            path = f"{partition}/{suffix}"
            if path in names:
                values = properties(small(archive, path), keys)
                require(not found.keys() & values.keys(), "Duplicate display properties")
                found.update(values)
        require(found == DISPLAY_PROPERTIES.get(partition, {}), f"Wrong {partition} display properties")


LINEAGE_HEALTH_SOONG = (
    "$(call soong_config_set,lineage_health,charging_control_charging_path,/sys/class/power_supply/battery/charging_enabled)",
    "$(call soong_config_set,lineage_health,charging_control_charging_enabled,1)",
    "$(call soong_config_set,lineage_health,charging_control_charging_disabled,0)",
    "$(call soong_config_set_bool,lineage_health,charging_control_supports_bypass,true)",
    "$(call soong_config_set_bool,lineage_health,charging_control_supports_toggle,true)",
    "$(call soong_config_set_bool,lineage_health,charging_control_supports_deadline,false)",
    "$(call soong_config_set_bool,lineage_health,charging_control_supports_limit,false)",
    "$(call soong_config_set,lineage_health,fast_charge_node,/sys/class/power_supply/battery/fast_charge_mode)",
    "$(call soong_config_set,lineage_health,fast_charge_value_none,0)",
    "$(call soong_config_set,lineage_health,fast_charge_value_fast_charge,1)",
    "$(call soong_config_set,lineage_health,fast_charge_value_super_fast_charge,2)",
)
LINEAGE_HEALTH_RC = tuple(
    f"{command} {target} {path}"
    for path in ("/sys/class/power_supply/battery/charging_enabled",
                 "/sys/class/power_supply/battery/fast_charge_mode")
    for target, command in (("system system", "chown"), ("0664", "chmod")))
LINEAGE_HEALTH_SEPOLICY = (
    "allow hal_lineage_health_default vendor_sysfs_battery_supply:dir search;",
    "allow hal_lineage_health_default vendor_j706f_sysfs_charging:file rw_file_perms;",
)
FAST_CHARGE_GENFS = (
    "genfscon sysfs /devices/platform/soc/c440000.qcom,spmi/spmi-0/spmi0-00/"
    "c440000.qcom,spmi:qcom,pm6150@0:qcom,qpnp-smb5/power_supply/battery/"
    "fast_charge_mode u:object_r:vendor_j706f_sysfs_charging:s0"
)


def check_lineage_health_config(tree=None):
    tree = Path(__file__).resolve().parents[2] if tree is None else tree
    power = tree / "configs/power"
    makefile = (power / "power.mk").read_text()
    require("vendor.lineage.health-service.default" in makefile.split(),
            "Missing Lineage charging control package")
    lines = {line.strip() for line in makefile.splitlines()}
    for call in LINEAGE_HEALTH_SOONG:
        require(call in lines, "Missing Lineage Health charging control Soong config")
    rc = {line.strip() for line in (power / "init.j706f.power.rc").read_text().splitlines()}
    for command in LINEAGE_HEALTH_RC:
        require(command in rc, "Missing Lineage Health charging control permissions")
    policy = tree / "sepolicy/vendor"
    lines = {line.strip() for line in (policy / "genfs_contexts").read_text().splitlines()}
    require(FAST_CHARGE_GENFS in lines, "Missing Lineage Health fast charge label")
    rules = {line.strip() for path in policy.glob("*.te") for line in path.read_text().splitlines()}
    for rule in LINEAGE_HEALTH_SEPOLICY:
        require(rule in rules, "Missing Lineage Health sepolicy rule")
    return {"soong_configs": len(LINEAGE_HEALTH_SOONG), "rc_commands": len(LINEAGE_HEALTH_RC),
            "sepolicy_rules": len(LINEAGE_HEALTH_SEPOLICY)}


def target_metadata(archive, names):
    exact(small(archive, "META/ab_partitions.txt").decode().splitlines(),
          CAPACITY, "Unexpected target-files A/B partition list")
    config = "META/postinstall_config.txt"
    require(config in names and properties(small(archive, config)) == POSTINSTALL,
            "Unexpected Lineage A/B postinstall configuration")
    for path in UPDATER_FILES:
        require(path in names and archive.getinfo(path).file_size > 0 and
                not stat.S_ISLNK(archive.getinfo(path).external_attr >> 16),
                "Missing Lineage A/B component: " + path)
    required = {"ab_update": "true", "avb_enable": "true", "vintf_enforce": "true",
                "use_dynamic_partitions": "true",
                "super_partition_size": "12884901888", "super_partition_groups": GROUP,
                f"super_{GROUP}_group_size": str(GROUP_SIZE)}
    misc = properties(small(archive, "META/misc_info.txt"),
                      set(required) | {"build_type", "ota_override_device", "virtual_ab", "dynamic_partition_list"})
    require(all(misc.get(k) == v for k, v in required.items()) and
            misc.get("build_type") in ("userdebug", "user") and misc.get("virtual_ab", "false") == "false" and
            misc.get("ota_override_device", DEVICE) == DEVICE, "Wrong product layout")
    exact(misc.get("dynamic_partition_list", "").split(), LOGICAL, "Wrong logical partitions")

    def build_props(partition, keys):
        for suffix in ("etc/build.prop", "build.prop"):
            path = f"{partition}/{suffix}"
            if path in names:
                return properties(small(archive, path), keys)
        raise InvalidPackage("Missing build properties")

    for part in ("product", "vendor"):
        fields = {f"ro.product.{part}.device": DEVICE, f"ro.product.{part}.model": MODEL}
        if part == "vendor":
            fields["ro.vendor.build.security_patch"] = "2023-08-05"
            fields.update({"dalvik.vm.heapgrowthlimit": "256m", "dalvik.vm.heapsize": "512m"})
        require(build_props(part.upper(), fields) == fields, "Wrong device, model, ROW vendor SPL or ART heap")
    # Lineage Health adds IChargingControl limit/bypass and IFastCharge on the
    # PM6150 SMB5 nodes; both it and QTI Health must be in the package.
    for path, suffix in (("bin/hw", ""), ("etc/init", ".rc"), ("etc/vintf/manifest", ".xml")):
        require(f"VENDOR/{path}/android.hardware.health-service.qti{suffix}" in names,
                "Missing QTI Health service")
        require(f"VENDOR/{path}/vendor.lineage.health-service.default{suffix}" in names,
                "Missing Lineage charging control service")
    check_lineage_health_config()
    keys = {"ro.build.type", "ro.build.version.sdk", "ro.build.version.incremental",
            "ro.build.version.security_patch", "ro.build.date.utc"}
    system = build_props("SYSTEM", keys)
    require(system.keys() == keys and all(system.values()) and
            system["ro.build.version.sdk"] == "37", "Expected Android 17")
    check_display_properties(archive, names)
    require(system["ro.build.type"] == misc["build_type"], "Mismatched build type")
    return system


def sibling(name):
    # The verifier runs with -I, so resolve helpers next to this file.
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def boot_control_pins(archive):
    """Bind the ZIP Boot Control checks to the files actually shipped in vendor.img."""
    boot = sibling("boot")
    try:
        return boot.check_target_vendor(archive)
    except boot.Invalid as error:
        raise InvalidPackage("Invalid target-files Boot Control inputs") from error


def check_vintf(path, tools, top, target_hash):
    """Require a real kernel-aware compatibility check of this exact archive."""
    vintf = sibling("vintf")
    try:
        result = vintf.check_target(tools, path, fcm_root=top / vintf.FCM_DIR)
    except vintf.InputError as error:
        raise InvalidPackage("Invalid target-files VINTF inputs") from error
    require(result["compatible"] is True and result["sha256"] == target_hash and
            result["kernel_release"] == sibling("boot").RELEASE,
            "Target-files VINTF verification failed")
    return result


def dtbo_metadata(path, av, partitions, dt):
    """Validate one ROW leaf, then mask only its verified salt and digest."""
    data = path.read_bytes()
    require(len(data) == CAPACITY["dtbo"], "Incorrect DTBO capacity")
    length = struct.unpack_from(">I", data, 4)[0]
    table = data[:length]
    dt.entries(table)
    layout = dt.packaged_dtbo(data, table)
    start = layout["vbmeta_offset"]
    end = start + layout["vbmeta_size"]
    require(not data[length:start].strip(b"\0") and not data[end:-64].strip(b"\0"),
            "Nonzero DTBO padding")
    with partitions.opened_image(path) as image:
        parsed = partitions.metadata(av, path, image)
        info = partitions.inspect_image(av, path, image, {}, parsed=parsed)
        footer, header, descriptors, _ = parsed
    require(footer.original_image_size == length and header.authentication_data_block_size == 0,
            "Invalid DTBO authentication layout")
    hashes = [d for d in descriptors if isinstance(d, av.AvbHashDescriptor)]
    require(len(hashes) == 1 and all(isinstance(d, (av.AvbHashDescriptor, av.AvbPropertyDescriptor))
                                    for d in descriptors), "Unexpected DTBO descriptors")
    desc = hashes[0]
    require(len(desc.salt) in (32, 64) and len(desc.digest) == 32 and
            hashlib.sha256(desc.salt + table).digest() == desc.digest, "Invalid DTBO digest")
    # Releasetools can replace a 64-byte salt with 32 bytes. This also
    # shifts the end of the descriptor list and both empty key offsets.
    encoded = b"".join(d.encode() for d in descriptors)
    require(header.descriptors_offset == header.hash_size == header.signature_size ==
            header.public_key_metadata_size == header.hash_offset == header.signature_offset == 0
            and header.public_key_offset == header.public_key_metadata_offset ==
            header.descriptors_size == len(encoded)
            and header.auxiliary_data_block_size == (len(encoded) + 63) // 64 * 64
            and data[start:end] == header.encode() + encoded.ljust(header.auxiliary_data_block_size, b"\0"),
            "Invalid DTBO descriptors or padding")
    desc.salt = desc.digest = bytes(32)
    encoded = b"".join(d.encode() for d in descriptors)
    header.descriptors_size = header.public_key_offset = header.public_key_metadata_offset = len(encoded)
    # The original sizes were checked above. Recompute the derived lengths
    # if the new salt crosses a 64-byte auxiliary block boundary.
    header.auxiliary_data_block_size = (len(encoded) + 63) // 64 * 64
    footer.vbmeta_size = header.SIZE + header.auxiliary_data_block_size
    return table, header.encode() + encoded, footer.encode(), info


def check_dtbo_alias(primary, other, avbtool, partition_report):
    """Only IMAGES is a signed-chain target. Never substitute the prebuilt."""
    partitions, dt = sibling("partitions"), sibling("dt")
    try:
        av = partitions.load_avbtool(avbtool)
        first = dtbo_metadata(primary, av, partitions, dt)
        second = dtbo_metadata(other, av, partitions, dt)
    except (ValueError, LookupError, struct.error) as exc:
        raise InvalidPackage("Invalid DTBO pair") from exc
    require(first[:3] == second[:3], "Conflicting dtbo images")
    report = json.loads(partition_report.read_bytes())
    info = first[3]
    leaf = report["images"]["dtbo"]
    require(report["scope"] == "avb-and-super" and report["verified_chain"] is True
            and report["avbtool_sha256"] == sha256(avbtool)
            and leaf.get("expanded_sha256", leaf["sha256"]) == info["sha256"]
            and report["images"]["vbmeta"]["descriptors"]["dtbo"] == info["descriptors"]["dtbo"],
            "DTBO differs from signed chain")
    return {"prebuilt_sha256": second[3]["sha256"], "table_sha256": hashlib.sha256(first[0]).hexdigest(),
            "table_bytes": len(first[0]), "difference": "avb-salt-and-digest"}


def target_images(archive, names, tools, *, avbtool=None, partition_report=None, runtime_files=None):
    images = {}
    partitions = sibling("partitions")
    for part, limit in sorted(CAPACITY.items()):
        paths = [f"{prefix}/{part}.img" for prefix in ("IMAGES", "PREBUILT_IMAGES", "RADIO")]
        candidates = [path for path in paths if path in names]
        require(candidates and (part != "dtbo" or candidates[0] == paths[0]), f"Missing {part} image")
        input_info = archive.getinfo(candidates[0])
        require(0 < input_info.file_size <= limit + 64 * CHUNK
                and not stat.S_ISLNK(input_info.external_attr >> 16), f"Invalid {part} image")
        with tempfile.TemporaryDirectory() as tmp:
            packed = Path(tmp) / (part + ".img")
            with archive.open(input_info) as src, packed.open("xb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
            def expand(source):
                dest = source.with_name("raw") / source.name
                dest.parent.mkdir()
                try:
                    return partitions.expand_image(source, dest, limit, tools / "simg2img")
                except partitions.Invalid as error:
                    raise InvalidPackage(f"Invalid sparse {part} image") from error

            raw = expand(packed)
            size = raw.stat().st_size
            require(0 < size <= limit and size % 4096 == 0, f"Invalid expanded {part} size")
            packed_hash = sha256(packed)
            alias_check = None
            for alias in candidates[1:]:
                entry = archive.getinfo(alias)
                require(0 < entry.file_size <= limit + 64 * CHUNK and not stat.S_ISLNK(entry.external_attr >> 16),
                        f"Conflicting {part} images")
                with archive.open(alias) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == packed_hash:
                        continue
                require(part == "dtbo" and candidates == paths[:2] and
                        size == limit and avbtool and partition_report,
                        f"Conflicting {part} images")
                other = packed.parent / "prebuilt" / "dtbo.img"
                other.parent.mkdir()
                with archive.open(alias) as stream, other.open("xb") as dst:
                    shutil.copyfileobj(stream, dst, CHUNK)
                other = expand(other)
                require(other.stat().st_size == limit, "Conflicting dtbo images")
                alias_check = check_dtbo_alias(raw, other, avbtool, partition_report)
            if part == "vendor" and runtime_files is not None:
                check_vendor_runtime(raw, tools, runtime_files)
            images[part] = {"bytes": size, "sha256": sha256(raw) if raw != packed else packed_hash,
                            "archive_sha256": packed_hash}
            if alias_check:
                images[part]["alias_check"] = alias_check
    require(sum(images[p]["bytes"] for p in LOGICAL) <= GROUP_SIZE, "Oversize dynamic group")
    return images


def run(command):
    # Keep tool diagnostics and paths out of the receipt. Avoid disabling the
    # assertions in Android's Python signature checker via an inherited flag.
    env = os.environ.copy()
    env.pop("PYTHONOPTIMIZE", None)
    env["PATH"] = str(command[0].parent) + os.pathsep + env["PATH"]
    result = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    require(result.returncode == 0, "Android host tool failed")
    return result.stdout


def schemas(top, tools):
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

    with tempfile.TemporaryDirectory() as tmp:
        descriptor = Path(tmp) / "schemas.pb"
        run([tools / "aprotoc", f"--proto_path={top}", f"--descriptor_set_out={descriptor}",
             "build/make/tools/releasetools/ota_metadata.proto",
             "system/update_engine/update_metadata.proto"])
        pool = descriptor_pool.DescriptorPool()
        for file in descriptor_pb2.FileDescriptorSet.FromString(descriptor.read_bytes()).file:
            pool.Add(file)
    return [message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
            for name in ("build.tools.releasetools.OtaMetadata",
                         "chromeos_update_engine.DeltaArchiveManifest")]


def ota_metadata(legacy, proto, system):
    pre, post = proto.precondition, proto.postcondition
    require(proto.type == proto.AB and not any((proto.wipe, proto.downgrade,
            proto.spl_downgrade, proto.retrofit_dynamic_partitions, pre.build,
            pre.build_incremental, pre.partition_state)), "Expected a full non-wiping A/B OTA")
    require(list(pre.device) == list(post.device) == [DEVICE] and len(post.build) == 1 and
            re.fullmatch(r"[^/| ]+/[^/| ]+/J706F:17/[^| ]+", post.build[0]),
            "Wrong OTA build or device")
    require(post.sdk_level == system["ro.build.version.sdk"] and
            post.build_incremental == system["ro.build.version.incremental"] and
            post.security_patch_level == system["ro.build.version.security_patch"] and
            str(post.timestamp) == system["ro.build.date.utc"], "OTA and target build differ")
    expected = {"ota-type": "AB", "pre-device": DEVICE, "ota-required-cache": "0",
                "post-build": post.build[0], "post-build-incremental": post.build_incremental,
                "post-security-patch-level": post.security_patch_level,
                "post-timestamp": str(post.timestamp), "post-sdk-level": post.sdk_level}
    exact(proto.property_files, {"ota-property-files", "ota-streaming-property-files"},
          "Wrong streaming metadata")
    expected.update({k: v.strip() for k, v in proto.property_files.items()})
    require(legacy == expected and proto.required_cache == 0, "Conflicting OTA metadata")


def stored_location(archive, name):
    info = archive.getinfo(name)
    require(info.compress_type == zipfile.ZIP_STORED and info.file_size == info.compress_size,
            "OTA streaming entry is compressed")
    archive.fp.seek(info.header_offset)
    header = archive.fp.read(30)
    require(header.startswith(b"PK\x03\x04"), "Bad ZIP local header")
    path_size, extra_size = struct.unpack_from("<HH", header, 26)
    require(archive.fp.read(path_size) == name.encode(), "Wrong local entry name")
    return info.header_offset + 30 + path_size + extra_size, info.file_size


def verify_signatures(tools, certificate, package):
    require(certificate.is_file() and not certificate.is_symlink() and
            certificate.name.endswith(".x509.pem"),
            "Expected a trusted public OTA certificate")
    command = [tools / "check_ota_package_signature", certificate, package]
    out = run(command)
    require(b"Whole package signature VERIFIED" in out and b"Payload signatures VERIFIED" in out,
            "Missing signature verification result")


def certificate_fingerprint(certificate):
    # Ask OpenSSL for the DER certificate digest only.
    openssl = shutil.which("openssl")
    require(openssl is not None, "OpenSSL not found")
    result = run([Path(openssl), "x509", "-in", certificate, "-noout", "-sha256", "-fingerprint"])
    digest = result.strip().partition(b"=")[2].replace(b":", b"").lower()
    require(re.fullmatch(b"[a-f0-9]{64}", digest), "Bad certificate fingerprint")
    return digest.decode()


def parse_payload(archive, cls):
    with archive.open(PAYLOAD) as payload:
        header = payload.read(HEADER.size)
        magic, version, length, siglen = HEADER.unpack(header)
        require(magic == b"CrAU" and version == 2 and 0 < length <= 64 * CHUNK and siglen,
                "Expected a signed v2 payload")
        metadata = header + payload.read(length)
        require(len(metadata) == HEADER.size + length, "Truncated manifest")
        digest = hashlib.sha256(metadata)
        props = {"METADATA_SIZE": str(len(metadata)),
                 "METADATA_HASH": base64.b64encode(digest.digest()).decode()}
        for data in iter(lambda: payload.read(CHUNK), b""):
            digest.update(data)
    size = archive.getinfo(PAYLOAD).file_size
    props.update(FILE_SIZE=str(size), FILE_HASH=base64.b64encode(digest.digest()).decode())
    require(properties(small(archive, PROPERTIES)) == props, "Payload properties mismatch")
    manifest = cls.FromString(metadata[HEADER.size:])
    begin = len(metadata) + siglen
    require(manifest.IsInitialized() and manifest.signatures_size > 0 and
            begin + manifest.signatures_offset + manifest.signatures_size == size,
            "Invalid payload signature boundaries")
    return manifest, begin, digest.hexdigest()


def verify_manifest(manifest, images):
    require(manifest.block_size == 4096 and manifest.minor_version == 0 and
            not manifest.partial_update, "Unsupported payload format")
    exact((p.partition_name for p in manifest.partitions), CAPACITY,
          "Payload targets unapproved or incomplete partition set")
    dynamic = manifest.dynamic_partition_metadata
    require(not dynamic.snapshot_enabled and not dynamic.vabc_enabled and
            len(dynamic.groups) == 1 and dynamic.groups[0].name == GROUP and
            dynamic.groups[0].size == GROUP_SIZE, "Wrong dynamic partition group")
    exact(dynamic.groups[0].partition_names, LOGICAL, "Unexpected dynamic partition")
    for entry in manifest.partitions:
        target = images[entry.partition_name]
        if entry.partition_name == "system":
            require(entry.run_postinstall and entry.postinstall_optional and
                    entry.postinstall_path == POSTINSTALL["POSTINSTALL_PATH_system"] and
                    entry.filesystem_type == POSTINSTALL["FILESYSTEM_TYPE_system"],
                    "Incorrect system postinstall in payload")
        else:
            require(not entry.run_postinstall and not entry.postinstall_path,
                    "Unexpected postinstall outside system")
        info = entry.new_partition_info
        require(not entry.HasField("old_partition_info") and entry.operations and
                info.size == target["bytes"] and info.hash.hex() == target["sha256"],
                "Payload partition differs from target-files")


def verify_offsets(archive, names, legacy, metadata_extent):
    fields = [PAYLOAD, PROPERTIES, METADATA, METADATA + ".pb"]
    fields.extend(p for p in ("apex_info.pb", "care_map.pb", "care_map.txt", "compatibility.zip")
                  if p in names)
    expected = {Path(p).name: stored_location(archive, p) for p in fields}
    for key in ("ota-streaming-property-files", "ota-property-files"):
        if key == "ota-property-files":
            expected["payload_metadata.bin"] = expected[PAYLOAD][0], metadata_extent
        exact(legacy[key].split(","), {f"{n}:{o}:{s}" for n, (o, s) in expected.items()},
              "Incorrect OTA streaming offsets")


def reconstruct(tools, package, offset, images):
    with tempfile.TemporaryDirectory() as tmp:
        run([tools / "ota_extractor", f"--payload={package}", f"--payload_offset={offset}",
             f"--output_dir={tmp}", "--single_thread"])
        root = Path(tmp)
        exact((p.name for p in root.iterdir()), {p + ".img" for p in images},
              "Unexpected reconstructed image set")
        for part, info in images.items():
            image = root / f"{part}.img"
            require(image.stat().st_size == info["bytes"] and sha256(image) == info["sha256"],
                    "Reconstructed image hash mismatch")


def crosscheck_reports(images, boot_file, partition_file, system, target_hash, avbtool):
    """Bind candidate bytes to the complete D5 boot and AVB/LP reports."""
    hashes = {"boot": sha256(boot_file), "partitions": sha256(partition_file)}
    boot = json.loads(boot_file.read_bytes())
    partitions = json.loads(partition_file.read_bytes())
    require(boot.get("scope") == "target-files" and boot.get("variant") == system["ro.build.type"] and
            boot.get("target_files_sha256") == partitions.get("target_files_sha256") == target_hash,
            "Generate boot and AVB reports from the final target-files ZIP")
    require(partitions.get("avbtool_sha256") == sha256(avbtool), "AVB report uses a different avbtool")
    policy = sibling("partitions")
    lp = partitions.get("lp") or {}
    require(partitions["scope"] == "avb-and-super" and partitions["verified_chain"] is True and
            lp.get("expanded_bytes") == policy.SUPER and lp.get("metadata_copies") == 2 * policy.SLOTS and
            lp.get("group_budget_bytes") == GROUP_SIZE and
            lp.get("per_slot_image_bytes") == sum(images[name]["bytes"] for name in LOGICAL) and
            partitions["images"].keys() == CAPACITY.keys(), "Incomplete partition verification")
    controls = boot.get("boot_control", {})
    require(controls.get("sg_markers_verified") is True and controls.get("init_services_verified") is True
            and boot.get("kernel_release") == sibling("boot").RELEASE, "Incomplete boot verification")
    patch = system["ro.build.version.security_patch"]
    root, child = partitions["images"]["vbmeta"], partitions["images"]["vbmeta_system"]
    for name, report in partitions["images"].items():
        flags = report.get("flags")
        require(type(flags) is int and flags == policy.header_flags(name),
                name + " unexpected AVB header flags")
    try:
        policy.check_distinct_keys(root.get("public_key_sha256"), child.get("public_key_sha256"))
    except policy.Invalid as exc:
        raise InvalidPackage(str(exc)) from exc
    require(root["rollback_index"] == 0 and child["rollback_index"] == policy.ROW_SYSTEM_INDEX,
            "Unexpected AVB rollback index")
    for name in ("boot", "recovery"):
        require(boot[name]["os_version"] == [17, 0, 0] and
                boot[name]["patch_month"] == patch[:7],
                "Boot metadata differs from Android 17 platform SPL")
    for name, target in images.items():
        image = partitions["images"][name]
        require(image["sha256"] == target["archive_sha256"] and
                image.get("expanded_sha256", image["sha256"]) == target["sha256"] and
                image["expanded_bytes"] == target["bytes"],
                "AVB/LP report differs from target-files")
        if name in {"boot", "recovery", "dtbo"}:
            require(boot[name]["sha256"] == target["sha256"] and boot[name]["bytes"] == target["bytes"],
                    "Boot report differs from target-files")
    return hashes


def verify_ota(package, certificate, tools, top, images, system):
    ota_hash = sha256(package)
    checksum = package.with_name(package.name + ".sha256sum")
    if checksum.exists():
        require(checksum.read_text().split() == [ota_hash, package.name], "Wrong bacon checksum")
    with zipfile.ZipFile(package) as archive:
        names = unique_entries(archive)
        require(not any(p.startswith(("secondary/", "J706F/")) or p.endswith(("/update-binary", "/updater-script"))
                        for p in names), "Unexpected extra installer")
        offset, _ = stored_location(archive, PAYLOAD)
        verify_signatures(tools, certificate, package)
        ota_class, manifest_class = schemas(top, tools)
        legacy = properties(small(archive, METADATA))
        proto = ota_class.FromString(small(archive, METADATA + ".pb"))
        ota_metadata(legacy, proto, system)
        manifest, extent, payload_hash = parse_payload(archive, manifest_class)
        verify_offsets(archive, names, legacy, extent)
        verify_manifest(manifest, images)
        reconstruct(tools, package, offset, images)
    require(sha256(package) == ota_hash, "OTA changed during verification")
    return {"sha256": ota_hash, "bacon_checksum_checked": checksum.exists(),
            "certificate_sha256": certificate_fingerprint(certificate), "zip_signature_verified": True,
            "payload_and_metadata_signatures_verified": True,
            "pre_device": DEVICE, "type": "AB", "payload_sha256": payload_hash,
            "verified_partitions": sorted(images), "reconstructed_images_verified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-files", type=Path, required=True)
    parser.add_argument("--ota", type=Path)
    parser.add_argument("--certificate", type=Path, help="independently trusted public *.x509.pem")
    parser.add_argument("--host-bin", type=Path, default=Path("out/host/linux-x86/bin"))
    parser.add_argument("--top", type=Path, default=Path("."))
    parser.add_argument("--boot-report", type=Path, help="JSON produced by boot.py")
    parser.add_argument("--partition-report", type=Path, help="full JSON produced by partitions.py")
    args = parser.parse_args()
    if bool(args.ota) != bool(args.certificate):
        parser.error("Pass --ota and --certificate together")
    if bool(args.boot_report) != bool(args.partition_report):
        parser.error("Pass --boot-report and --partition-report together")
    if args.ota and not args.partition_report:
        parser.error("--ota requires --boot-report and --partition-report")
    tools = args.host_bin.resolve()
    avbtool = args.top / "external/avb/avbtool.py"
    target_hash = sha256(args.target_files)
    with zipfile.ZipFile(args.target_files) as archive:
        names = unique_entries(archive)
        system = target_metadata(archive, names)
        vintf = check_vintf(args.target_files, tools, args.top, target_hash)
        checked_files = check_runtime_files(archive, names)
        dolby_files = dolby_pins(archive, names)
        charge_files = charge_policy_pins(archive, names)
        boot_files = boot_control_pins(archive)
        images = target_images(archive, names, tools,
                               avbtool=avbtool,
                               partition_report=args.partition_report,
                               runtime_files=checked_files | boot_files | dolby_files | charge_files)
    summary = {"device": DEVICE, "model": MODEL, "target_files_sha256": target_hash,
               "vintf": vintf, "images": images, "scope": "target-files-only", "ota": None,
               "matched_report_hashes": None, "row_runtime_files_verified": len(checked_files),
               "dolby_files_verified": len(dolby_files),
               "charge_policy_files_verified": len(charge_files),
               "boot_control_files_verified": len(boot_files)}
    if system["ro.build.type"] == "user":
        require(args.boot_report and args.partition_report, "Release verification requires both reports")
    if args.boot_report:
        summary["matched_report_hashes"] = crosscheck_reports(
            images, args.boot_report, args.partition_report, system, target_hash, avbtool)
    if args.ota:
        summary["ota"] = verify_ota(args.ota, args.certificate, tools, args.top.resolve(), images, system)
        summary["scope"] = "target-files-and-full-ota"
    require(sha256(args.target_files) == target_hash, "Target files changed during verification")
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except InvalidPackage as error:
        sys.exit(str(error))
    except Exception as error:
        # Do not include machine-specific paths or metadata in build logs.
        sys.exit(f"Package inspection failed ({type(error).__name__})")
