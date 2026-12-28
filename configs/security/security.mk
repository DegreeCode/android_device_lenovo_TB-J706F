# SPDX-License-Identifier: Apache-2.0

# The extracted ROW service rc files own all daemon starts. Only the storage
# directory was created by the stock board rc instead of a service rc.
PRODUCT_COPY_FILES += \
    device/lenovo/J706F/configs/security/init.J706F-security.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.J706F-security.rc
