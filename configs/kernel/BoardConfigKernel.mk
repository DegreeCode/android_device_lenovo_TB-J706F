# SPDX-License-Identifier: Apache-2.0

# Match scripts/tb-j706f/build.sh --a17 with A17_STAGE=net, BOOT_AUDIT=n
# and AMP_MODE=n. Merge all options before Kconfig resolves dependencies.
MERGE_ALL_KERNEL_CONFIGS_AT_ONCE := true
TARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/configs/kernel/revanta.config
# checkvintf treats a leading dot in LOCALVERSION as a fourth numeric field.
J706F_KERNEL_SUFFIX := -revanta.2026.12.1
J706F_KERNEL_RELEASE := 4.14.357$(J706F_KERNEL_SUFFIX)

# Prepare the verified Android 11 compilers from the Android source root:
# python3 kernel/lenovo/sm6150/scripts/tb-j706f/toolchain.py prebuilts/revanta
J706F_KERNEL_TOOLS := $(abspath prebuilts/revanta/tools)
TARGET_KERNEL_CLANG_PATH := $(J706F_KERNEL_TOOLS)/clang-r377782d
KERNEL_CROSS_COMPILE := CROSS_COMPILE=$(J706F_KERNEL_TOOLS)/aarch64-linux-android-4.9/bin/aarch64-linux-android-
KERNEL_CLANG_TRIPLE := CLANG_TRIPLE=aarch64-linux-gnu-

# Kbuild 4.14 uses GNU as and ld. Lineage appends DTC_EXT after the
# additional flags, then expands KERNEL_CC. Use Kbuild's in-tree dtc.
# An inherited BUILD_NUMBER appends "-ab..." to UTS_RELEASE alone.
KERNEL_CC := CC=$(TARGET_KERNEL_CLANG_PATH)/bin/clang.real DTC_EXT=
TARGET_KERNEL_LIBC_SYSROOT_USE := host
# Keep the 4.14 scheduler UAPI from shadowing Bionic's userspace definition.
TARGET_KERNEL_ADDITIONAL_FLAGS += \
    MAKEFILES=$(abspath $(DEVICE_PATH)/configs/kernel/android-uapi.mk) \
    CROSS_COMPILE_ARM32=$(J706F_KERNEL_TOOLS)/arm-linux-androideabi-4.9/bin/arm-linux-androideabi- \
    LLVM= LLVM_IAS= \
    HOSTCC=$(TARGET_KERNEL_CLANG_PATH)/bin/clang.real \
    HOSTCFLAGS="-O2 -fcommon -fuse-ld=lld -Wno-unused-command-line-argument" \
    HOSTLDFLAGS=-fuse-ld=lld \
    DTC_FLAGS="-@ -H epapr" \
    KCFLAGS=-fdebug-prefix-map=$(abspath $(dir $(TARGET_KERNEL_SOURCE)))=. \
    EXTRAVERSION= LOCALVERSION=$(J706F_KERNEL_SUFFIX) BUILD_NUMBER= \
    KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=localhost \
    KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP="Mon Aug 28 13:45:16 CST 2023"
