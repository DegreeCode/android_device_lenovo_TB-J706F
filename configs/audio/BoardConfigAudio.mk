# SPDX-License-Identifier: Apache-2.0

# Revanta uses paired Wi-Fi/audio profiles. Select after BoardConfigWifi.mk.
ifeq ($(J706F_WLAN_MODE),y)
    TARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/configs/audio/builtin.config
else ifeq ($(J706F_WLAN_MODE),m)
    TARGET_KERNEL_CONFIG_EXT += $(DEVICE_PATH)/configs/audio/module.config
    # Lineage writes this list to /vendor/lib/modules/modules.load. The Wi-Fi
    # HAL loads wlan.ko independently. Keep all ROW 4.14.190 modules out.
    BOARD_VENDOR_KERNEL_MODULES_LOAD := \
        wglink_dlkm.ko q6_pdr_dlkm.ko q6_notifier_dlkm.ko snd_event_dlkm.ko \
        apr_dlkm.ko adsp_loader_dlkm.ko q6_dlkm.ko usf_dlkm.ko \
        pinctrl_wcd_dlkm.ko pinctrl_lpi_dlkm.ko swr_dlkm.ko swr_ctrl_dlkm.ko \
        platform_dlkm.ko native_dlkm.ko hdmi_dlkm.ko wcd_spi_dlkm.ko \
        stub_dlkm.ko wcd_core_dlkm.ko wcd9xxx_dlkm.ko wsa881x_dlkm.ko \
        mbhc_dlkm.ko wcd934x_dlkm.ko bolero_cdc_dlkm.ko wsa_macro_dlkm.ko \
        va_macro_dlkm.ko rx_macro_dlkm.ko tx_macro_dlkm.ko wcd937x_dlkm.ko \
        wcd937x_slave_dlkm.ko machine_dlkm.ko
else
    $(error Select the Revanta WLAN profile before the audio profile)
endif

TARGET_FS_CONFIG_GEN += $(DEVICE_PATH)/configs/audio/config.fs
