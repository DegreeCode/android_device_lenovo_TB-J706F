# SPDX-License-Identifier: Apache-2.0

# Lineage includes both hooks from build/tasks/kernel.mk.
ifndef J706F_DT_RULES_INCLUDED
J706F_DT_RULES_INCLUDED := true

# row.py calls clang.real and dtc by name. Keep the compiler used for Image.gz.
J706F_DTC ?= $(DTC)
ifneq ($(notdir $(J706F_DTC)),dtc)
    $(error J706F_DTC must point to a dtc executable)
endif

J706F_CORE_DTBS := sdmmagpie.dtb sdmmagpiep.dtb sm6150.dtb sm6150p.dtb
J706F_DTS := $(KERNEL_SRC)/arch/arm64/boot/dts/qcom
J706F_DT_TOOLS := $(KERNEL_SRC)/scripts/tb-j706f
J706F_DT_OUT := $(KERNEL_OUT)/row-trees
J706F_DT_INPUTS := $(J706F_DT_TOOLS)/row.py $(J706F_DT_TOOLS)/a17.py \
    $(J706F_DTS)/Makefile $(wildcard $(J706F_DTS)/*.dts $(J706F_DTS)/*.dtsi \
    $(J706F_DTS)/*/*.dtsi $(KERNEL_SRC)/include/dt-bindings/*/*.h)

# Lineage expands KERNEL_BIN after including the DT rules. Keep Kbuild's
# Image.gz intact and use one size-checked payload for boot and recovery.
ifneq ($(strip $(SYSTEM_KERNEL_MODULES) $(filter true,$(TARGET_KERNEL_MIXED_MODE))),)
    $(error J706F requires one signed vendor module set)
endif
ifneq ($(KERNEL_MODULES_OUT),$(TARGET_OUT_VENDOR))
    $(error J706F requires the vendor module directory)
endif
J706F_IMAGE_PACKAGER := $(TARGET_DEVICE_DIR)/configs/kernel/package_image.py
KERNEL_BIN := $(KERNEL_OUT)/row-boot/Image.gz
$(KERNEL_BIN): $(TARGET_PREBUILT_INT_KERNEL) $(J706F_IMAGE_PACKAGER) \
        $(J706F_DT_TOOLS)/phase4.py $(J706F_DT_TOOLS)/row.py $(J706F_DT_TOOLS)/a17.py
	$(hide) PATH="$(J706F_KERNEL_TOOLS)/bin:$$PATH" python3 -IB $(J706F_IMAGE_PACKAGER) \
	    $(J706F_DT_TOOLS) $(TARGET_PREBUILT_INT_KERNEL) $@

# The normal dtbs target builds merged boards. Request the four base trees
# explicitly after Kbuild finishes, then cross-check the ordered ROW payloads.
# Kati tracks both outputs so missing either one triggers a single rebuild.
$(INSTALLED_DTBIMAGE_TARGET): .KATI_IMPLICIT_OUTPUTS := $(BOARD_PREBUILT_DTBOIMAGE)
$(INSTALLED_DTBIMAGE_TARGET): $(TARGET_PREBUILT_INT_KERNEL) $(J706F_DTC) $(J706F_DT_INPUTS)
	@echo "Building J706F ROW base trees and DTBO table"
	$(call make-kernel-target,$(addprefix qcom/,$(J706F_CORE_DTBS)))
	$(hide) PATH="$(TARGET_KERNEL_CLANG_PATH)/bin:$(dir $(abspath $(J706F_DTC))):$$PATH" \
	    python3 -B $(J706F_DT_TOOLS)/row.py trees $(KERNEL_OUT) \
	        --revanta $(J706F_KERNEL_RELEASE) --wlan $(J706F_WLAN_MODE) \
	        --audio $(J706F_WLAN_MODE) --amps m --stage fcm7 --dt-profile row
	$(hide) for dtb in $(J706F_CORE_DTBS); do \
	    cmp "$(KERNEL_OUT)/arch/arm64/boot/dts/qcom/$$dtb" "$(J706F_DT_OUT)/$$dtb" || exit 1; \
	done
	$(hide) mkdir -p $(dir $@) $(dir $(BOARD_PREBUILT_DTBOIMAGE))
	$(hide) cp $(J706F_DT_OUT)/base-trees.bin $@
	$(hide) cp $(J706F_DT_OUT)/overlay-table.bin $(BOARD_PREBUILT_DTBOIMAGE)

# Recovery uses this raw table. Android adds the AVB footer to the separate
# dtbo.img copy and includes dtb.img in boot and recovery without stock RTIC.
endif
