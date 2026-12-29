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
    bluetooth.profile.avrcp.target.enabled=true \
    bluetooth.profile.hid.host.enabled=true \
    bluetooth.profile.opp.enabled=true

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
    frameworks/native/data/etc/android.hardware.camera.front.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.camera.front.xml
