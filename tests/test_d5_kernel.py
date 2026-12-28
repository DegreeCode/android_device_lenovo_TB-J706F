# SPDX-License-Identifier: Apache-2.0
"""Host-only Kconfig and module checks using small synthetic inputs."""

from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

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

    def test_configuration_comparison(self):
        options = """ARM64 ARCH_SM6150 ARCH_SDMMAGPIE IKCONFIG MODULES MODULE_SIG
                     MODULE_SIG_ALL MODULE_SIG_SHA512 SECURITY_SELINUX BPF_SYSCALL BPF_JIT
                     BPF_JIT_ALWAYS_ON CGROUP_BPF NET_CLS_BPF NETFILTER_XT_MATCH_BPF""".split()
        for mode, fragment in (("y", "builtin"), ("m", "module")):
            parts = ["CONFIG_" + key + "=y\n" for key in options]
            for suffix in ("kernel/revanta", "wifi/" + fragment, "audio/" + fragment):
                parts.append((HERE / "configs" / (suffix + ".config")).read_text())
            text = "".join(parts) + 'CONFIG_MODULE_SIG_HASH="sha512"\n'
            ref = self.root / "reference.config"
            built = self.root / ".config"
            ref.write_text(text.replace("CONFIG_RD_XZ=y\n", "").replace("CONFIG_RD_LZ4=y\n", ""))
            with self.assertRaisesRegex(ValueError, "DECOMPRESS_XZ"):
                built.write_text(text)
                config.verify(self.root, ref, mode, True)
            for key, val in config.RAMDISK_OPTIONS.items():
                if not key.startswith("RD_"):
                    text += f"CONFIG_{key}={val}\n"
            built.write_text(text)
            self.assertEqual(mode, config.verify(self.root, ref, mode, True)["profile"])
            with self.assertRaisesRegex(ValueError, "independent"):
                config.verify(self.root, built, mode, True)
            with self.assertRaisesRegex(ValueError, "QCA_CLD_WLAN"):
                config.verify(self.root, ref, "m" if mode == "y" else "y", True)
            generated = self.root / "include/generated"
            generated.mkdir(parents=True, exist_ok=True)
            release = self.root / "include/config/kernel.release"
            release.parent.mkdir(parents=True, exist_ok=True)
            release.write_text(config.RELEASE + "\n")
            (generated / "utsrelease.h").write_text(f'#define UTS_RELEASE "{config.RELEASE}"\n')
            (generated / "compile.h").write_text(
                '#define LINUX_COMPILE_BY "builder"\n#define LINUX_COMPILE_HOST "localhost"\n'
                '#define UTS_VERSION "#1 SMP PREEMPT Mon Aug 28 13:45:16 CST 2023"\n'
                '#define LINUX_COMPILER "Android clang version 10 (r377782d), GNU ld"\n')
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
        names = [stem + "_dlkm" for stem in audio]
        load = self.root / "modules.load"
        load.write_text("\n".join(names) + "\n")
        self.assertEqual(modules.check_load(self.root, "m", set(names)), names)
        load.write_text("\n".join(reversed(names)) + "\n")
        with self.assertRaises(ValueError):
            modules.check_load(self.root, "m", set(names))


if __name__ == "__main__":
    unittest.main()
