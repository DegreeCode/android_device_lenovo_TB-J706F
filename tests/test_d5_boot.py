# SPDX-License-Identifier: Apache-2.0
"""Small synthetic boot fixtures. They are neither flashable nor signed."""

import gzip
import importlib.util
import io
import json
import lzma
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("boot_check", ROOT / "tools/d5/boot.py")
boot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(boot)

FDT = struct.pack(">II", 0xD00DFEED, 48) + bytes(40)
BASE = FDT * 15
TABLE = (struct.pack(">8I", 0xD7B7AB1E, 1056 + 32 * 48, 32, 32, 32, 32, 4096, 0)
         + b"".join(struct.pack(">8I", 48, 1056 + i * 48, 0, 0, 0, 0, 0, 0) for i in range(32))
         + b"".join(FDT[:-1] + bytes([i]) for i in range(32)))
KERNEL_RAW = (bytes(56) + b"ARM\x64" + bytes(4)
              + b"Linux version 4.14.357-revanta.2026.12.30 (builder@j706f.local) "
                b"(Android (7284624, based on r416183b) clang version 12.0.5, "
                b"LLD 12.0.5) #1 SMP PREEMPT\n")
KERNEL = gzip.compress(KERNEL_RAW, mtime=0)
PROPS = (b"ro.build.user=builder\nro.build.host=builder\nro.product.vendor.device=J706F\n"
         b"ro.product.vendor.model=Lenovo TB-J706F\nro.build.version.sdk=37\n"
         b"ro.build.type=userdebug\nro.build.ab_update=true\n")
ELF = b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\0"
SG_HAL = ELF + b"UFS query ioctl failed"
VENDOR_HAL = "VENDOR/bin/hw/android.hardware.boot-service.qti"
INIT_QCOM = (ROOT / "rootdir/etc/init.qcom.rc").read_bytes()


def pad(data, unit=4096):
    return data + bytes(-len(data) % unit)


def entry(name, data=b"", mode=stat.S_IFREG | 0o644):
    fields = (1, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0)
    hdr = b"070701" + b"".join(b"%08x" % x for x in fields)
    return pad(hdr + name + b"\0", 4) + pad(data, 4)


TRAILER = entry(b"TRAILER!!!", mode=0)
BOOT_AIDL = b"    interface aidl android.hardware.boot.IBootControl/default\n"
BOOT_SERVICE = (b"service vendor.boot-qti /vendor/bin/hw/android.hardware.boot-service.qti\n"
                b"    class early_hal\n    user root\n    group root\n")
RECOVERY_SERVICE = (BOOT_SERVICE.replace(b"/vendor/", b"/system/").replace(b"qti\n", b"qti.recovery\n")
                    + b"    seclabel u:r:hal_bootctl_default:s0\n" + BOOT_AIDL)


def ramdisk(recovery=False, extra=b"", props=PROPS, bad_mount=False, hal=SG_HAL, rc=None):
    name = "recovery.fstab" if recovery else "fstab.qcom"
    mounts = (ROOT / "rootdir/etc" / name).read_bytes()
    if bad_mount:
        mounts = mounts.replace(b"slotselect", b"defaults")
    if recovery:
        if rc is None:
            rc = (ROOT / "rootdir/etc/init.recovery.qcom.rc").read_bytes()
        items = (entry(b"init", b"/system/bin/init", stat.S_IFLNK | 0o777)
                 + entry(b"system/bin/init", ELF, 0o100755)
                 + entry(b"system/bin/recovery", ELF, 0o100755)
                 + entry(b"init.recovery.qcom.rc", rc)
                 + entry(b"system/etc/init/hw/init.rc", b"import /init.recovery.${ro.hardware}.rc\n")
                 + entry(b"system/bin/hw/android.hardware.boot-service.qti.recovery", hal, 0o100755)
                 + entry(b"system/etc/init/android.hardware.boot-service.qti.recovery.rc", RECOVERY_SERVICE)
                 + entry(b"system/etc/recovery.fstab", mounts) + entry(b"prop.default", props))
    else:
        directory = entry(b"dev", mode=stat.S_IFDIR | 0o755)
        items = (directory + entry(b"dev/null", mode=stat.S_IFCHR | 0o600) + directory
                 + entry(b"init", ELF, 0o100750) + entry(b"fstab.qcom", mounts)
                 + entry(b"fstab.default", mounts))
    return lzma.compress(items + extra + TRAILER, check=lzma.CHECK_CRC32, preset=0)


