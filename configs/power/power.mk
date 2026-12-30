# SPDX-License-Identifier: Apache-2.0

# QTI Health owns battery reporting and charger mode. Keep the optional
# Lineage Health HAL absent until a charging control provider is validated.
# A declared IChargingControl with no modes crashes phase 1000 on Lineage 24.
$(call inherit-product, vendor/qcom/opensource/healthd-ext/health-vendor-product.mk)

# Each service installs its own init rc and AIDL VINTF fragment. The CAF board
# configuration selects the legacy UM thermal HAL and its sysfs backend.
PRODUCT_PACKAGES += \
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

PRODUCT_SYSTEM_PROPERTIES += ro.charger.enable_suspend=1

PRODUCT_COPY_FILES += \
    device/lenovo/J706F/configs/power/init.j706f.hvdcp.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.j706f.hvdcp.rc

PRODUCT_VENDOR_PROPERTIES += persist.vendor.chg.max_volt_mv=11000
