# SPDX-License-Identifier: Apache-2.0

# WCN3990 on ICNSS/SNOC. The Lineage CAF board config supplies qcwcn.
BOARD_WLAN_DEVICE := qcwcn
BOARD_HOSTAPD_DRIVER := NL80211
BOARD_HOSTAPD_PRIVATE_LIB := lib_driver_cmd_$(BOARD_WLAN_DEVICE)
BOARD_WPA_SUPPLICANT_DRIVER := NL80211
BOARD_WPA_SUPPLICANT_PRIVATE_LIB := lib_driver_cmd_$(BOARD_WLAN_DEVICE)
# This legacy-named switch installs the AIDL supplicant service's init RC.
WIFI_HIDL_UNIFIED_SUPPLICANT_SERVICE_RC_ENTRY := true
WIFI_DRIVER_STATE_CTRL_PARAM := "/dev/wlan"
WIFI_DRIVER_STATE_ON := "ON"
WIFI_DRIVER_STATE_OFF := "OFF"

# Use a clean kernel output tree when switching profiles.
J706F_WLAN_MODE ?= y
ifeq ($(J706F_WLAN_MODE),y)
    TARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/configs/wifi/builtin.config
else ifeq ($(J706F_WLAN_MODE),m)
    TARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/configs/wifi/module.config
    # Only libwifi-hal manages the module. Never also insert it from init.
    WIFI_DRIVER_MODULE_NAME := "wlan"
    WIFI_DRIVER_MODULE_PATH := "/vendor/lib/modules/wlan.ko"
else
    $(error J706F_WLAN_MODE must be y or m)
endif