def v2(recovery=False, cmdline=None, overlay=TABLE, kernel=KERNEL):
    rd = ramdisk(recovery)
    if not recovery:
        overlay = b""
    header = bytearray(4096)
    struct.pack_into("<8s10I", header, 0, b"ANDROID!", len(kernel), 0x8000, len(rd),
                     0x1000000, 0, 0, 0x100, 4096, 2, (17 << 25) | (26 << 4) | 6)
    cmd = (cmdline or (boot.ROW_ARGS + " " + boot.UFS_ARG)).encode()
    header[64:64 + len(cmd)] = cmd
    dtbo_pos = 4096 + len(pad(kernel)) + len(pad(rd)) if overlay else 0
    struct.pack_into("<IQIIQ", header, 1632, len(overlay), dtbo_pos, 1660, len(BASE), 0x1F00000)
    return bytes(header) + pad(kernel) + pad(rd) + pad(overlay) + pad(BASE)


def footer(raw):
    metadata = b"AVB0" + bytes(252)
    end = struct.pack(">4sIIQQQ28x", b"AVBf", 1, 0, len(raw), len(pad(raw)), len(metadata))
    return pad(raw) + pad(metadata) + bytes(4096 - 64) + end


def fixture(root):
    files = {"boot.img": footer(v2()), "recovery.img": footer(v2(True)),
             "dtbo.img": footer(TABLE), "kernel": KERNEL, "dtb.img": BASE}
    for name, data in files.items():
        (root / name).write_bytes(data)


def target_archive(path, hal=SG_HAL, rc=None, init_qcom=None, duplicate_hal=False):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(path, "w") as z:
            if hal is not None:
                z.writestr(VENDOR_HAL, hal)
                if duplicate_hal:
                    z.writestr(VENDOR_HAL, hal)
            z.writestr("VENDOR/etc/init/android.hardware.boot-service.qti.rc",
                       BOOT_SERVICE + BOOT_AIDL if rc is None else rc)
            z.writestr("VENDOR/etc/init/hw/init.qcom.rc",
                       INIT_QCOM if init_qcom is None else init_qcom)
            for part, data in (("boot", v2()), ("recovery", v2(True)), ("dtbo", TABLE)):
                z.writestr("IMAGES/" + part + ".img", footer(data))


def product_vendor(root, hal=SG_HAL, rc=None, init_qcom=None):
    files = {
        "vendor/bin/hw/android.hardware.boot-service.qti": hal,
        "vendor/etc/init/android.hardware.boot-service.qti.rc":
            BOOT_SERVICE + BOOT_AIDL if rc is None else rc,
        "vendor/etc/init/hw/init.qcom.rc": INIT_QCOM if init_qcom is None else init_qcom,
    }
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


