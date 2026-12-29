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

Regenerate the vendor tree if it predates the display and speaker inputs.
The CAF display stack opens `libsdedrm.so` at runtime. The four CS35L41
amplifiers share one protection image and use separate tuning and switch
files. The ROW image supplies three switch profiles per speaker. Keep
factory calibration on the device. Verify protection on all four amplifiers
before playback. The target-files check verifies both DRM libraries and
all 17 speaker files against the ROW hashes in both the staging tree and
the expanded vendor image. Build the Android host tool with `m debugfs`
before running the check.

Use the [pinned platform revisions](tools/d5/platform-revisions.json)
from the matching local manifest. Keep the Git metadata for the
kernel and these three projects. Run the source check before lunch.
The first invocation reports the plan.
The second applies the ART and Connectivity patches, updates the CAF
display allocator, adds the AIDL interface to the normal service in
`hardware/qcom-caf/bootctrl`, and keeps the Lineage Recovery data
format override scoped to userdata.
The tool checks the 17 platform files against [the integration hashes](tools/d5/integrated.sha256).
It checks the original or integrated versions of the service rc,
`hardware/qcom-caf/sm8150/display/sdm/libs/hwc2/hwc_buffer_allocator.cpp`,
`bootable/recovery/recovery_main.cpp` and
`bootable/recovery/install/wipe_data.cpp` independently. Rerun both
commands on an existing checkout to apply only the missing edits.
Unexpected inputs and partial ART or Connectivity updates fail preflight.

The display change makes the HWC framebuffer alignment query use the
same GPU render and composer usage bits as Android 17 FramebufferSurface.
The J706F configuration requests linear GPU client targets, disables
skip-validate and composition prediction, and uses the CAF queue depth
of three. This may increase bandwidth and power use. Explicit UBWC video
formats still follow the mapper's format rules.

Rerun the integration step even on a previously patched checkout.
Rebuild both system and vendor, including `hwcomposer.qcom`. Changing
the properties alone leaves the old alignment query in place.

Android starts the Boot Control service after setting up the UFS alias
and before vold starts in early-fs. The recovery service already declares
the AIDL interface and keeps its own binary and SELinux domain. Lineage
Recovery maps shared userdata as F2FS and metadata as ext4 for the
factory reset menu. Neither entry requests automatic formatting.
The integration step also skips the J706F userdebug recovery probe for
ADB keys on userdata. Even a read-only mount can update F2FS metadata.
ADB authorization stays in effect. An explicit reset erases both
shared volumes, including data used by the other slot. Rebuild recovery
after integrating the sources and check the packaged ramdisk with
`tools/d5/boot.py`.

```bash
device=device/lenovo/J706F
kit=kernel/lenovo/sm6150/scripts/tb-j706f
python3 -B "$device/extract-files.py" "${ROW_DUMP:?}"
python3 -B "$kit/toolchain.py" "$PWD/prebuilts/revanta" --profile a17
install -Dm755 "$(command -v libdeflate-gzip)" prebuilts/revanta/tools/bin/libdeflate-gzip
python3 -IB "$device/tools/d5/integrate_sources.py"
python3 -IB "$device/tools/d5/integrate_sources.py" --apply
python3 -IB "$device/tools/d5/fbe.py"
export BUILD_USERNAME=builder BUILD_HOSTNAME=builder
source build/envsetup.sh
source vendor/lineage/vars/aosp_target_release
lunch "lineage_J706F-${aosp_target_release}-userdebug"
m kernel dtbimage vendorimage
```

The Lineage kernel task installs signed modules under
`vendor/lib/modules`. Its `modules.load` starts 32 audio modules, including
the Cirrus DSP library and amplifier driver. The Wi-Fi HAL loads
`wlan.ko` separately. Leave the other 11 modules on demand.

Keep the Wi-Fi service, `libwifi-hal.so`, compiled vendor policy, file
contexts and kernel modules from the same product build. Only
`/vendor/lib/modules/wlan.ko` carries the dedicated driver type.
The image builder must apply that label to the inode. Copying a module
over a file in a previously assembled image can keep an old label.

The product enables userfaultfd GC because the kernel provides
userfaultfd and MREMAP_DONTUNMAP. ART still checks runtime support and
probes MOVE on Revanta before using it. Keep the source-built Tethering
APEX and its J706F BPF objects together. The platform BPF loader remains
at its pinned revision.

The API 29 adoptable-storage filename setting uses AES-256-CTS. Internal
storage keeps the ROW UFS fstab, including the separate `wrappedkey`
flag on `/data`. Android 17 vold's v1 path consults the metadata entry
for the legacy wrapped-key choice. Its static selection does not confirm
the key format or CE/DE compatibility on an existing tablet.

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

### Checking two DTBO copies in target-files

Use the final `IMAGES/dtbo.img` for the signed chain and OTA. When
`PREBUILT_IMAGES/dtbo.img` has a different hash, run `package.py` with
both reports and the matching Android source root. The checker requires
the pinned avbtool, verifies each salted hash and compares the complete
table, padding, properties and AVB layout. Only the salt, digest and
their derived lengths may differ. Other conflicting images fail.

Run these checks on a host with the Android tools, the full AVB report
and the independently trusted OTA certificate. For the fault tests,
use a target-files archive containing the differently salted pair.

```bash
python3 -IB "$device/tools/d5/package.py" --target-files "$target_files" \
  --boot-report "$ref/image-report/boot.json" --partition-report "$ref/avb.json" \
  --ota "$ota" --certificate "$ota_public_cert"
python3 -IB "$device/tests/check_dtbo_pair.py" --target-files "$target_files" \
  --partition-report "$ref/avb.json"
```

## Platform checks

Build the matching Android components on the same checkout. The HAL-only
check covers the installed ELF files, Soong variables, file contexts and
compiled policy. The full check also validates the signed kernel modules.

```bash
m libwifi-hal android.hardware.wifi-service precompiled_sepolicy \
  vendor_file_contexts sepolicy_neverallows checkpolicy
python3 -IB "$device/tools/d5/wifi.py" --hal-only
m libart vold netd.o offload.o netd@j706f.o offload@j706f.o \
  netbpfload libnetd_updatable bpfRingbufProg.bpf
python3 -IB "$device/tools/d5/verify_connectivity.py" --staged
```

The staging check only examines native binaries and BPF objects. Check the
installed Tethering package and loader configuration separately.

```bash
m com.android.tethering mainline_tethering_platform_components bpfloader \
  deapexer debugfs fsck.erofs
python3 -IB "$device/tools/d5/verify_connectivity.py"
```

Use the following checks once the corresponding product, ramdisk and
active APEX staging directories have been built. Keep kernel metadata
checks enabled and preserve the original shipping API level.

```bash
m check-vintf-all checkvintf
product="$ANDROID_PRODUCT_OUT"
python3 -IB "$device/tools/d5/wifi.py"
python3 -IB "$device/tools/d5/fbe.py" --product "$product"
python3 -IB "$device/tools/d5/vintf.py" --product "$product" \
  --config "$product/obj/KERNEL_OBJ/.config" --probe-parser --json "$ref/vintf.json"
```

These offline checks cannot establish runtime HAL availability, boot
compatibility, data migration or OTA safety.
