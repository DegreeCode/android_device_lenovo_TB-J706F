# SPDX-License-Identifier: Apache-2.0

# Each AIDL service supplies its own VINTF fragment and init service.
PRODUCT_PACKAGES += \
    android.hardware.wifi-service \
    hostapd \
    wpa_supplicant \
    wpa_supplicant.conf

PRODUCT_PACKAGES += \
    init.J706F.wifi.rc \
    j706f_wifi_ini_symlink \
    j706f_wifi_mac_symlink
