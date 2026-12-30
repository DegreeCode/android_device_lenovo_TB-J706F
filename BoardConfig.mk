# SPDX-License-Identifier: Apache-2.0

DEVICE_PATH := device/lenovo/J706F

# Snapdragon 730G uses Qualcomm's sm6150 platform interfaces.
TARGET_BOARD_PLATFORM := sm6150
TARGET_BOOTLOADER_BOARD_NAME := sm6150
TARGET_NO_BOOTLOADER := true
BOARD_USES_QCOM_HARDWARE := true
# Provisional logical density for the 2560 x 1600 panel.
TARGET_SCREEN_DENSITY := 280

TARGET_ARCH := arm64
TARGET_ARCH_VARIANT := armv8-2a-dotprod
TARGET_CPU_ABI := arm64-v8a
TARGET_CPU_VARIANT := cortex-a55
TARGET_2ND_ARCH := arm
TARGET_2ND_ARCH_VARIANT := armv8-2a
TARGET_2ND_CPU_ABI := armeabi-v7a
TARGET_2ND_CPU_ABI2 := armeabi
TARGET_2ND_CPU_VARIANT := cortex-a55

# ROW header v2. Recovery embeds the DTBO table, boot embeds the DTB.
TARGET_KERNEL_SOURCE := kernel/lenovo/sm6150
TARGET_KERNEL_CONFIG := vendor/pearl_a17_wifi-perf_defconfig
include $(TARGET_KERNEL_SOURCE)/scripts/tb-j706f/lineage24/BoardConfigBpf.mk
J706F_WLAN_MODE := m
include $(DEVICE_PATH)/configs/kernel/BoardConfigKernel.mk
include $(DEVICE_PATH)/configs/wifi/BoardConfigWifi.mk
include $(DEVICE_PATH)/configs/audio/BoardConfigAudio.mk

BOARD_KERNEL_IMAGE_NAME := Image.gz
BOARD_KERNEL_BASE := 0x00000000
BOARD_KERNEL_PAGESIZE := 4096
BOARD_BOOT_HEADER_VERSION := 2
BOARD_MKBOOTIMG_ARGS := --header_version $(BOARD_BOOT_HEADER_VERSION) \
    --kernel_offset 0x00008000 --ramdisk_offset 0x01000000 \
    --second_offset 0 --tags_offset 0x00000100 --dtb_offset 0x01f00000
BOARD_INCLUDE_DTB_IN_BOOTIMG := true
BOARD_KERNEL_SEPARATED_DTBO := true
include $(DEVICE_PATH)/configs/dt/BoardConfigDt.mk
BOARD_INCLUDE_RECOVERY_DTBO := true
BOARD_USES_RECOVERY_AS_BOOT := false
# The ROW header places the DTB 15 MiB after the ramdisk. The cp2a recovery
# cpio exceeds that gap with gzip. Keep both stock addresses and use XZ/CRC32.
BOARD_RAMDISK_USE_XZ := true
BOARD_KERNEL_CMDLINE := console=ttyMSM0,115200n8 androidboot.hardware=qcom androidboot.console=ttyMSM0
BOARD_KERNEL_CMDLINE += androidboot.memcg=1 lpm_levels.sleep_disabled=1 video=vfb:640x400,bpp=32,memsize=3072000
BOARD_KERNEL_CMDLINE += msm_rtb.filter=0x237 service_locator.enable=1 swiotlb=1 androidboot.usbcontroller=a600000.dwc3
BOARD_KERNEL_CMDLINE += earlycon=msm_geni_serial,0x880000 loop.max_part=7
BOARD_KERNEL_CMDLINE += androidboot.boot_devices=soc/1d84000.ufshc

# Physical capacities from the factory GPT, including the 24 MiB DTBO partition.
BOARD_BOOTIMAGE_PARTITION_SIZE := 67108864
BOARD_RECOVERYIMAGE_PARTITION_SIZE := 100663296
BOARD_DTBOIMG_PARTITION_SIZE := 25165824
BOARD_FLASH_BLOCK_SIZE := 262144
BOARD_SUPER_PARTITION_SIZE := 12884901888
BOARD_SUPER_PARTITION_GROUPS := qti_dynamic_partitions
BOARD_QTI_DYNAMIC_PARTITIONS_SIZE := 6438256640
BOARD_QTI_DYNAMIC_PARTITIONS_PARTITION_LIST := system system_ext product vendor

TARGET_COPY_OUT_PRODUCT := product
TARGET_COPY_OUT_SYSTEM_EXT := system_ext
TARGET_COPY_OUT_VENDOR := vendor
BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_SYSTEM_EXTIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_PRODUCTIMAGE_FILE_SYSTEM_TYPE := ext4
# Leave ext4 space for optional add-ons in each slot. Keep the ROW group
# limit fixed so a full update can coexist with the running slot.
BOARD_PRODUCTIMAGE_PARTITION_RESERVED_SIZE := 1073741824
BOARD_SYSTEM_EXTIMAGE_PARTITION_RESERVED_SIZE := 134217728
BOARD_SYSTEMIMAGE_PARTITION_RESERVED_SIZE := 134217728
# Keep mke2fs inode sizing so build_image does not shrink the add-on inode pool.
BOARD_PRODUCTIMAGE_EXTFS_INODE_COUNT := -1
BOARD_SYSTEM_EXTIMAGE_EXTFS_INODE_COUNT := -1
BOARD_SYSTEMIMAGE_EXTFS_INODE_COUNT := -1
BOARD_VENDORIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_USERDATAIMAGE_FILE_SYSTEM_TYPE := f2fs
BOARD_USES_METADATA_PARTITION := true
TARGET_USERIMAGES_USE_EXT4 := true
TARGET_USERIMAGES_USE_F2FS := true
TARGET_RECOVERY_FSTAB := $(DEVICE_PATH)/rootdir/etc/recovery.fstab
TARGET_RECOVERY_PIXEL_FORMAT := RGBX_8888

