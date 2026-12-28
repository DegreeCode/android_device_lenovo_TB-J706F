# SPDX-License-Identifier: Apache-2.0

# Panel brightness and dual-role port control. Each service supplies its
# own init and VINTF fragment. USB gadget composition is independent.
PRODUCT_PACKAGES += \
    android.hardware.light-service.lineage \
    android.hardware.usb@1.3-service.dual_role_usb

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
    hardware/qcom-caf/sm8150/media/conf_files/sm6150/media_codecs.xml:$(TARGET_COPY_OUT_VENDOR)/etc/media_codecs.xml \
    hardware/qcom-caf/sm8150/media/conf_files/sm6150/system_properties.xml:$(TARGET_COPY_OUT_VENDOR)/etc/system_properties.xml
