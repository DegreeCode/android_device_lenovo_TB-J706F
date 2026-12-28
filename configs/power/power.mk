# SPDX-License-Identifier: Apache-2.0

# Android Health owns battery reporting and charger mode. The Lineage-specific
# charging extension is packaged once by the parent product.
$(call inherit-product, vendor/qcom/opensource/healthd-ext/health-vendor-product.mk)

# Do not advertise optional charge switching or bypass until the board's
# charging node and its interaction with thermal votes have been validated.
$(call soong_config_set_bool,lineage_health,charging_control_supports_toggle,false)
$(call soong_config_set_bool,lineage_health,charging_control_supports_bypass,false)

# Each service installs its own init rc and AIDL VINTF fragment. The CAF board
# configuration selects the legacy UM thermal HAL and its sysfs backend.
PRODUCT_PACKAGES += \
    android.hardware.power-service-qti \
    android.hardware.thermal-service.qti

# The pinned sm6150 XML is byte-identical to ROW S630601.
PRODUCT_COPY_FILES += \
    vendor/qcom/opensource/power/config/sm6150/powerhint.xml:$(TARGET_COPY_OUT_VENDOR)/etc/powerhint.xml
