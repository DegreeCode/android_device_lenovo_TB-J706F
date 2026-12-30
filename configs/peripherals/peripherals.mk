# SPDX-License-Identifier: Apache-2.0

# Panel brightness and dual-role port control. Each service supplies its
# own init and VINTF fragment. The gadget HAL owns USB composition.
PRODUCT_PACKAGES += \
    android.hardware.light-service.lineage \
    android.hardware.usb@1.3-service.dual_role_usb \
    android.hardware.usb.gadget-service.qti

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.usb.accessory.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.usb.accessory.xml \
    frameworks/native/data/etc/android.hardware.usb.host.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.usb.host.xml \
    frameworks/native/data/etc/android.hardware.bluetooth.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth.xml \
    frameworks/native/data/etc/android.hardware.bluetooth_le.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth_le.xml \
    frameworks/native/data/etc/android.software.midi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.software.midi.xml \
    device/lenovo/J706F/configs/peripherals/init.j706f.usb.rc:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/init/init.j706f.usb.rc

# Use the board UDC and let the gadget service own composition and pull-up.
PRODUCT_VENDOR_PROPERTIES += \
    vendor.usb.controller=a600000.dwc3 \
    vendor.usb.use_gadget_hal=1 \
    vendor.usb.use_ffs_mtp=1

# ROW Cherokee transport with software A2DP. Do not enable QTI audio offload.
PRODUCT_VENDOR_PROPERTIES += \
    persist.vendor.qcom.bluetooth.soc=cherokee \
    bluetooth.profile.gatt.enabled=true \
    bluetooth.profile.a2dp.source.enabled=true \
    bluetooth.profile.hfp.hf.enabled=true \
    bluetooth.profile.hfp.ag.enabled=true \
    bluetooth.profile.avrcp.target.enabled=true \
    bluetooth.profile.hid.host.enabled=true \
    bluetooth.profile.opp.enabled=true

# Relay can register the phone's HFP account before its audio path is ready.
# Leave incoming HF audio on the phone until the PCM mapping is verified.
PRODUCT_SYSTEM_PROPERTIES += bluetooth.headset_client.initial_audio_route.enabled=false

# The PM6150 vibrator uses the LED interface, without a PAL audio client.
PRODUCT_PACKAGES += vendor.qti.hardware.vibrator.service
PRODUCT_COPY_FILES += \
    vendor/qcom/opensource/vibrator/aidl/HapticsPolicyOL.xml:$(TARGET_COPY_OUT_VENDOR)/etc/HapticsPolicy.xml \
    vendor/qcom/opensource/vibrator/excluded-input-devices.xml:$(TARGET_COPY_OUT_VENDOR)/etc/excluded-input-devices.xml \
    device/lenovo/J706F/configs/peripherals/init.j706f.vibrator.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.vibrator.rc

# base_vendor.mk selects the 32-bit OMX service for shipping API 29.
# It opens the plugin and codec implementations at runtime.
PRODUCT_PACKAGES += \
    libstagefrighthw \
    libOmxCore \
    libOmxVdec \
    libOmxVenc

# Select SM6150 video descriptors directly. The standalone CAF product.mk
# assumes a different checkout layout and also selects an ODM/C2 provider.
PRODUCT_COPY_FILES += \
    device/lenovo/J706F/configs/peripherals/mediacodec.policy:$(TARGET_COPY_OUT_VENDOR)/etc/seccomp_policy/mediacodec.policy \
    hardware/qcom-caf/sm8150/media/conf_files/sm6150/media_codecs.xml:$(TARGET_COPY_OUT_VENDOR)/etc/media_codecs.xml \
    hardware/qcom-caf/sm8150/media/conf_files/sm6150/system_properties.xml:$(TARGET_COPY_OUT_VENDOR)/etc/system_properties.xml

# The S630601 CamX stack uses the 64-bit legacy provider.
PRODUCT_PACKAGES += \
    android.hardware.camera.provider@2.4-service_64 \
    android.hardware.camera.provider@2.4-impl

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.camera.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.camera.xml \
    frameworks/native/data/etc/android.hardware.camera.front.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.camera.front.xml \
    frameworks/native/data/etc/android.hardware.camera.flash-autofocus.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.camera.flash-autofocus.xml \
    frameworks/native/data/etc/android.hardware.camera.full.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.camera.full.xml \
    frameworks/native/data/etc/android.hardware.camera.raw.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.camera.raw.xml

# Android 17 searches for media_profiles_V1_0.xml by default. Let system init
# select the ROW filename without a vendor write to a platform property.
PRODUCT_SYSTEM_PROPERTIES += media.settings.xml=/vendor/etc/media_profiles_vendor.xml

# Standalone ROW GNSS. The pinned service supplies its own init rc.
PRODUCT_PACKAGES += \
    android.hardware.gnss@1.0.vendor \
    android.hardware.gnss@1.1.vendor \
    android.hardware.gnss@2.0.vendor \
    android.hardware.gnss@2.1.vendor \
    android.hardware.gnss.measurement_corrections@1.0.vendor \
    android.hardware.gnss.measurement_corrections@1.1.vendor \
    android.hardware.gnss.visibility_control@1.0.vendor \
    android.hardware.health@1.0.vendor \
    android.hardware.health@2.0.vendor \
    android.hardware.health@2.1.vendor

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.location.gps.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.location.gps.xml \
    device/lenovo/J706F/configs/peripherals/init.j706f.gnss.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.gnss.rc \
    device/lenovo/J706F/configs/peripherals/init.j706f.hw-controls.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.hw-controls.rc

# The ROW service loads fingerprint.default and the Goodix vendor extensions.
PRODUCT_PACKAGES += \
    android.hardware.biometrics.fingerprint@2.1.vendor \
    vendor.goodix.hardware.biometrics.fingerprint@2.1.vendor

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.fingerprint.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.fingerprint.xml \
    device/lenovo/J706F/configs/peripherals/init.j706f.fingerprint.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.fingerprint.rc
