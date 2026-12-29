#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run from the Android source root after building the J706F boot group.
# Verify packaging independently of the later, whole-product VINTF check.
set -euo pipefail
umask 077
kernel_only=false
if [[ ${1:-} == --kernel-only ]]; then
    kernel_only=true
    shift
fi
if [[ $# != 2 ]]; then
    echo "Usage: $0 [--kernel-only] INDEPENDENT_A17_CONFIG NEW_REPORT_DIRECTORY" >&2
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
mode=${J706F_WLAN_MODE:-m}
[[ "$mode" == m ]] || { echo "J706F_WLAN_MODE must be m" >&2; exit 2; }
export PATH="$(realpath -e "$out/host/linux-x86/bin"):$PATH"
test -f "$obj/.config"
mkdir -- "$report"
python3 -IB "$device/configs/kernel/verify_config.py" --profile "$mode" \
    --reference "$ref" "$obj" >"$report/config.json"
release=$(cat "$obj/include/config/kernel.release")
# The packaged Image.gz may be recompressed for the ROW load-address gap.
# Only the decompressed ARM64 Image must match Kbuild's raw output exactly.
cmp "$product/kernel" "$obj/row-boot/Image.gz"
[[ $(stat -c %s "$product/kernel") -le $((0x01000000 - 0x8000)) ]] || {
    echo "ROW kernel overlaps ramdisk" >&2
    exit 1
}
gzip -dc "$product/kernel" | cmp - "$obj/arch/arm64/boot/Image"
# Revanta checks the Kbuild install tree at modinst. Lineage stores that
# tree under PACKAGING. Expose it through a temporary view, outside the build.
modinst=$product/obj/PACKAGING/kernel_modules_intermediates
test -d "$modinst/lib/modules/$release/kernel"
view=$(mktemp -d)
trap 'find "$view" -type l -delete; rmdir "$view"' EXIT
for component in "$obj"/* "$obj"/.config; do
    [[ "${component##*/}" != modinst ]] || continue
    ln -s "$(realpath -e "$component")" "$view/${component##*/}"
done
ln -s "$(realpath -e "$modinst")" "$view/modinst"
python3 -B "$kernel/scripts/tb-j706f/row.py" verify "$view" --revanta "$release" \
    --wlan "$mode" --audio "$mode" --amps m --stage fcm7 --dt-profile row >"$report/row.log"
python3 -IB "$device/configs/kernel/verify_modules.py" --profile "$mode" --negative-tests \
    --modules "$product/vendor/lib/modules" "$obj" >"$report/modules.json"
shopt -s nullglob
modules=("$product/vendor/lib/modules"/*.ko)
[[ ${#modules[@]} == 44 ]] || { echo "Expected 44 packaged modules" >&2; exit 1; }
python3 -IB "$tools/vintf.py" --kernel-only --config "$obj/.config" \
    --release-file "$obj/include/config/kernel.release" --json "$report/fcm.json"
if "$kernel_only"; then
    python3 -IB "$tools/dt.py" --raw-only --product-out "$product" --report "$report/dt.json"
    (cd "$product" && sha256sum kernel dtb.img obj/DTBO_OBJ/arch/arm64/boot/dtbo.img \
        obj/KERNEL_OBJ/.config vendor/lib/modules/*.ko vendor/lib/modules/modules.{load,dep}) \
        >"$report/images.sha256"
    (cd "$report" && sha256sum config.json modules.json dt.json fcm.json \
        images.sha256 row.log >checks.sha256)
    echo "J706F kernel, modules and raw ROW device trees verified"
    exit 0
fi
python3 -IB "$tools/dt.py" --product-out "$product" --report "$report/dt.json"
python3 -IB "$tools/boot.py" --product "$product" --variant "${TARGET_BUILD_VARIANT:-userdebug}" --json "$report/boot.json"
python3 -IB "$tools/partitions.py" --images "$product" --avbtool external/avb/avbtool.py \
    --boot-only >"$report/footers.json"
(cd "$product" && sha256sum boot.img recovery.img dtb.img dtbo.img kernel \
    obj/KERNEL_OBJ/.config vendor/lib/modules/*.ko) >"$report/images.sha256"
(cd "$report" && sha256sum config.json modules.json dt.json fcm.json boot.json footers.json \
    images.sha256 row.log >checks.sha256)
printf 'J706F boot group verified. Full AVB chain, VINTF, OTA and hardware are outside this check.\n'
