# SPDX-License-Identifier: Apache-2.0

LOCAL_PATH := device/lenovo/J706F
PRODUCT_SHIPPING_API_LEVEL := 29
# Revanta backports userfaultfd and MREMAP_DONTUNMAP to the 4.14 kernel.
PRODUCT_ENABLE_UFFD_GC := true
$(call inherit-product, device/lenovo/J706F/configs/fbe/fbe.mk)
PRODUCT_CHARACTERISTICS := tablet
TARGET_IS_TABLET := true
TARGET_SCREEN_WIDTH := 2560
TARGET_SCREEN_HEIGHT := 1600

# Without a device heap profile ART caps even system_server at 16 MiB.
$(call inherit-product, frameworks/native/build/phone-xhdpi-6144-dalvik-heap.mk)

# Revanta 4.14 exposes ION. The default libion only returns errors.
# This switch also enables the ION backend in libdmabufheap.
$(call soong_config_set_bool,libion,legacy_impl,true)

# The two slots share a single super. Keep factory firmware out of the OTA.
PRODUCT_USE_DYNAMIC_PARTITIONS := true
AB_OTA_UPDATER := true
AB_OTA_PARTITIONS := \
    boot \
    recovery \
    dtbo \
    vbmeta \
    vbmeta_system \
    system \
    system_ext \
    product \
    vendor

PRODUCT_PACKAGES += \
    update_engine \
    update_engine_sideload \
    update_verifier \
    android.hardware.boot-service.qti \
    android.hardware.boot-service.qti.recovery

PRODUCT_SOONG_NAMESPACES += $(LOCAL_PATH)
DEVICE_PACKAGE_OVERLAYS += \
    $(LOCAL_PATH)/overlay \
    $(LOCAL_PATH)/overlay-lineage
PRODUCT_ENFORCE_RRO_TARGETS += *

# Pre-v3 first-stage init reads the boot ramdisk.
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/rootdir/etc/fstab.qcom:$(TARGET_COPY_OUT_RAMDISK)/fstab.qcom \
    $(LOCAL_PATH)/rootdir/etc/fstab.qcom:$(TARGET_COPY_OUT_RAMDISK)/fstab.default \
    $(LOCAL_PATH)/configs/input/goodix_ts_pen.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/goodix_ts_pen.idc \
    frameworks/native/data/etc/android.hardware.wifi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.xml \
    $(LOCAL_PATH)/configs/permissions/tablet_core_hardware.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/tablet_core_hardware.xml

PRODUCT_PACKAGES += \
    fstab.J706F \
    init.J706F.rc \
    ueventd.J706F.rc \
    vendor_bt_firmware_mountpoint \
    vendor_dsp_mountpoint \
    vendor_firmware_mnt_mountpoint

# CAF display modules provide the composer, mapper and allocator manifests.
PRODUCT_PACKAGES += \
    android.hardware.graphics.composer@2.4-service \
    android.hardware.graphics.mapper@3.0-impl-qti-display \
    android.hardware.graphics.mapper@4.0-impl-qti-display \
    vendor.qti.hardware.display.allocator-service \
    vendor.qti.hardware.memtrack-service \
    gralloc.qcom \
    hwcomposer.qcom
PRODUCT_VENDOR_PROPERTIES += ro.hardware.egl=adreno ro.hardware.vulkan=adreno

# Keep the Adreno and HWC client target linear while bringing up the ROW panel.
# The CAF alignment query is paired with this setting in the local manifest display patch.
PRODUCT_VENDOR_PROPERTIES += \
    vendor.gralloc.disable_ubwc=1 \
    vendor.display.disable_skip_validate=1

# Follow the SM8150 CAF framebuffer queue depth and composition policy.
PRODUCT_SYSTEM_PROPERTIES += \
    ro.surface_flinger.max_frame_buffer_acquired_buffers=3 \
    debug.sf.predict_hwc_composition_strategy=0

$(call inherit-product, hardware/qcom-caf/common/common.mk)
# Select the SG path used by the ROW recovery. Retain CAF's AIDL HAL and
# partition list. Verify the installed Android and recovery binaries.
$(call soong_config_set_bool,QTI_GPT_UTILS,USE_BSG_FRAMEWORK,false)
PRODUCT_COPY_FILES += \
    device/lenovo/J706F/rootdir/etc/init.recovery.qcom.rc:$(TARGET_COPY_OUT_RECOVERY)/root/init.recovery.qcom.rc

$(call inherit-product, device/lenovo/J706F/configs/security/security.mk)
$(call inherit-product, device/lenovo/J706F/configs/power/power.mk)
$(call inherit-product, device/lenovo/J706F/configs/wifi/wifi.mk)
$(call inherit-product, device/lenovo/J706F/configs/audio/audio.mk)
PRODUCT_PACKAGES += j706f-speaker j706f-registry j706f-radio-stage j706f-radio-ready
$(call inherit-product, device/lenovo/J706F/configs/peripherals/peripherals.mk)
$(call inherit-product, vendor/lenovo/J706F/J706F-vendor.mk)
