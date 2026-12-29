# SPDX-License-Identifier: Apache-2.0

# QTI Health owns battery reporting and charger mode. Keep the optional
# Lineage Health HAL absent until a charging control provider is validated.
# A declared IChargingControl with no modes crashes phase 1000 on Lineage 24.
$(call inherit-product, vendor/qcom/opensource/healthd-ext/health-vendor-product.mk)

# Each service installs its own init rc and AIDL VINTF fragment. The CAF board
# configuration selects the legacy UM thermal HAL and its sysfs backend.
PRODUCT_PACKAGES += \
    android.hardware.power-service-qti \
    android.hardware.thermal-service.qti

# The pinned sm6150 XML is byte-identical to ROW S630601.
PRODUCT_COPY_FILES += \
    vendor/qcom/opensource/power/config/sm6150/powerhint.xml:$(TARGET_COPY_OUT_VENDOR)/etc/powerhint.xml
