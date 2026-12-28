# SPDX-License-Identifier: Apache-2.0
# API 29 vold defaults to HEH on adoptable storage. Select the filename
# cipher supported by this kernel. Internal storage keeps the ROW fstab.
PRODUCT_SYSTEM_PROPERTIES += ro.crypto.volume.filenames_mode=aes-256-cts
