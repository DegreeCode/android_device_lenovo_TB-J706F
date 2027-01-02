# SPDX-License-Identifier: Apache-2.0
"""Host-only Kconfig and module checks using small synthetic inputs."""

from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "configs/kernel"))
import verify_config as config
import verify_modules as modules


def example_module():
    """Minimal ARM64 ET_REL fixture with one export and two version entries."""
    payload = bytearray(64)
    payload[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HH", payload, 16, 1, 183)
    headers = [bytes(64)]
    names = b"\0.shstrtab\0.strtab\0.modinfo\0__versions\0.symtab\0"

    def append(name, blob, kind=1, link=0, size=0):
        headers.append(struct.pack("<IIQQQQIIQQ", names.index(name), kind, 0, 0,
                                   len(payload), len(blob), link, 0, 1, size))
        payload.extend(blob)

    strings = b"\0example_import\0__ksymtab_example_export\0"
    append(b".shstrtab", names, 3)
    append(b".strtab", strings, 3)
    append(b".modinfo", b"name=example_driver\0depends=other\0vermagic=" +
           modules.VERMAGIC.encode() + b"\0")
    append(b"__versions", struct.pack("<Q56sQ56s", 123, b"module_layout", 321, b"example_import"))
    append(b".symtab", bytes(24) + struct.pack("<IBBHQQ", 1, 16, 0, 0, 0, 0) +
           struct.pack("<IBBHQQ", strings.index(b"__ksymtab"), 0, 0, 3, 0, 0), 2, 2, 24)
    struct.pack_into("<Q", payload, 40, len(payload))
    struct.pack_into("<HHH", payload, 58, 64, len(headers), 1)
    return bytes(payload) + b"".join(headers)


class D5KernelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_bionic_scheduler_header_scope(self):
        hook = HERE / "configs/kernel/android-uapi.mk"
        makefile = (HERE / "configs/kernel/BoardConfigKernel.mk").read_text()
        self.assertIn("MAKEFILES=$(abspath $(DEVICE_PATH)/configs/kernel/android-uapi.mk)", makefile)
        fixture = "all:\n\t@echo $(filter-out $(no-export-headers),types.h extra.h)\n"
        for path in ("include/uapi/linux/sched", "include/uapi/linux", "arch/arm64/include/uapi/asm",
                     "include/linux/sched", "include/uapi/scsi/ufs", "drivers"):
            result = subprocess.run(["make", "--no-print-directory", "-rR", "-f", "-",
                                     "MAKEFILES=" + str(hook), "obj=" + path],
                                    cwd=self.root, input=fixture, capture_output=True, text=True, check=True)
            expected = "extra.h" if path == "include/uapi/linux/sched" else "types.h extra.h"
            self.assertEqual(result.stdout.strip(), expected, path)

    def test_build_flags(self):
        mk = HERE / "configs/kernel/BoardConfigKernel.mk"
        fixture = ("TARGET_KERNEL_CONFIG := vendor/pearl_a17_wifi-perf_defconfig\n"
                   f"include {mk}\n"
                   "all:\n\t@printf '%s\\n' $(J706F_KERNEL_RELEASE) $(KERNEL_CROSS_COMPILE) "
                   "$(KERNEL_CLANG_TRIPLE) $(KERNEL_CC) HEADERS_INSTALL $(TARGET_KERNEL_ADDITIONAL_FLAGS)\n")
        result = subprocess.run(["make", "--no-print-directory", "-rR", "-f", "-"],
                                cwd=self.root, input=fixture, capture_output=True, text=True, check=True)
        args = result.stdout.splitlines()
        self.assertEqual(args.pop(0), "4.14.357-revanta.2026.12.32")
        split = args.index("HEADERS_INSTALL")
        values = dict(item.split("=", 1) for item in args[:split])
        headers = dict(item.split("=", 1) for item in args[split + 1:])
        for key in ("CC", "CLANG_TRIPLE"):
            self.assertEqual(headers[key], values[key])
        values.update(headers)
        for key, value in {"LLVM_IAS": "1", "AR": "llvm-ar", "NM": "llvm-nm", "LD": "ld.lld",
                           "CLANG_TRIPLE": "aarch64-linux-gnu-", "LOCALVERSION": "-revanta.2026.12.32",
                           "KBUILD_BUILD_USER": "builder", "KBUILD_BUILD_HOST": "j706f.local",
                           "BUILD_NUMBER": "", "DTC_EXT": "", "DTC_FLAGS": "-@ -H epapr"}.items():
            self.assertEqual(values[key], value)
        self.assertTrue(values["CC"].endswith("/clang-r416183b/bin/clang.real"))
        self.assertTrue(values["CROSS_COMPILE"].endswith("/aarch64-linux-android-4.9/bin/aarch64-linux-android-"))
        self.assertTrue(values["CROSS_COMPILE_ARM32"].endswith("/arm-linux-androideabi-4.9/bin/arm-linux-androideabi-"))
        fragment = config.read_config(mk.parent / "revanta.config")
        for detected in ("CC_IS_CLANG", "AS_IS_LLVM", "LD_IS_LLD", "HAVE_MOVE_PMD", "HAVE_MOVE_PUD"):
            self.assertNotIn(detected, fragment)

    def test_profile_selection(self):
        fixture = (f"DEVICE_PATH := {HERE}\n"
                   "TARGET_KERNEL_CONFIG := vendor/pearl_a17_wifi-perf_defconfig\n"
                   "include $(DEVICE_PATH)/configs/kernel/BoardConfigKernel.mk\n"
                   "include $(DEVICE_PATH)/configs/wifi/BoardConfigWifi.mk\n"
                   "include $(DEVICE_PATH)/configs/audio/BoardConfigAudio.mk\n"
                   "all:\n\t@printf '%s\\n' $(TARGET_KERNEL_CONFIG_EXT)\n")
        for mode in ("", "m"):
            args = ["make", "--no-print-directory", "-rR", "-f", "-"]
            if mode:
                args.append("J706F_WLAN_MODE=" + mode)
            proc = subprocess.run(args, cwd=self.root, input=fixture, text=True,
                                  capture_output=True, check=True)
            paths = [Path(item).relative_to(HERE / "configs").as_posix()
                     for item in proc.stdout.splitlines()]
            self.assertEqual(paths, ["kernel/revanta.config", "wifi/module.config", "audio/module.config"])
        for invalid in ("y", "n"):
            failed = subprocess.run(args[:-1] + ["J706F_WLAN_MODE=" + invalid],
                                    cwd=self.root, input=fixture, text=True, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
        failed = subprocess.run(args, cwd=self.root, input=fixture.replace("pearl_a17", "pearl_row"),
                                text=True, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("requires vendor/pearl_a17_wifi-perf_defconfig", failed.stderr)

    def build_metadata(self):
        generated = self.root / "include/generated"
        generated.mkdir(parents=True, exist_ok=True)
        release = self.root / "include/config/kernel.release"
        release.parent.mkdir(parents=True, exist_ok=True)
        release.write_text(config.RELEASE + "\n")
        (generated / "utsrelease.h").write_text(f'#define UTS_RELEASE "{config.RELEASE}"\n')
        (generated / "compile.h").write_text(
            '#define LINUX_COMPILE_BY "builder"\n#define LINUX_COMPILE_HOST "j706f.local"\n'
            '#define UTS_VERSION "#1 SMP PREEMPT Mon Aug 28 13:45:16 CST 2023"\n'
            '#define LINUX_COMPILER "Android (based on r416183b) clang version 12.0.5, LLD 12.0.5"\n')
        (release.parent / "auto.conf.cmd").write_text(
            'ifneq "$(KBUILD_CC_NAME)" "clang"\nifneq "$(KBUILD_AS_NAME)" "llvm"\n'
            'ifneq "$(KBUILD_LD_NAME)" "lld"\n')
        (self.root / "fs").mkdir(exist_ok=True)
        (self.root / "fs/.userfaultfd.o.cmd").write_text(
            "cmd_fs/userfaultfd.o := tools/clang-r416183b/bin/clang.real --target=aarch64-linux-gnu "
            "-fintegrated-as -O2 -fstack-protector-strong "
            "-flto=thin -ffixed-x18 -fsanitize=shadow-call-stack -fsanitize=cfi "
            "-fsanitize-cfi-cross-dso -fno-sanitize-cfi-canonical-jump-tables\n")
        (self.root / "System.map").write_text(
            "fedc T sys_userfaultfd\nfdc5 t userfaultfd_ioctl$" + "a" * 32 +
            ".cfi\nfdc6 t userfaultfd_init.llvm.123\n")
        return release

    def test_reject_wrong_probe_and_stale_map(self):
        release = self.build_metadata()
        config.check_linked(self.root)
        (release.parent / "auto.conf.cmd").write_text('ifneq "$(KBUILD_CC_NAME)" "clang"\n')
        with self.assertRaisesRegex(ValueError, "AS probe"):
            config.check_linked(self.root)
        self.build_metadata()
        (self.root / "fs/.userfaultfd.o.cmd").write_text("cmd_fs/userfaultfd.o := clang.real\n")
        with self.assertRaisesRegex(ValueError, "instrumentation"):
            config.check_linked(self.root)
        self.build_metadata()
        (self.root / "System.map").write_text("fedc T sys_userfaultfd.cfi_jt\n")
        with self.assertRaisesRegex(ValueError, "Missing linked sys_userfaultfd"):
            config.check_linked(self.root)

    def test_mode_and_compiler_must_match(self):
        self.build_metadata()
        config.check_linked(self.root)
        command = self.root / "fs/.userfaultfd.o.cmd"
        good = command.read_text()
        for bad in (good.replace("r416183b", "r377782d"),
                    good.replace("-O2", "-Os"),
                    good.replace("-fstack-protector-strong", "-fno-stack-protector"),
                    good.replace("-fsanitize=cfi ", "-fno-sanitize=cfi ")):
            command.write_text(bad)
            with self.assertRaisesRegex(ValueError, "instrumentation"):
                config.check_linked(self.root)

    def test_kernel_elf_checker_failure_is_fatal(self):
        result = subprocess.CompletedProcess([], 1, "", "missing CFI entry")
        with patch.object(config.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(ValueError, "missing CFI entry"):
                config.inspect_elf(self.root, self.root)

    def test_configuration_comparison(self):
        options = """MODULE_SIG_FORCE MODULE_UNLOAD WIREGUARD USERFAULTFD_MOVE FUSE_FS FUSE_PASSTHROUGH
                     REFCOUNT_FULL SECURITY_DMESG_RESTRICT SECURITY_PERF_EVENTS_RESTRICT PSTORE PSTORE_RAM
                     PSTORE_CONSOLE EROFS_FS_ZIP_ZSTD F2FS_FS_COMPRESSION F2FS_FS_LZO F2FS_FS_LZ4
                     F2FS_FS_ZSTD UNICODE ZSTD_COMPRESS ZSTD_DECOMPRESS CC_OPTIMIZE_FOR_PERFORMANCE
                     ARM64 ARCH_SM6150 ARCH_SDMMAGPIE IKCONFIG MODULES MODULE_SIG
                     MODULE_SIG_ALL MODULE_SIG_SHA512 SECURITY_SELINUX BPF_SYSCALL BPF_JIT
                     BPF_JIT_ALWAYS_ON CGROUP_BPF NET_CLS_BPF NETFILTER_XT_MATCH_BPF
                     CGROUPS CGROUP_FREEZER MEMCG BLK_CGROUP CGROUP_SCHED PSI DMA_SHARED_BUFFER
                     CMA DMA_CMA ION ANDROID_BINDER_IPC ANDROID_BINDERFS F2FS_FS F2FS_FS_ENCRYPTION
                     FS_ENCRYPTION_INLINE_CRYPT BLK_INLINE_ENCRYPTION FS_VERITY FS_VERITY_BUILTIN_SIGNATURES
                     INCREMENTAL_FS LIBCRC32C LZ4_DECOMPRESS DECOMPRESS_LZ4 HID_SONY TRACE_GPU_MEM
                     CC_IS_CLANG AS_IS_LLVM LD_IS_LLD CFI LTO HAVE_MOVE_PMD HAVE_MOVE_PUD MEMCG_SWAP
                     ARM64_4K_PAGES STRICT_MODULE_RWX VMAP_STACK RANDOMIZE_BASE STRICT_KERNEL_RWX MODVERSIONS
                     CC_STACKPROTECTOR_STRONG USERFAULTFD LTO_CLANG THINLTO CFI_CLANG
                     CFI_CLANG_SHADOW SHADOW_CALL_STACK KFENCE DMABUF_HEAPS DMABUF_HEAPS_SYSTEM DMABUF_HEAPS_CMA
                     EROFS_FS EROFS_FS_ZIP EROFS_FS_XATTR EROFS_FS_SECURITY EROFS_FS_POSIX_ACL
                     EROFS_FS_PCPU_KTHREAD EROFS_FS_PCPU_KTHREAD_HIPRI CRYPTO_LZ4 CRYPTO_ZSTD
                     CRYPTO_CHACHA20POLY1305 RD_LZ4 HIDRAW HID_PLAYSTATION PLAYSTATION_FF SONY_FF TB_J706F_GPU_MEM
                     TB_J706F_RENDER_WALT
                     NET_ACT_BPF NET_CLS_MATCHALL NET_ACT_POLICE NET_SCH_TBF XFRM_MIGRATE""".split()
        mode = "m"
        parts = ["CONFIG_" + key + "=y\n" for key in options]
        parts.append("# CONFIG_BPF_UNPRIV_DEFAULT_OFF is not set\n")
        parts.append('CONFIG_LOCALVERSION=""\nCONFIG_KFENCE_SAMPLE_INTERVAL=100\nCONFIG_KFENCE_NUM_OBJECTS=255\n')
        parts.append("CONFIG_SND_SOC_CS35L41=m\nCONFIG_SND_SOC_CS35L41_I2C=m\n")
        for suffix in ("kernel/revanta", "wifi/module", "audio/module"):
            parts.append((HERE / "configs" / (suffix + ".config")).read_text())
        text = "".join(parts) + 'CONFIG_MODULE_SIG_HASH="sha512"\n'
        ref = self.root / "reference.config"
        built = self.root / ".config"
        ref.write_text(text.replace("CONFIG_RD_XZ=y\n", ""))
        with self.assertRaisesRegex(ValueError, "DECOMPRESS_XZ"):
            built.write_text(text)
            config.verify(self.root, ref, mode, True)
        for key, val in config.RAMDISK_OPTIONS.items():
            if not key.startswith("RD_"):
                text += f"CONFIG_{key}={val}\n"
        built.write_text(text)
        summary = config.verify(self.root, ref, mode, True)
        self.assertEqual(mode, summary["profile"])
        self.assertEqual(summary["stage"], "fcm7")
        self.assertNotIn("RD_LZ4", summary["ramdisk_options"])
        original = ref.read_text()
        ref.write_text(original.replace("CONFIG_RD_LZ4=y\n", ""))
        with self.assertRaisesRegex(ValueError, "RD_LZ4"):
            config.verify(self.root, ref, mode, True)
        ref.write_text(original)
        for key in ("USERFAULTFD", "CFI_CLANG", "SHADOW_CALL_STACK", "AS_IS_LLVM", "KFENCE",
                    "CC_STACKPROTECTOR_STRONG", "MODULE_SIG_FORCE", "PSTORE_PMSG", "TB_J706F_RAMOOPS",
                    "USERFAULTFD_MOVE", "F2FS_FS_ZSTD", "EROFS_FS_ZIP_ZSTD", "WIREGUARD",
                    "TB_J706F_RENDER_WALT"):
            built.write_text(text.replace(f"CONFIG_{key}=y\n", ""))
            with self.assertRaisesRegex(ValueError, key):
                config.verify(self.root, ref, mode, True)
        for key in ("CFI_PERMISSIVE", "TB_J706F_RAM_AUDIT", "TB_J706F_AUDIO_DIAG", "TB_J706F_ZUI12", "BPF_UNPRIV_DEFAULT_OFF"):
            built.write_text(text.replace(f"# CONFIG_{key} is not set", f"CONFIG_{key}=y"))
            with self.assertRaisesRegex(ValueError, key):
                config.verify(self.root, ref, mode, True)
        built.write_text(text)
        with self.assertRaisesRegex(ValueError, "independent"):
            config.verify(self.root, built, mode, True)
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            config.verify(self.root, ref, "y", True)
        for key in ("QCA_CLD_WLAN", "TB_J706F_AUDIO", "SND_SOC_CS35L41", "SND_SOC_CS35L41_I2C"):
            built.write_text(text.replace(f"CONFIG_{key}=m", f"CONFIG_{key}=y"))
            with self.assertRaisesRegex(ValueError, key):
                config.verify(self.root, ref, mode, True)
        built.write_text(text)
        release = self.build_metadata()
        self.assertEqual(config.verify(self.root, ref, mode)["release"], config.RELEASE)
        release.write_text(config.RELEASE + "-ab1\n")
        with self.assertRaisesRegex(ValueError, "release"):
            config.verify(self.root, ref, mode)
        built.write_text(text + "CONFIG_UNEXPECTED=y\n")
        with self.assertRaisesRegex(ValueError, "UNEXPECTED"):
            config.verify(self.root, ref, mode, True)
        built.write_text(text + "CONFIG_MODULE_SIG=n\n")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            config.verify(self.root, ref, mode, True)

    def test_module_signature_framing(self):
        magic = modules.MAGIC
        trailer = struct.pack(">8sI", b"\0\0\x02", 3)
        good = b"bodyABC" + trailer + magic
        self.assertEqual(modules.split_signature(good), (b"body", b"ABC"))
        for invalid in (good[:-1], good[4:], b"bodyABC" + bytes(12) + magic):
            with self.assertRaises(ValueError):
                modules.split_signature(invalid)

    def test_missing_and_leftover_modules(self):
        expected = {"one.ko", "two.ko"}
        for name in expected:
            (self.root / name).write_bytes(b"fixture")
        modules.check_files(self.root, expected)
        with self.assertRaises(ValueError):
            modules.check_files(self.root, {"one.ko"})
        (self.root / "two.ko").unlink()
        with self.assertRaises(ValueError):
            modules.check_files(self.root, expected)

    def test_wrong_vermagic_and_invalid_input(self):
        data = example_module()
        for invalid in (b"", data[:-4], data.replace(b"aarch64", b"aarch63")):
            with self.assertRaises(ValueError):
                modules.module_info(invalid, "example-driver")

    def test_versioned_imports_and_exports(self):
        info = modules.module_info(example_module(), "example-driver")
        source = ["0x0000007b module_layout vmlinux EXPORT_SYMBOL",
                  "0x00000141 example_import other EXPORT_SYMBOL_GPL",
                  "0x00000001 example_export example-driver EXPORT_SYMBOL"]
        symbols = modules.symbol_table(source)

        def check(table):
            return modules.check_symbols("example-driver", info, table, {"module_layout"})

        self.assertEqual(check(symbols), {"other"})
        for invalid in (source[:-1], source[:1] + source[2:], source[1:]):
            with self.assertRaises(ValueError):
                check(modules.symbol_table(invalid))
        symbols["example_import"] = (12345, "other")
        with self.assertRaisesRegex(ValueError, "CRC mismatch"):
            check(symbols)

    def test_dependency_graph(self):
        p = modules.PREFIX
        deps = {"a": {"b"}, "b": {"c"}, "c": set()}
        rows = [f"{p}a.ko: {p}b.ko {p}c.ko", f"{p}b.ko: {p}c.ko", f"{p}c.ko:"]
        modules.check_dep(rows, deps)
        with self.assertRaises(ValueError):
            modules.check_dep(rows[1:], deps)
        deps["c"].add("a")
        with self.assertRaises(ValueError):
            modules.check_dep(rows, deps)

    def test_builtin_rejects_module_load(self):
        self.assertEqual(modules.check_load(self.root, "y", set()), [])
        (self.root / "modules.load").write_text("wlan\n")
        with self.assertRaises(ValueError):
            modules.check_load(self.root, "y", set())

    def test_module_profile_rejects_wrong_order(self):
        audio = """wglink q6_pdr q6_notifier snd_event apr adsp_loader q6 usf pinctrl_wcd
                   pinctrl_lpi swr swr_ctrl platform native hdmi wcd_spi stub wcd_core wcd9xxx
                   wsa881x mbhc wcd934x bolero_cdc wsa_macro va_macro rx_macro tx_macro
                   wcd937x wcd937x_slave machine""".split()
        names = ["cirrus_wm_adsp", "cirrus_cs35l41"] + [stem + "_dlkm" for stem in audio]
        load = self.root / "modules.load"
        load.write_text("\n".join(names) + "\n")
        self.assertEqual(modules.check_load(self.root, "m", set(names)), names)
        load.write_text("\n".join(reversed(names)) + "\n")
        with self.assertRaises(ValueError):
            modules.check_load(self.root, "m", set(names))


if __name__ == "__main__":
    unittest.main()
