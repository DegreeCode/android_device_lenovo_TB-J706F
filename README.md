# Lenovo Tab P11 Pro (`TB-J706F`) — LineageOS 24.0 Device Tree

Device tree for the **Lenovo Tab P11 Pro Wi-Fi** (`TB-J706F`, codename `J706F`), targeting **LineageOS 24.0 (Android 17)** on top of S630601 ROW firmware.

> **Status:** Active development. Back up your stock firmware and verify SHA-256 checksums before flashing. Never relock the bootloader with modified images installed.

## Hardware Specifications

| Component | Specification |
| --- | --- |
| SoC | Qualcomm Snapdragon 730G (`SM7150`, 6× Kryo 470 Silver + 2× Kryo 470 Gold) |
| GPU | Adreno 618 (OpenGL ES 3.2, Vulkan 1.1) |
| Display | 11.5" 2560 × 1600 OLED, 60 Hz, HDR10 / WCG |
| Memory | 6 GiB LPDDR4X (default 6 GiB LZ4 ZRAM, configurable up to 12 GiB) |
| Storage | 128 GiB UFS 2.1 (A/B dynamic partitions, F2FS `/data`, microSD) |
| Battery | 8400 mAh, QC 3.0 / USB-PD charging, external BQ27541 fuel gauge |
| Audio | Quad Cirrus Logic CS35L41 smart amplifiers, Dolby Atmos |
| Connectivity | Qualcomm WCN3990 Wi-Fi 5 (802.11ac), Bluetooth 4.2, GNSS, USB-C OTG / DP |
| Biometrics & Input | Goodix touchscreen + stylus, Goodix side fingerprint sensor, Pogo keyboard |
| Cameras | 13 MP main + 5 MP ultrawide rear; 8 MP front |

## Kernel & Firmware Compatibility

