# Lenovo Tab P11 Pro (TB-J706F)

LineageOS 24.0 (Android 17) device tree for the S630601 ROW Wi-Fi model,
codename `J706F`.

**Development only. Do not flash.** Android 17 boot, encryption, recovery
safeguards and full product compatibility still need device validation.

Development builds pin the `vbmeta_system` rollback index to S630601 ROW
(`1691193600`). This index cannot distinguish older builds with the same
value. It does not reset device counters or guarantee stock boot after relocking.

Keep a separate copy of the original S630601 ROW service ZIP. Check its
SHA-256 before testing. Optionally pass `--images DIR` for the nine original
unpacked OS images, including the four reconstructed logical images.

```bash
python3 -IB device/lenovo/J706F/tools/d5/stock.py "$ROW_ZIP"
```

This checks files only. It cannot establish the tablet's original region,
slot state, stored rollback counters or access to encrypted data. Never
relock with modified images installed. Expect data loss on relocking.

## Kernel inputs

Use the paired revisions from
[J706F.xml](https://github.com/DegreeCode/android_local_manifests_TB-J706F/blob/next/J706F.xml).
The device tree lives at `device/lenovo/J706F`. The kernel source at
`kernel/lenovo/sm6150` is Revanta `4.14.357.revanta.2026.12.25`
(`6388303936e1`). The ROM uses the release string
`4.14.357-revanta.2026.12.25` for checkvintf and adds XZ decompression
for the ROW boot and recovery ramdisks. Use a clean output directory
when changing kernel profiles. Build all 44 signed modules with this
kernel. Modules from stock ROW, ZUI or the standalone release are incompatible.

Install the [kernel build prerequisites](https://github.com/DegreeCode/android_kernel_lenovo_TB-J706F/blob/4.14.357.revanta.2026.12.25/scripts/tb-j706f/PHASE4.md)
including `libdeflate-gzip` and dtc 1.7.2. The packaging rule uses
the kernel tree's Phase 4 compressor when the standard gzip stream
exceeds the 16,744,448 bytes available before the ramdisk. Both boot
and recovery use the same checked payload.

## Build

Set `ROW_DUMP` to the unpacked S630601 ROW firmware directory containing
`vendor/build.prop` and the files in [proprietary-files.txt](proprietary-files.txt).
Run the extractor once with Python 3.11 or newer. It requires an empty
or absent `vendor/lenovo/J706F` directory. Run from the Android source root.
Apply the Connectivity patches once to a clean checkout at `7c04d866538e`.

```bash
device=device/lenovo/J706F
kit=kernel/lenovo/sm6150/scripts/tb-j706f
python3 -B "$device/extract-files.py" "${ROW_DUMP:?}"
python3 -B "$kit/toolchain.py" "$PWD/prebuilts/revanta" --profile a17
install -Dm755 "$(command -v libdeflate-gzip)" prebuilts/revanta/tools/bin/libdeflate-gzip
bash "$kit/lineage24/integrate.sh" packages/modules/Connectivity --check
bash "$kit/lineage24/integrate.sh" packages/modules/Connectivity --apply
export BUILD_USERNAME=builder BUILD_HOSTNAME=builder
source build/envsetup.sh
source vendor/lineage/vars/aosp_target_release
lunch "lineage_J706F-${aosp_target_release}-userdebug"
m kernel dtbimage
```

The Lineage kernel task installs signed modules under
`vendor/lib/modules`. Its `modules.load` starts 32 audio modules, including
the Cirrus DSP library and amplifier driver. The Wi-Fi HAL loads
`wlan.ko` separately. Leave the other 11 modules on demand.

## Offline checks

From the same Android root, generate a separate reference configuration
from the pinned kernel. The comparison permits only the XZ dependency
changes. Use a new directory for each report.

```bash
ref="$PWD/out/j706f-reference"
(
    export TOOLCHAIN_ROOT="$PWD/prebuilts/revanta/tools"
    export REVANTA_YEAR=2026 REVANTA_MONTH=12 REVANTA_BUILD=25 RELEASE_SEP=-
    export A17_STAGE=fcm7 DT_PROFILE=row WLAN_MODE=m AUDIO_MODE=m AMP_MODE=m
    export BOOT_AUDIT=n AUDIO_DIAG=n CFI_PERMISSIVE=n LOCKDEP_TEST=n
    "$kit/build.sh" --a17 "$ref" dtbs
)
config="$ref/out-wlan-module/.config"
bash "$device/tools/d5/verify_boot.sh" --kernel-only "$config" "$ref/kernel-report"
```

This checks the linked kernel, FCM 7 configuration, raw DTB and DTBO
inputs and installed vendor modules. To check the complete image group
after the Android build, run the same verifier without `--kernel-only`.

```bash
m bootimage recoveryimage dtboimage vendorimage
bash "$device/tools/d5/verify_boot.sh" "$config" "$ref/image-report"
```

The image check looks for the CAF SCSI generic implementation in both
boot control services and checks the recovery bootdevice link rule.
Only a hardware test can confirm a slot change. For full AVB validation,
pass `--system-rollback 1691193600` to `partitions.py` independently of
the Android security patch date. Give `package.py` both the boot and
partition reports to check the final images against these settings.

The ROW image build was tested with Revanta .23. Verify the full product
with .25, including ART, APEX, SELinux and VINTF, before device testing.
