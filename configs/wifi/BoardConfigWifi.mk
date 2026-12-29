# SPDX-License-Identifier: Apache-2.0

# WCN3990 on ICNSS/SNOC. The Lineage CAF board config supplies qcwcn.
BOARD_WLAN_DEVICE := qcwcn
# Match the WCN3990 dynamic concurrency matrix's mode ID from the first
# configureChip call. Keep one station with P2P, or a standalone AP.
WIFI_HAL_INTERFACE_COMBINATIONS := {{{STA}, 1}, {{P2P}, 1}}, {{{AP}, 1}}
BOARD_HOSTAPD_DRIVER := NL80211
BOARD_HOSTAPD_PRIVATE_LIB := lib_driver_cmd_$(BOARD_WLAN_DEVICE)
BOARD_WPA_SUPPLICANT_DRIVER := NL80211
BOARD_WPA_SUPPLICANT_PRIVATE_LIB := lib_driver_cmd_$(BOARD_WLAN_DEVICE)
# This legacy-named switch installs the AIDL supplicant service's init RC.
WIFI_HIDL_UNIFIED_SUPPLICANT_SERVICE_RC_ENTRY := true
WIFI_DRIVER_STATE_CTRL_PARAM := "/dev/wlan"
WIFI_DRIVER_STATE_ON := "ON"
WIFI_DRIVER_STATE_OFF := "OFF"

# The Android product always pairs the signed wlan.ko with modular audio.
J706F_WLAN_MODE ?= m
ifneq ($(J706F_WLAN_MODE),m)
    $(error J706F requires the modular ROW kernel)
endif
TARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/configs/wifi/module.config
# Only libwifi-hal manages the module. Never also insert it from init.
WIFI_DRIVER_MODULE_NAME := "wlan"
WIFI_DRIVER_MODULE_PATH := "/vendor/lib/modules/wlan.ko"