- **Paired manifest:** [J706F.xml](https://github.com/DegreeCode/android_local_manifests_TB-J706F/blob/next/J706F.xml)
- **Kernel target:** Revanta `4.14.357.revanta.2026.12.32` (ROM `checkvintf` release `4.14.357-revanta.2026.12.32`) with 44 signed in-tree modules and XZ ramdisk support. See [kernel build instructions](https://github.com/DegreeCode/android_kernel_lenovo_TB-J706F/blob/next/scripts/tb-j706f/README.md).
- **Stock base:** Lenovo `TB-J706F_S630601_230828_ROW_SVC` firmware. All builds pin the `vbmeta_system` rollback index to `1691193600` to avoid advancing past the stock counter.

## Build Instructions

### Prerequisites

- Synced LineageOS 24.0 source tree using [android_local_manifests_TB-J706F](https://github.com/DegreeCode/android_local_manifests_TB-J706F/tree/next)
- Unpacked S630601 ROW firmware dump (`ROW_DUMP`) containing `vendor/build.prop` and the blobs listed in [proprietary-files.txt](proprietary-files.txt)
- Python 3.11+, `libdeflate-gzip`, and `dtc` 1.7.2

### Extract Vendor Blobs & Build

Run from the Android source root with `MANIFEST_DIR` pointing to your local manifest checkout:

```bash
device=device/lenovo/J706F
kit=kernel/lenovo/sm6150/scripts/tb-j706f

# 1. Extract proprietary vendor blobs and prepare the Clang 12 kernel toolchain
python3 -B "$device/extract-files.py" "${ROW_DUMP:?}"
python3 -B "$kit/toolchain.py" "$PWD/prebuilts/revanta" --profile a17
install -Dm755 "$(command -v libdeflate-gzip)" prebuilts/revanta/tools/bin/libdeflate-gzip

# 2. Check and apply platform patches
python3 -B "${MANIFEST_DIR:?}/apply_platform.py"
python3 -B "${MANIFEST_DIR:?}/apply_platform.py" --apply

# 3. Configure environment and build
export BUILD_USERNAME=builder BUILD_HOSTNAME=j706f.local
source build/envsetup.sh
source vendor/lineage/vars/aosp_target_release
lunch "lineage_J706F-${aosp_target_release}-userdebug"
m otapackage
```

For release signing, keep `vendor/lineage-priv/keys` outside the repository. To override AOSP AVB test keys, provide external `J706F_AVB_ROOT_KEY` (RSA-4096) and `J706F_AVB_SYSTEM_KEY` (RSA-2048) paths while keeping `--system-rollback 1691193600`.

## Device Features

- **Device Settings Apps:**
  - `RevantaDolby` (`io.github.degreecode.revanta.dolby`): **Settings → Sound → Dolby Atmos** with profiles and a 20-band graphic equalizer.
  - `RevantaTuning` (`io.github.degreecode.revanta.tuning`): **Settings → System → RAM expansion** (LZ4 ZRAM 2–12 GiB, default 6 GiB) and **Settings → Sound → Volume steps**.
- **Quad-Speaker Rotation:** Direct CS35L41 DSP channel-balance rotation across all 4 display orientations while keeping factory speaker calibration read-only.
- **Power & Performance:** `schedutil` governor (`up_rate_limit_us` 500 µs; `down_rate_limit_us` 8000 µs Little / 10000 µs Gold), `libperfmgr` interaction/placement hints (`INTERACTION_PLACEMENT` holds Big 806.4 MHz and `schedtune.boost=1` up to 720 ms without pinning the Little cluster), SurfaceFlinger 60 Hz 1/4 ms phase offsets, and optional 40–60% battery charge limit (`persist.vendor.j706f.battery.protect=1`).
- **Userfaultfd GC & Wi-Fi:** Enables ART userfaultfd GC via kernel backports; Wi-Fi HAL loads signed `wlan.ko` on demand.

## GApps Installation & A/B OTA Preservation

Standard ROM ZIPs do not bundle Google apps. Root `vbmeta` uses `--flags 1` (`HASHTREE_DISABLED`) and the A/B payload invokes `backuptool_postinstall.sh` so `addon.d` packages survive OTA updates:

1. Flash the ROM OTA ZIP (`lineage-24.0-*-J706F.zip`) via TWRP or Lineage Recovery (`adb sideload`).
2. Reboot to **Lineage Recovery** on the updated slot.
3. Select **Apply update → Apply from ADB** and sideload an Android 17 (SDK 37, `arm64`) GApps package (confirm the add-on signature prompt), then reboot to Android.

Subsequent ROM updates applied via TWRP, ADB Sideload, or Android Updater automatically preserve GApps via `/system/addon.d/`.

## Offline Verification

Run standalone host unit tests from the device tree directory:

```bash
python3 -B -m unittest discover -v -s tests
```

To verify stock ROW image hashes or run full Android build/kernel/OTA verifiers from the Android build root:

```bash
# Check stock ROW service ZIP
python3 -IB device/lenovo/J706F/tools/d5/stock.py "$ROW_ZIP"

# Build reference kernel config and verify boot/vendor/VINTF images
ref="$PWD/out/j706f-reference"
(
    export TOOLCHAIN_ROOT="$PWD/prebuilts/revanta/tools"
    export REVANTA_YEAR=2026 REVANTA_MONTH=12 REVANTA_BUILD=32 RELEASE_SEP=-
    export A17_STAGE=fcm7 DT_PROFILE=row WLAN_MODE=m AUDIO_MODE=m AMP_MODE=m
    export BOOT_AUDIT=n AUDIO_DIAG=n CFI_PERMISSIVE=n LOCKDEP_TEST=n
    "$kit/build.sh" --a17 "$ref" dtbs
)
config="$ref/out-wlan-module/.config"
bash "$device/tools/d5/verify_boot.sh" "$config" "$ref/image-report"
```

For final signed target-files and OTA verification (`boot.py`, `partitions.py`, `package.py`), build the standard Android host tools (`build_super_image`, `lpmake`, `lpdump`, `simg2img`, `debugfs`, `checkvintf`, `check_target_files_vintf`, `apexd_host`, `check_ota_package_signature`, `delta_generator`, `ota_extractor`) and supply the trusted AVB public key SHA-256 digests and OTA certificate.

## License & Security

- Licensed under the [Apache License 2.0](LICENSE). Third-party notices are listed in [NOTICE](NOTICE).
- See [SECURITY.md](SECURITY.md) for vulnerability reporting and [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines.
- This repository contains no proprietary Lenovo or Qualcomm firmware binaries.
