# SPDX-License-Identifier: Apache-2.0

# The FCM 7 defconfig supplies the modular Wi-Fi, audio and amplifier
# drivers. Merge the ROW ramdisk requirements before Kconfig runs.
ifneq ($(TARGET_KERNEL_CONFIG),vendor/pearl_a17_wifi-perf_defconfig)
    $(error J706F fcm7 requires vendor/pearl_a17_wifi-perf_defconfig)
endif
MERGE_ALL_KERNEL_CONFIGS_AT_ONCE := true
# This non-GKI board installs the complete signed module set on vendor.
TARGET_KERNEL_MIXED_MODE := false
TARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/configs/kernel/revanta.config

# checkvintf treats a leading dot in LOCALVERSION as a fourth numeric field.
J706F_KERNEL_SUFFIX := -revanta.2026.12.31
J706F_KERNEL_RELEASE := 4.14.357$(J706F_KERNEL_SUFFIX)

# Prepare A17 Clang 12 and GNU binutils from the Android root:
# python3 kernel/lenovo/sm6150/scripts/tb-j706f/toolchain.py prebuilts/revanta --profile a17
J706F_KERNEL_TOOLS := $(abspath prebuilts/revanta/tools)
TARGET_KERNEL_CLANG_PATH := $(J706F_KERNEL_TOOLS)/clang-r416183b
KERNEL_CROSS_COMPILE := CROSS_COMPILE=$(J706F_KERNEL_TOOLS)/aarch64-linux-android-4.9/bin/aarch64-linux-android-
KERNEL_CLANG_TRIPLE := CLANG_TRIPLE=aarch64-linux-gnu-

# Use Clang's integrated assembler and LLVM's archive, symbol and link
# tools on all Kbuild invocations. Keep the GNU cross prefix for objcopy,
# strip and the remaining legacy utilities. Lineage appends DTC_EXT after
# the additional flags, then expands KERNEL_CC. Use Kbuild's in-tree dtc.
# An inherited BUILD_NUMBER appends "-ab..." to UTS_RELEASE alone.
KERNEL_CC := CC=$(TARGET_KERNEL_CLANG_PATH)/bin/clang.real DTC_EXT=
TARGET_KERNEL_LIBC_SYSROOT_USE := host
# Soong's headers_install uses KERNEL_MAKE_FLAGS without the extra arguments
# Lineage adds to Image.gz. Keep the compiler and target triple identical.
# The MAKEFILES hook prevents 4.14 sched/types.h from shadowing Bionic.
TARGET_KERNEL_ADDITIONAL_FLAGS += \
    CC=$(TARGET_KERNEL_CLANG_PATH)/bin/clang.real $(KERNEL_CLANG_TRIPLE) \
    MAKEFILES=$(abspath $(DEVICE_PATH)/configs/kernel/android-uapi.mk) \
    CROSS_COMPILE_ARM32=$(J706F_KERNEL_TOOLS)/arm-linux-androideabi-4.9/bin/arm-linux-androideabi- \
    LLVM= LLVM_IAS=1 AR=llvm-ar NM=llvm-nm LD=ld.lld \
    HOSTCC=$(TARGET_KERNEL_CLANG_PATH)/bin/clang.real \
    HOSTCFLAGS="-O2 -fcommon -fuse-ld=lld -Wno-unused-command-line-argument" \
    HOSTLDFLAGS=-fuse-ld=lld \
    DTC_FLAGS="-@ -H epapr" \
    KCFLAGS=-fdebug-prefix-map=$(abspath $(dir $(TARGET_KERNEL_SOURCE)))=. \
    EXTRAVERSION= LOCALVERSION=$(J706F_KERNEL_SUFFIX) BUILD_NUMBER= \
    KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=j706f.local \
    KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP="Mon Aug 28 13:45:16 CST 2023"
