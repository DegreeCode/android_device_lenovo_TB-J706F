# SPDX-License-Identifier: Apache-2.0

# Use the sm6150 branch of the sm8150 CAF HAL and the 32-bit HIDL service.
PRODUCT_PACKAGES += \
    android.hardware.audio.service \
    android.hardware.audio@7.0-impl \
    android.hardware.audio.effect@7.0-impl \
    audio.primary.sm6150 \
    libhfp \
    libqti_vndfwk_detect.vendor \
    audio.r_submix.default \
    audio.usb.default \
    audio.bluetooth.default \
    android.hardware.bluetooth.audio-impl

# Build the CAF extension for the 32-bit service. Do not start its loopback
# with ROW's hfp_pcm_dev_id=39 until the Pearl sound card is verified.
PRODUCT_VENDOR_PROPERTIES += vendor.audio.feature.hfp.enable=false

# ROW PCM scheduling and speaker protection request. This does not
# establish that a protection plugin initialized or permit playback.
PRODUCT_VENDOR_PROPERTIES += \
    ro.audio.monitorRotation=true \
    vendor.audio_hal.period_size=192 \
    vendor.audio_hal.in_period_size=144 \
    vendor.audio_hal.period_multiplier=3 \
    vendor.audio.feature.spkr_prot.enable=true

PRODUCT_VENDOR_PROPERTIES += vendor.audio.feature.display_port.enable=true

# The ROW DMS service uses SQLite through libdlbdsservice.
PRODUCT_PACKAGES += libsqlite.vendor
# Only the ROW DMS client uses the Android 11 AHandler layout.
PRODUCT_PACKAGES += libstagefright_dms_legacy.vendor
PRODUCT_PACKAGES += RevantaDolby

# MultiHAL 2.1 wraps the stock 2.0 sensors.ssc sub-HAL.
PRODUCT_PACKAGES += android.hardware.sensors@2.1-service.multihal

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.audio.low_latency.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.audio.low_latency.xml \
    frameworks/native/data/etc/android.hardware.audio.pro.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.audio.pro.xml \
    device/lenovo/J706F/configs/audio/audio_policy_volumes.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_policy_volumes.xml \
    device/lenovo/J706F/configs/audio/default_volume_tables.xml:$(TARGET_COPY_OUT_VENDOR)/etc/default_volume_tables.xml \
    frameworks/av/services/audiopolicy/config/r_submix_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/r_submix_audio_policy_configuration.xml \
    frameworks/av/services/audiopolicy/config/bluetooth_audio_policy_configuration_7_0.xml:$(TARGET_COPY_OUT_VENDOR)/etc/bluetooth_audio_policy_configuration_7_0.xml \
    frameworks/av/services/audiopolicy/config/usb_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/usb_audio_policy_configuration.xml \
    device/lenovo/J706F/configs/audio/audio_effects.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_effects.xml \
    device/lenovo/J706F/configs/audio/audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_policy_configuration.xml \
    device/lenovo/J706F/configs/audio/init.j706f-dsp.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f-dsp.rc

# Product selection precedes BoardConfig. Always include the ROW module loader.
PRODUCT_PACKAGES += toolbox_vendor
PRODUCT_COPY_FILES += \
    device/lenovo/J706F/configs/audio/init.j706f-audio-modules.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f-audio-modules.rc
