# SPDX-License-Identifier: Apache-2.0

# QTI Health owns battery reporting and charger mode. Lineage Health adds
# IChargingControl limit/bypass and IFastCharge on the PM6150 SMB5 nodes.
$(call inherit-product, vendor/qcom/opensource/healthd-ext/health-vendor-product.mk)

$(call soong_config_set,lineage_health,charging_control_charging_path,/sys/class/power_supply/battery/charging_enabled)
$(call soong_config_set,lineage_health,charging_control_charging_enabled,1)
$(call soong_config_set,lineage_health,charging_control_charging_disabled,0)
$(call soong_config_set_bool,lineage_health,charging_control_supports_bypass,true)
$(call soong_config_set_bool,lineage_health,charging_control_supports_toggle,true)
$(call soong_config_set_bool,lineage_health,charging_control_supports_deadline,false)
$(call soong_config_set_bool,lineage_health,charging_control_supports_limit,false)
$(call soong_config_set,lineage_health,fast_charge_node,/sys/class/power_supply/battery/fast_charge_mode)
$(call soong_config_set,lineage_health,fast_charge_value_none,0)
$(call soong_config_set,lineage_health,fast_charge_value_fast_charge,1)
$(call soong_config_set,lineage_health,fast_charge_value_super_fast_charge,2)

# Each service installs its own init rc and AIDL VINTF fragment. The CAF board
# configuration selects the legacy UM thermal HAL and its sysfs backend.
PRODUCT_PACKAGES += \
    vendor.lineage.health-service.default \
    android.hardware.power-service.lineage-libperfmgr \
    android.hardware.thermal-service.qti

# The proprietary perf daemon is absent. Use bounded boosts with the
# board's actual CPU policy nodes and leave thermal and max clocks alone.
PRODUCT_SOONG_NAMESPACES += \
    hardware/google/interfaces \
    hardware/google/pixel/power-libperfmgr \
    hardware/lineage/interfaces/power-libperfmgr
PRODUCT_COPY_FILES += \
    device/lenovo/J706F/configs/power/powerhint.json:$(TARGET_COPY_OUT_VENDOR)/etc/powerhint.json \
    device/lenovo/J706F/configs/power/init.j706f.power.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.power.rc

# This panel has no display idle_state node. In the timed fallback the
# Lineage interaction handler overrides the durations in powerhint.json.
# A long fling starts both hints together. INTERACTION wins for up to
# 240 ms. The lower floors in INTERACTION_PLACEMENT then cover rendering
# and composition until at most 720 ms from the original request.
PRODUCT_VENDOR_PROPERTIES += \
    vendor.powerhal.disp.idle_support=false \
    vendor.powerhal.interaction.offset=0 \
    vendor.powerhal.interaction.min=120 \
    vendor.powerhal.interaction.max=240

PRODUCT_SYSTEM_PROPERTIES += ro.charger.enable_suspend=1

PRODUCT_COPY_FILES += \
    device/lenovo/J706F/configs/power/init.j706f.hvdcp.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.hvdcp.rc

PRODUCT_VENDOR_PROPERTIES += persist.vendor.chg.max_volt_mv=11000
