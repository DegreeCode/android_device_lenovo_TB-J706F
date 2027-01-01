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

# Declare the Lineage addon.d hook in the payload for recovery and Updater.
AB_OTA_POSTINSTALL_CONFIG += \
    RUN_POSTINSTALL_system=true \
    POSTINSTALL_PATH_system=system/bin/backuptool_postinstall.sh \
    FILESYSTEM_TYPE_system=ext4 \
    POSTINSTALL_OPTIONAL_system=true

PRODUCT_PACKAGES += \
    otapreopt_script \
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
    $(LOCAL_PATH)/configs/power/init.j706f.swap.rc:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/init/init.j706f.swap.rc \
    $(LOCAL_PATH)/configs/power/fstab.j706f.zram_2g:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/fstab.j706f.zram_2g \
    $(LOCAL_PATH)/configs/power/fstab.j706f.zram_4g:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/fstab.j706f.zram_4g \
    $(LOCAL_PATH)/configs/power/fstab.j706f.zram_6g:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/fstab.j706f.zram_6g \
    $(LOCAL_PATH)/configs/power/fstab.j706f.zram_12g:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/fstab.j706f.zram_12g \
    $(LOCAL_PATH)/configs/input/goodix_ts_pen.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/goodix_ts_pen.idc \
    $(LOCAL_PATH)/configs/input/goodix_ts.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/goodix_ts.idc \
    $(LOCAL_PATH)/configs/input/Vendor_17ef_Product_610b.kl:$(TARGET_COPY_OUT_VENDOR)/usr/keylayout/Vendor_17ef_Product_610b.kl \
    $(LOCAL_PATH)/configs/input/Vendor_04f3_Product_3164.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/Vendor_04f3_Product_3164.idc \
    frameworks/native/data/etc/android.hardware.wifi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.xml \
    frameworks/native/data/etc/android.hardware.opengles.aep.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.opengles.aep.xml \
    frameworks/native/data/etc/android.hardware.vulkan.level-1.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.vulkan.level-1.xml \
    frameworks/native/data/etc/android.hardware.vulkan.version-1_1.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.vulkan.version-1_1.xml \
    frameworks/native/data/etc/android.hardware.vulkan.compute-0.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.vulkan.compute-0.xml \
    frameworks/native/data/etc/android.software.vulkan.deqp.level-2020-03-01.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.software.vulkan.deqp.level-2020-03-01.xml \
    $(LOCAL_PATH)/configs/permissions/tablet_core_hardware.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/tablet_core_hardware.xml

PRODUCT_PACKAGES += \
    fstab.J706F \
    init.J706F.rc \
    ueventd.J706F.rc \
    vendor_bt_firmware_mountpoint \
    vendor_dsp_mountpoint \
    vendor_firmware_mnt_mountpoint

# PersistentDataBlockService uses the ROW FRP partition for OEM unlocking.
PRODUCT_VENDOR_PROPERTIES += ro.frp.pst=/dev/block/bootdevice/by-name/frp
PRODUCT_SYSTEM_EXT_PROPERTIES += ro.oem_unlock_supported=1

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
PRODUCT_VENDOR_PROPERTIES += ro.opengles.version=196610

PRODUCT_VENDOR_PROPERTIES += \
    persist.vendor.sensors.enable.mag_filter=true \
    camera.disable_zsl_mode=1

# Allow compressed client targets and HWC skip-validate.
PRODUCT_VENDOR_PROPERTIES += \
    vendor.gralloc.disable_ubwc=0 \
    vendor.display.disable_skip_validate=0

# Follow the SM8150 CAF framebuffer queue depth and composition policy.
# At 60 Hz give the producer 3 ms beyond one period for the normal latch.
# Keep early transactions and GPU composition at the earlier 1 ms phase.
PRODUCT_SYSTEM_PROPERTIES += \
    ro.surface_flinger.has_wide_color_display=true \
    ro.surface_flinger.has_HDR_display=true \
    ro.surface_flinger.use_color_management=true \
    ro.surface_flinger.wcg_composition_dataspace=143261696 \
    ro.surface_flinger.protected_contents=true \
    ro.surface_flinger.max_frame_buffer_acquired_buffers=3 \
    debug.sf.predict_hwc_composition_strategy=1 \
    debug.sf.use_phase_offsets_as_durations=false \
    ro.surface_flinger.vsync_event_phase_offset_ns=1000000 \
    ro.surface_flinger.vsync_sf_event_phase_offset_ns=4000000 \
    debug.sf.early_app_phase_offset_ns=1000000 \
    debug.sf.early_gl_app_phase_offset_ns=1000000 \
    debug.sf.early_phase_offset_ns=1000000 \
    debug.sf.early_gl_phase_offset_ns=1000000 \
    ro.hwui.texture_cache_size=72 \
    ro.hwui.layer_cache_size=48 \
    ro.hwui.r_buffer_cache_size=8 \
    ro.hwui.path_cache_size=32 \
    ro.hwui.gradient_cache_size=1 \
    ro.hwui.drop_shadow_cache_size=6 \
    ro.hwui.texture_cache_flushrate=0.4 \
    ro.hwui.text_small_cache_width=1024 \
    ro.hwui.text_small_cache_height=1024 \
    ro.hwui.text_large_cache_width=2048 \
    ro.hwui.text_large_cache_height=1024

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
PRODUCT_PACKAGES += j706f-speaker j706f-registry j706f-radio-stage j706f-radio-ready j706f-battery-protect
PRODUCT_PACKAGES += RevantaTuning
$(call inherit-product, device/lenovo/J706F/configs/peripherals/peripherals.mk)
$(call inherit-product, vendor/lenovo/J706F/J706F-vendor.mk)
