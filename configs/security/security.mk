# SPDX-License-Identifier: Apache-2.0

# Replace the stock Widevine rc, which starts an unavailable migration script.
PRODUCT_COPY_FILES += \
    device/lenovo/J706F/configs/security/init.J706F-security.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.J706F-security.rc \
    device/lenovo/J706F/configs/security/init.j706f.widevine.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.widevine.rc

# The ROW ClearKey and Widevine services link all four HIDL revisions.
PRODUCT_PACKAGES += \
    android.hardware.drm@1.0.vendor \
    android.hardware.drm@1.1.vendor \
    android.hardware.drm@1.2.vendor \
    android.hardware.drm@1.3.vendor \
    libcrypto_j706f_wv_shim

PRODUCT_VENDOR_PROPERTIES += drm.service.enabled=true
