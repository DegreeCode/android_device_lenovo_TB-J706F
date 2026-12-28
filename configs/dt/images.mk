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
	        --audio $(J706F_WLAN_MODE) --amps n --stage net
	$(hide) for dtb in $(J706F_CORE_DTBS); do \
	    cmp "$(KERNEL_OUT)/arch/arm64/boot/dts/qcom/$$dtb" "$(J706F_DT_OUT)/$$dtb" || exit 1; \
	done
	$(hide) mkdir -p $(dir $@) $(dir $(BOARD_PREBUILT_DTBOIMAGE))
	$(hide) cp $(J706F_DT_OUT)/base-trees.bin $@
	$(hide) cp $(J706F_DT_OUT)/overlay-table.bin $(BOARD_PREBUILT_DTBOIMAGE)

# Recovery uses this raw table. Android adds the AVB footer to the separate
# dtbo.img copy and includes dtb.img in boot and recovery without stock RTIC.
endif