# Vendor blobs come from the 2023-08-05 ROW release.
VENDOR_SECURITY_PATCH := 2023-08-05

# Production builds must supply both signing keys outside this tree.
BOARD_AVB_ENABLE := true
# Allow addon.d to change target filesystems while retaining signed boot hashes.
BOARD_AVB_MAKE_VBMETA_IMAGE_ARGS += --flags 1
BOARD_AVB_VBMETA_SYSTEM := system system_ext product
BOARD_AVB_VBMETA_SYSTEM_ALGORITHM := SHA256_RSA2048
ifeq ($(TARGET_BUILD_VARIANT),user)
    ifneq ($(words $(J706F_AVB_ROOT_KEY)):$(words $(J706F_AVB_SYSTEM_KEY)),1:1)
        $(error Set J706F_AVB_ROOT_KEY and J706F_AVB_SYSTEM_KEY for user builds)
    endif
    J706F_AVB_KEYS := $(abspath $(J706F_AVB_ROOT_KEY) $(J706F_AVB_SYSTEM_KEY))
    J706F_AVB_RESOLVED := $(foreach k,$(J706F_AVB_KEYS),$(or $(realpath $(k)),$(k)))
    ifneq ($(strip $(findstring /external/avb/test/,$(J706F_AVB_KEYS) $(J706F_AVB_RESOLVED)) \
                   $(filter testkey_%.pem,$(notdir $(J706F_AVB_KEYS) $(J706F_AVB_RESOLVED)))),)
        $(error AVB test keys are forbidden for user builds)
    endif
    ifneq ($(words $(sort $(J706F_AVB_RESOLVED))),2)
        $(error Supply distinct root and system keys)
    endif
    ifneq ($(shell test "$(PLATFORM_SECURITY_PATCH_TIMESTAMP)" -gt 1691193600 2>/dev/null && echo yes),yes)
        $(error Release security patch timestamp must be newer than ROW)
    endif
    BOARD_AVB_ALGORITHM := SHA256_RSA4096
    BOARD_AVB_KEY_PATH := $(J706F_AVB_ROOT_KEY)
    BOARD_AVB_VBMETA_SYSTEM_KEY_PATH := $(J706F_AVB_SYSTEM_KEY)
    BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX := $(PLATFORM_SECURITY_PATCH_TIMESTAMP)
else
    BOARD_AVB_VBMETA_SYSTEM_KEY_PATH := external/avb/test/data/testkey_rsa2048.pem
    # Match S630601 ROW (2023-08-05 UTC) during development.
    BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX := 1691193600
endif
BOARD_AVB_VBMETA_SYSTEM_ROLLBACK_INDEX_LOCATION := 2

# Service-owned AIDL fragments are supplied by their packages.
DEVICE_MANIFEST_FILE := \
    $(DEVICE_PATH)/configs/vintf/manifest.xml \
    $(DEVICE_PATH)/configs/security/manifest.xml \
    $(DEVICE_PATH)/configs/security/qteeconnector.xml \
    $(DEVICE_PATH)/configs/security/drm_clearkey.xml \
    $(DEVICE_PATH)/configs/security/drm_widevine.xml \
    $(DEVICE_PATH)/configs/audio/manifest.xml \
    $(DEVICE_PATH)/configs/audio/dolby.xml \
    $(DEVICE_PATH)/configs/peripherals/alarm.xml \
    $(DEVICE_PATH)/configs/peripherals/camera.xml \
    $(DEVICE_PATH)/configs/peripherals/bluetooth.xml \
    $(DEVICE_PATH)/configs/peripherals/display_color.xml \
    $(DEVICE_PATH)/configs/peripherals/fingerprint.xml \
    $(DEVICE_PATH)/configs/peripherals/gnss.xml \
    $(DEVICE_PATH)/configs/peripherals/sensorscalibrate.xml \
    $(DEVICE_PATH)/configs/peripherals/omx.xml
DEVICE_MATRIX_FILE := hardware/qcom-caf/common/compatibility_matrix.xml
DEVICE_FRAMEWORK_COMPATIBILITY_MATRIX_FILE += hardware/qcom-caf/common/vendor_framework_compatibility_matrix.xml
DEVICE_FRAMEWORK_COMPATIBILITY_MATRIX_FILE += $(DEVICE_PATH)/configs/vintf/framework_compatibility_matrix.xml

TARGET_SEPOLICY_DIR := msmsteppe
include device/qcom/sepolicy_vndr/SEPolicy.mk
include device/lineage/sepolicy/libion/sepolicy.mk
include device/lineage/sepolicy/libperfmgr/sepolicy.mk
BOARD_VENDOR_SEPOLICY_DIRS += $(DEVICE_PATH)/sepolicy/vendor

include vendor/lenovo/J706F/BoardConfigVendor.mk
