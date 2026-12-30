# SPDX-License-Identifier: Apache-2.0

PRODUCT_VENDOR_PROPERTIES += wifi.interface=wlan0
PRODUCT_VENDOR_PROPERTIES += wifi.direct.interface=p2p0

# Each AIDL service supplies its own VINTF fragment and init service.
PRODUCT_PACKAGES += \
    android.hardware.wifi-service \
    hostapd \
    wpa_supplicant \
    wpa_supplicant.conf

PRODUCT_PACKAGES += \
    WifiResJ706F \
    init.J706F.wifi.rc \
    j706f_wifi_ini_symlink \
    j706f_wifi_mac_symlink

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.wifi.direct.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.direct.xml \
    frameworks/native/data/etc/android.hardware.wifi.passpoint.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.passpoint.xml \
    device/lenovo/J706F/configs/wifi/p2p_supplicant_overlay.conf:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/p2p_supplicant_overlay.conf \
    device/lenovo/J706F/configs/wifi/wpa_supplicant_overlay.conf:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/wpa_supplicant_overlay.conf