class BootChecks(unittest.TestCase):
    def unpack_side_effect(self, command, **kwargs):
        path = Path(command[command.index("--boot_img") + 1])
        out = Path(command[command.index("--out") + 1])
        raw, _ = boot.avb_payload(path.read_bytes(), path.stem)
        _, parts = boot.parse_header(raw, path.stem == "recovery")
        for label, (offset, size) in parts.items():
            (out / label).write_bytes(raw[offset:offset + size])
        return subprocess.CompletedProcess(command, 0)

    def inspect_product(self, root):
        with patch.object(boot.subprocess, "run", side_effect=self.unpack_side_effect):
            return boot.inspect(root, root / "kernel", root / "dtb.img", "unpack", None)

    def run_main(self, args):
        with patch.object(sys, "argv", ["boot.py"] + args):
            with patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
                boot.main()

    def product_files(self, root, kernel, boot_kernel=None, recovery_kernel=None):
        files = {
            "boot.img": footer(v2(False, kernel=boot_kernel or kernel)),
            "recovery.img": footer(v2(True, kernel=recovery_kernel or kernel)),
            "dtbo.img": footer(TABLE), "kernel": kernel, "dtb.img": BASE,
        }
        for name, data in files.items():
            (root / name).write_bytes(data)

    def test_target_files_selects_only_named_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            target = folder / "package.zip"
            with zipfile.ZipFile(target, "w") as z:
                z.writestr("../private", b"ignored")
                for part in ("boot", "recovery", "dtbo"):
                    z.writestr("IMAGES/" + part + ".img", part.encode())
            out = folder / "images"
            out.mkdir()
            with zipfile.ZipFile(target) as z:
                boot.unpack_target(z, out)
            self.assertEqual({p.name for p in out.iterdir()}, {"boot.img", "recovery.img", "dtbo.img"})
            self.assertFalse((folder / "private").exists())
            with zipfile.ZipFile(target, "w") as z:
                z.writestr("OTHER/boot.img", b"unrelated")
            with zipfile.ZipFile(target) as z, self.assertRaises(boot.Invalid):
                boot.unpack_target(z, out)

    def test_target_files_vendor_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            archive = folder / "target.zip"
            product = folder / "product"
            # The ZIP must stand on its own even when staging is stale.
            product_vendor(product, hal=ELF, rc=b"on init\n", init_qcom=b"wrong\n")
            (product / "kernel").write_bytes(KERNEL)
            (product / "dtb.img").write_bytes(BASE)
            report = folder / "report.json"
            args = ["--product", str(product), "--target-files", str(archive), "--json", str(report)]
            target_archive(archive)
            with patch.object(boot.subprocess, "run", side_effect=self.unpack_side_effect):
                self.run_main(args)
            data = json.loads(report.read_text())
            self.assertEqual(data["scope"], "target-files")
            self.assertEqual(data["target_files_sha256"], boot.digest(archive.read_bytes()))
            self.assertTrue(data["boot_control"]["sg_markers_verified"])
            self.assertTrue(data["boot_control"]["init_services_verified"])
            self.assertEqual(data["recovery"]["ramdisk"]["compression"], "xz-crc32")
            report.unlink()

            product_vendor(product)
            for bad in ({"hal": ELF}, {"hal": None}, {"duplicate_hal": True},
                        {"rc": b"on init\n"}, {"init_qcom": b"wrong\n"}):
                with self.subTest(vendor=bad):
                    target_archive(archive, **bad)
                    with patch.object(boot, "inspect") as inspect, self.assertRaises(SystemExit) as raised:
                        self.run_main(args)
                    self.assertEqual(raised.exception.code, 1)
                    inspect.assert_not_called()
                    self.assertFalse(report.exists())

    def test_release_variant_must_match(self):
        user = PROPS.replace(b"userdebug", b"user")
        boot.check_props(user, True, "user")
        with self.assertRaises(boot.Invalid):
            boot.check_props(PROPS, True, "user")
        with self.assertRaises(boot.Invalid):
            boot.check_props(user, True)

    def test_layout_and_footer(self):
        boot.check_dt(BASE, TABLE)
        for recovery in (True, False):
            part = "recovery" if recovery else "boot"
            raw, meta = boot.avb_payload(footer(v2(recovery)), part)
            self.assertEqual(meta["payload_bytes"], len(raw))
            info, sections = boot.parse_header(raw, recovery)
            self.assertEqual(info["os_version"], [17, 0, 0])
            self.assertEqual(sections["dtb"][1], len(BASE))
            self.assertEqual("recovery_dtbo" in sections, recovery)
            self.assertEqual(sections["kernel"], (boot.PAGE, len(KERNEL)))
            self.assertEqual(info["compressed_load_gaps"]["kernel_to_ramdisk"], 0x1000000 - 0x8000 - len(KERNEL))
            self.assertGreater(info["compressed_load_gaps"]["ramdisk_to_dtb"], 0)

    def test_reject_ramdisk_overlap(self):
        raw = v2(True)
        header = bytearray(raw[:4096])
        oversized = 0xf00000 + 1
        struct.pack_into("<I", header, 16, oversized)
        struct.pack_into("<Q", header, 1636, 8192 + boot.align(oversized))
        payload = header + pad(KERNEL) + bytes(boot.align(oversized)) + pad(TABLE) + pad(BASE)
        with self.assertRaisesRegex(boot.Invalid, "load address overlap"):
            boot.parse_header(payload, True)

    def test_kernel_load_boundary(self):
        raw = v2(False)
        _, ka, rs, ra, _, _, _, _, _, _ = struct.unpack_from("<10I", raw, 8)
        _, _, _, ds, _ = struct.unpack_from("<IQIIQ", raw, 1632)
        limit = ra - ka
        for kernel_size, valid in ((limit, True), (limit + 1, False)):
            header = bytearray(raw[:4096])
            struct.pack_into("<I", header, 8, kernel_size)
            payload = (bytes(header) + bytes(boot.align(kernel_size)) + bytes(boot.align(rs))
                       + bytes(boot.align(ds)))
            if valid:
                info, _ = boot.parse_header(payload, False)
                self.assertEqual(info["compressed_load_gaps"]["kernel_to_ramdisk"], 0)
            else:
                with self.assertRaisesRegex(boot.Invalid, "load address overlap"):
                    boot.parse_header(payload, False)

    def test_reject_unsupported_xz_check_or_extra_stream(self):
        for malformed in (lzma.compress(b"cpio", check=lzma.CHECK_CRC64, preset=0),
                          ramdisk() + ramdisk(), ramdisk()[:-4]):
            with self.assertRaises(boot.Invalid):
                boot.decompress(malformed, None)

    def test_reject_section_mutations(self):
        for offset in (0, 12, 20, 24, 28, 32, 36, 40, 48, 1644, 1652, 1660, 4096 + len(KERNEL)):
            with self.subTest(offset=offset), self.assertRaises(boot.Invalid):
                raw = bytearray(v2())
                raw[offset] ^= 1
                boot.parse_header(raw, False)

    def test_recovery_only_dtbo(self):
        with self.assertRaises(boot.Invalid):
            boot.parse_header(v2(True), False)
        with self.assertRaises(boot.Invalid):
            boot.parse_header(v2(False), True)
        raw = bytearray(v2(True))
        raw[1636] ^= 1
        with self.assertRaises(boot.Invalid):
            boot.parse_header(raw, True)

    def test_reject_dtbo_ranges_and_extra_fdt(self):
        with self.assertRaises(boot.Invalid):
            boot.check_dt(BASE + FDT, TABLE)
        for offset in (4, 16, 36, 40, 1056):
            bad = bytearray(TABLE)
            bad[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(boot.Invalid):
                boot.check_dt(BASE, bad)

    def test_reject_capacity_footer_and_padding(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "boot.img"
            path.write_bytes(b"oversized")
            with self.assertRaises(boot.Invalid):
                boot.read_image(path, 8)
        for offset in (len(TABLE), 4096, -64, -52, -44, -1):
            data = bytearray(footer(TABLE))
            data[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(boot.Invalid):
                boot.avb_payload(data, "dtbo")

    def test_cmdline_requires_unique_ufs_and_stock_args(self):
        for bad in (boot.ROW_ARGS, boot.UFS_ARG, boot.ROW_ARGS + " " + boot.UFS_ARG * 2,
                    boot.ROW_ARGS + " " + boot.UFS_ARG + " androidboot.hardware=foreign"):
            with self.assertRaises(boot.Invalid):
                boot.parse_header(v2(False, bad), False)

    def test_ramdisk_layout_and_names(self):
        service = b"system/lib64/hw/example@2.0.so"
        for recovery in (False, True):
            data = ramdisk(recovery, entry(service))
            result = boot.check_ramdisk(data, recovery, None)
            self.assertEqual(result["compression"], "xz-crc32")
            with self.assertRaises(boot.Invalid):
                boot.check_ramdisk(ramdisk(recovery, bad_mount=True), recovery, None)

    def test_boot_control_init(self):
        normal = BOOT_SERVICE + BOOT_AIDL
        boot.check_boot_service(normal, False)
        boot.check_boot_service(RECOVERY_SERVICE, True)
        for bad in (BOOT_SERVICE, normal + BOOT_AIDL, normal.replace(b"default", b"other"),
                    normal.replace(b"early_hal", b"hal"), RECOVERY_SERVICE):
            with self.subTest(rc=bad), self.assertRaises(boot.Invalid):
                boot.check_boot_service(bad, False)
        with self.assertRaises(boot.Invalid):
            boot.check_boot_service(normal, True)
        with self.assertRaisesRegex(boot.Invalid, "vendor boot sequence"):
            boot.check_vendor_init(lambda name: b"on init\n" if "/hw/" in name else normal)

    def test_recovery_boot_control(self):
        for hal in (ELF, ELF + b"could not find the ufs-bsg dev", SG_HAL + b"could not find the ufs-bsg dev"):
            with self.subTest(hal=hal), self.assertRaisesRegex(boot.Invalid, "CAF SG"):
                boot.check_ramdisk(ramdisk(True, hal=hal), True, None)
        with self.assertRaisesRegex(boot.Invalid, "bootdevice"):
            boot.check_ramdisk(ramdisk(True, rc=b"on init\n"), True, None)

    def test_reject_foreign_model_and_host(self):
        host = b"ro.build.host=builder"
        boot.check_props(PROPS.replace(host, b"ro.build.host=j706f.local"), True)
        for bad in (PROPS.replace(host, b""), PROPS.replace(host, b"ro.build.host=foreign"),
                    PROPS + b"\nro.build.host=j706f.local\n",
                    PROPS.replace(b"user=builder", b"user=j706f.local")):
            with self.assertRaises(boot.Invalid):
                boot.check_props(bad, True)
        for old in (b"J706F", b"TB-J706F", b"userdebug", b"builder"):
            with self.subTest(old=old), self.assertRaises(boot.Invalid):
                boot.check_ramdisk(ramdisk(True, props=PROPS.replace(old, b"foreign")), True, None)

    def test_reject_private_metadata(self):
        for bad in (b"j706f_rtc", b"etc/../unsafe", b"/absolute", b"init"):
            with self.assertRaises(boot.Invalid):
                boot.check_ramdisk(ramdisk(extra=entry(bad)), False, None)
        for text in (b"ro.boot.serialno=placeholder", b"ro.extra=" + b"/" + b"home" + b"/x"):
            with self.assertRaises(boot.Invalid):
                boot.check_ramdisk(ramdisk(True, props=PROPS + text), True, None)

    def test_reject_private_contents_outside_properties(self):
        markers = (b"/" + b"home/" + b"fixture/project", b"/" + b"Users/" + b"fixture",
                   b"j706f-rtc", b"j706f_rtc", b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----")
        for marker in markers:
            with self.subTest(marker=marker), self.assertRaisesRegex(boot.Invalid, "private data"):
                boot.check_ramdisk(ramdisk(extra=entry(b"etc/fixture", b"data=" + marker)), False, None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.product_files(root, gzip.compress(KERNEL_RAW + markers[0]))
            with self.assertRaisesRegex(boot.Invalid, "private data"):
                self.inspect_product(root)

    def test_reject_malformed_newc(self):
        for raw in (entry(b"a"), entry(b"a")[:-1], TRAILER + b"x", entry(b"dev") * 2 + TRAILER):
            with self.assertRaises(boot.Invalid):
                boot.cpio(raw)

    def test_inspect_accepts_recompressed_kernel_with_same_raw_image(self):
        raw = gzip.decompress(KERNEL)
        product_kernel = gzip.compress(raw, compresslevel=1, mtime=0)
        embedded = gzip.compress(raw, compresslevel=9, mtime=0)
        self.assertNotEqual(product_kernel, KERNEL)
        self.assertNotEqual(embedded, product_kernel)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.product_files(root, product_kernel, embedded, embedded)
            with self.assertRaisesRegex(boot.Invalid, "kernel or DTB mismatch"):
                self.inspect_product(root)
            self.product_files(root, product_kernel)
            report = self.inspect_product(root)
            self.assertEqual(report["kernel_release"], boot.RELEASE)
            self.assertEqual(report["boot"]["ramdisk"]["compression"], "xz-crc32")
            self.assertEqual(report["recovery"]["ramdisk"]["compression"], "xz-crc32")

    def test_inspect_rejects_changed_raw_kernel(self):
        raw = gzip.decompress(KERNEL)
        changed = gzip.compress(raw + b"X", mtime=0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.product_files(root, KERNEL, changed, changed)
            with self.assertRaisesRegex(boot.Invalid, "kernel or DTB mismatch"):
                self.inspect_product(root)

    def test_inspect_uses_unpack_output_and_checks_sizes(self):
        cases = ((lambda out: (out / "dtb").write_bytes(BASE[:-1]), "unpack_bootimg output"),
                 (lambda out: (out / "kernel").write_bytes(KERNEL[:-1] + bytes([KERNEL[-1] ^ 1])),
                  "unpack_bootimg mismatch"))
        for mutate, error in cases:
            with self.subTest(error=error), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.product_files(root, KERNEL)

                def unpack(command, **kwargs):
                    result = self.unpack_side_effect(command, **kwargs)
                    mutate(Path(command[command.index("--out") + 1]))
                    return result

                with patch.object(boot.subprocess, "run", side_effect=unpack):
                    with self.assertRaisesRegex(boot.Invalid, error):
                        boot.inspect(root, root / "kernel", root / "dtb.img", "unpack", None)

    def test_inspect_requires_hyphen_release_and_clang12(self):
        old = gzip.decompress(KERNEL).replace(b"-revanta.", b".revanta.")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.product_files(root, gzip.compress(old, mtime=0))
            with self.assertRaisesRegex(boot.Invalid, "Revanta release"):
                self.inspect_product(root)
        older = (gzip.decompress(KERNEL).replace(b"r416183b", b"r377782d")
                 .replace(b"12.0.5", b"10.0.7"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.product_files(root, gzip.compress(older, mtime=0))
            with self.assertRaisesRegex(boot.Invalid, "Clang 12"):
                self.inspect_product(root)


if __name__ == "__main__":
    unittest.main()
