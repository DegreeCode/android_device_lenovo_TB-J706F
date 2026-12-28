#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run from the Android source root after building the J706F boot group.
# Verify packaging independently of the later, whole-product VINTF check.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then
    echo "Usage: $0 INDEPENDENT_A17_CONFIG NEW_REPORT_DIRECTORY" >&2
    exit 2
fi
ref=$(realpath -e "$1")
report=$(realpath -m "$2")
tools=$(cd "$(dirname "$0")" && pwd -P)
device=$(cd "$tools/../.." && pwd -P)
kernel=kernel/lenovo/sm6150
out=${OUT_DIR:-out}
product=$out/target/product/J706F
obj=$product/obj/KERNEL_OBJ
mode=${J706F_WLAN_MODE:-y}
[[ "$mode" == y || "$mode" == m ]]
export PATH="$(realpath -e "$out/host/linux-x86/bin"):$PATH"
test -f "$obj/.config"
mkdir -- "$report"
python3 -IB "$device/configs/kernel/verify_config.py" --profile "$mode" \
    --reference "$ref" "$obj" >"$report/config.json"
release=$(cat "$obj/include/config/kernel.release")
cmp "$product/kernel" "$obj/arch/arm64/boot/Image.gz"
gzip -dc "$product/kernel" | cmp - "$obj/arch/arm64/boot/Image"
python3 -B "$kernel/scripts/tb-j706f/row.py" verify "$obj" --revanta "$release" \
    --wlan "$mode" --audio "$mode" --amps n --stage net >"$report/row.log"
python3 -IB "$device/configs/kernel/verify_modules.py" --profile "$mode" --negative-tests \
    --modules "$product/vendor/lib/modules" "$obj" >"$report/modules.json"
python3 -IB "$tools/dt.py" --product-out "$product" --report "$report/dt.json"
python3 -IB "$tools/boot.py" --product "$product" --json "$report/boot.json"
python3 -IB "$tools/partitions.py" --images "$product" --avbtool external/avb/avbtool.py \
    --boot-only >"$report/footers.json"
(cd "$product" && sha256sum boot.img recovery.img dtb.img dtbo.img kernel \
    obj/KERNEL_OBJ/.config vendor/lib/modules/*.ko) >"$report/images.sha256"
(cd "$report" && sha256sum config.json modules.json dt.json boot.json footers.json \
    images.sha256 row.log >checks.sha256)
printf 'J706F boot group verified. Full AVB chain, VINTF, OTA and hardware are outside this check.\n'
