# Lenovo Tab P11 Pro (TB-J706F)

LineageOS 24.0 (Android 17) device tree for the Wi-Fi model, codename `J706F`.

**Development only. Do not flash.** Kernel compatibility, data encryption and recovery safeguards remain unverified.

## Build

Use a LineageOS 24.0 checkout with this tree at `device/lenovo/J706F` and Revanta 4.14.357 (`62766fe6e`) at `kernel/lenovo/sm6150`.

Set `ROW_DUMP` to the unpacked S630601 ROW firmware directory containing `vendor/build.prop` and the files in [proprietary-files.txt](proprietary-files.txt). Run the extractor once with Python 3.11 or newer. It requires an empty or absent `vendor/lenovo/J706F` directory.

Run from the Android source root.

```bash
python3 -B device/lenovo/J706F/extract-files.py "${ROW_DUMP:?}"
python3 -B kernel/lenovo/sm6150/scripts/tb-j706f/toolchain.py "$PWD/prebuilts/revanta"
export BUILD_USERNAME=builder BUILD_HOSTNAME=builder
source build/envsetup.sh
source vendor/lineage/vars/aosp_target_release
lunch "lineage_J706F-${aosp_target_release}-userdebug"
m bootimage recoveryimage dtboimage vendorimage
```
