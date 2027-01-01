# Lenovo Tab P11 Pro (TB-J706F)

LineageOS 24.0 (Android 17) device tree for the S630601 ROW Wi-Fi model,
codename `J706F`.

**Development only. Do not flash.** Android 17 boot, encryption, recovery
safeguards and full product compatibility still need device validation.

All builds permanently pin the `vbmeta_system` rollback index to S630601 ROW
(`1691193600`). This prevents advancing past the stock counter, cannot
distinguish older builds with the same value, and does not reset device
counters or guarantee stock boot after relocking.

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
`kernel/lenovo/sm6150` targets Revanta `4.14.357.revanta.2026.12.32`.
The ROM uses the release string
`4.14.357-revanta.2026.12.32` for checkvintf and adds XZ decompression
for the ROW boot and recovery ramdisks. Keep `CONFIG_PSTORE_PMSG=y`
alongside production ramoops for persistent userspace logs.
Use a clean output directory when changing kernel profiles. Build all
44 signed modules with this kernel. Modules from stock ROW, ZUI or the standalone release are incompatible.

Install the [kernel build prerequisites](https://github.com/DegreeCode/android_kernel_lenovo_TB-J706F/blob/next/scripts/tb-j706f/PHASE4.md)
including `libdeflate-gzip` and dtc 1.7.2. The packaging rule uses
the kernel tree's Phase 4 compressor when the standard gzip stream
exceeds the 16,744,448 bytes available before the ramdisk. Both boot
and recovery use the same checked payload.

## Build

Set `ROW_DUMP` to the unpacked S630601 ROW firmware directory containing
`vendor/build.prop` and the files in [proprietary-files.txt](proprietary-files.txt).
Run the extractor once with Python 3.11 or newer. It requires an empty
or absent `vendor/lenovo/J706F` directory. Run from the Android source root.

Regenerate the vendor tree for the S630601 remote storage input. Extraction
checks the original executable and the output hash after redirecting its
partition paths to tmpfs. The device stages four modem partitions using
read-only descriptors at boot. The serving process can change its private
RAM files only. Those changes do not survive reboot. Do not use an
unmodified server in this configuration. Starting the modem without a
registered remote filesystem server previously triggered the modem watchdog
and a system panic. Keep the CNSS and peripheral votes gated on the local
QMI registration. The local QRTR file service supplies WLAN firmware.
The Wi-Fi HAL owns module loading. Its initial station/P2P or AP interface
combinations use the same chip mode ID as the driver's dynamic matrix.
The station-only supplicant overlay keeps the vendor AIDL service from
registering wlan0 as its P2P management interface.

At post-fs-data the sensor service seeds an encrypted device-local registry
under /data/vendor/j706f-sensors and reuses its S630601 generation on reboot.
A bind mount covers the registry directory, including its temporary file.
If the encryption policy cannot be read or staging fails, the service tries
a temporary RAM copy. The factory persist mount remains read-only.
Modem state remains volatile. A diagnostic helper reports only differing
byte and sector counts relative to the originals, never file contents. Speaker initialization reads each channel's factory
record locally. It validates all four words before loading CAL_R and checks
the mixer readback. It never substitutes a calibration or enables the
amplifiers. All four amplifiers keep ASPRX1 on slot 0 (left) and ASPRX2 on
slot 1 (right), matching the ROW mixer defaults; DSP1X CH_BAL selects right
on channels 1 and 3 and left on 2 and 4 at startup. At boot completion
the helper verifies both slots and preserves every complete rotation
mask. The audio HAL reads all four controls before changing orientation
and attempts to restore a previous valid route if a channel fails
readback. This does not change amplifier gain or factory calibration.

The normal QTI Health event loop reports physical USB input to init.
It starts `vendor.hvdcp_opti` for an attached cable, including an already
powered boot, and confirms three seconds of absence before stopping it.
This keeps charge policy alive through short PD resets and charge holds.
The health service checks for orphaned charging wake locks only after
init reports the process stopped and USB input remains absent. Apply
the updated `gauge.patch` and device init and SELinux changes together.
The target-files verifier checks the publisher and consumer in vendor.

Battery protection is off by default. Setting
`persist.vendor.j706f.battery.protect=1` starts the board service. It
samples the external BQ27541 gauge every 30 seconds while awake, stops
charging at 60% and resumes at 40%. Between thresholds it preserves the
switch state. An invalid gauge reading or setting the property to `0`
requests charging again through SMB5. On disable or shutdown the service
tries up to five times to release its vote and init issues a final restore
request. Thermal vetoes still apply. QTI Health retains battery reporting
and the service never suspends input.

The Cherokee Bluetooth HAL uses the board UART and power
device, with software A2DP through the Android Bluetooth audio provider.
Keep device-specific calibration and addresses out of the vendor tree.

The Relay development configuration enables HFP HF and AG registration.
The primary audio policy declares detachable SCO endpoints. The initial HF
audio route and CAF HFP loopback remain disabled until the ROW PCM mapping
is verified on Pearl. The optional RevantaRelayMock app simulates call
controls separately from Bluetooth audio.

The CAF display stack opens `libsdedrm.so` at runtime. The four CS35L41
amplifiers share one protection image and use separate tuning and switch
files. The ROW image supplies three switch profiles per speaker. Keep
factory calibration on the device. Verify protection on all four amplifiers
before playback. The target-files check verifies both DRM libraries and
all 17 speaker firmware and switch files, `lib/libspkrprot.so` and
`etc/mixer_paths_idp.xml` against the ROW hashes in both the staging tree and
the expanded vendor image. It also checks the internal codec map, CNSS
daemon, Bluetooth service and its dynamically loaded HALs. Build the
Android host tool with `m debugfs`
before running the check.

### Device settings apps

Both Kotlin apps use the same SettingsLib toolbar and Expressive preference
theme as LineageOS Settings. Apply `revanta_settings.patch` in the pinned
Settings project via the platform preflight. It places both audio entries
in their own category and RAM expansion under Advanced on the system page.
Run `m Settings RevantaDolby RevantaTuning` to check the three modules.
Host tests for the effect protocol and tuning
helpers need `kotlinc`, `javac` and `java` on the path.

| Module | Package | Settings pages |
| --- | --- | --- |
| RevantaDolby | `io.github.degreecode.revanta.dolby` | Sound → Dolby Atmos |
| RevantaTuning | `io.github.degreecode.revanta.tuning` | System → RAM expansion, Sound → Volume steps |

The new package names change the identity of each app. After an upgrade,
check the Dolby profile and add the Dolby quick settings tile again if it
is missing. The app does not copy the former package's private preferences.
RAM and volume selections retain their existing system property and
Settings.System keys. RAM expansion defaults to 6 GiB of LZ4 ZRAM and
offers up to 12 GiB. Restart to apply a new size or new volume steps.

The Custom Dolby profile includes a 20-band graphic equalizer using the
stock DAX center frequencies from 47 Hz to 19,688 Hz. The slider range
follows the [AOSPA client convention](https://github.com/PixelOS-AOSP/android_packages_apps_DolbyAtmos/blob/cb766d3688ed97eb14362699c239bbade33f3502/src/co/aospa/dolby/geq/ui/BandGainSlider.kt#L29-L45).
After each edit the app reads back the complete curve before storing it.
Resetting the equalizer sets all gains to zero and preserves other effects.
If an output has no readable curve, the UI offers a retry.

### Dolby compatibility

The ROW service embeds the Android 11 `AHandler` as the first 88 bytes of
its 112-byte event handler. Android 17 uses offset 96 for a diagnostic
mutex, where ROW stores its manager pointer. Sending the first message
can leave the Dolby worker repeatedly waiting on the wrong object.

Apply `dms_foundation.patch` through the local manifest and regenerate
the vendor tree. The extractor checks the original ROW hash and changes
only the direct Stagefright dependency of `lib64/libdlbdsservice.so`.
The private `libstagefright_dms_legacy.vendor` build retains the ROW
handler layout. Other media services use the regular framework build.
The package verifier checks both files against the expanded vendor image.

The platform-signed Dolby application owns one global effect for the
unlocked foreground user. It reconciles the DAP flag with the Android
engine on process and audio server startup and when playback begins.
The process stays resident, including when the UI is closed. Turning
the effect off releases its handle. No recurring timer or wake lock is
needed. Check the active output in `dumpsys media.audio_flinger` during
playback as well as the state displayed by Settings.

After boot, check the idle worker before and after toggling Dolby and
changing profiles during playback. Verify the saved profile after a
reboot and check that the worker sleeps again after playback stops.

### Power and display checks

This board lacks the display idle notification nodes used by the Lineage
power HAL. Its [timed interaction handler](https://github.com/LineageOS/android_hardware_lineage_interfaces/blob/lineage-24.0/power-libperfmgr/aidl/InteractionHandler.cpp)
overrides JSON durations. Keep the vendor properties in `power.mk` in sync
with the interaction policy. Trace the CPU frequency limits after a single
swipe as well as during a continuous scroll. A physical touch also uses the
kernel's separate 60 ms boost.

The schedutil governor uses a `down_rate_limit_us` of 8000 µs on the
Little cluster (`policy0`) and 10000 µs on the Gold cluster (`policy6`).
Both clusters keep `up_rate_limit_us` at 500 µs.

The matching Lineage power HAL patch requests `INTERACTION_PLACEMENT` for
interactions longer than the 240 ms initial boost. The two hints start
together. The higher-priority interaction keeps the initial 1,248 MHz
and 1,209.6 MHz limits. When it expires, the efficiency cluster's minimum
can return to 300 MHz because `INTERACTION_PLACEMENT` leaves `LittleMin`
untouched. It holds the performance cluster minimum at 806.4 MHz and the
top-app schedtune boost at 1. The total window is capped at 720 ms
from the request, including the initial boost. Check that a tap has no
extended window and that an isolated fling returns to 300 MHz minimum
and zero boost. Check thermal limits, UI and RenderThread deadlines,
SurfaceFlinger CPU time and display latency in the same trace.

The .32 kernel recognizes the big-cluster minima in `powerhint.json`.
With enough work in the previous WALT window it can request 1,555.2 MHz
while the minimum is 1,209.6 MHz or 1,209.6 MHz while it is 806.4 MHz.
These are governor requests. Neither adds a new minimum or extends a hint.
The load signal covers colocated tasks and can include non-rendering work.
Keep the top-app colocation setting and both minima in sync with the kernel.
Capture `power/cpu_frequency`, `power/cpu_frequency_limits` and scheduling
events to compare light and heavy frames and the return to idle.

For the Adreno 618, collect `kgsl/kgsl_pwrstats`, `kgsl/kgsl_pwrlevel`
and `power/gpu_frequency`. Check screen-off power separately
from sustained scrolling, including the ADB multicast lock state.

For standby baselines, measure with the screen off and wireless debugging
off. If the host needs to remain connected, start a fresh ADB server with
`ADB_TCP_KEEPALIVE_INTERVAL=30 adb start-server` before connecting. This
applies to TCP connections made by that server and can delay detection of
a lost connection. It does not reconfigure an already running server.
Record the transport state and report both elapsed time and time asleep
when comparing Wi-Fi wake counts.
With a Wi-Fi client connected and the display non-interactive, the framework
can release the ADB connect service's multicast lock. A second host may
discover the tablet later. Check that both display wake and last-client
disconnect restore discovery and record other active multicast locks.

### Platform integration

Set `MANIFEST_DIR` to the separate [local manifest checkout](https://github.com/DegreeCode/android_local_manifests_TB-J706F/tree/next).
Its `J706F.xml` selects the paired Git revisions. Keep their Git metadata.
Before lunch, check and apply the platform Git patches from the Android root.
They update ART, Connectivity, the CAF display allocator and empty QoS
votes, Boot Control, Lineage Recovery, SettingsLib and the sensor service.
SettingsLib reads the Wi-Fi address off the UI thread. The Multi-HAL
init service handles requests for the HIDL 2.1 sensor interface. The preflight
rejects unexpected edits to touched files and partial ART or Connectivity
updates. A repeat invocation applies only pending changes.

The display change makes the HWC framebuffer alignment query use the
same GPU render and composer usage bits as Android 17 FramebufferSurface.
The J706F configuration allows UBWC for eligible GPU client targets and
enables HWC skip-validate and SurfaceFlinger composition prediction.
It retains the CAF framebuffer queue depth of three. Explicit UBWC video
formats still follow the mapper's format rules.
At 60 Hz, the normal SurfaceFlinger phase is 4 ms after vsync. The app
wakes at 1 ms in every mode. This gives the producer about 19.67 ms and
SurfaceFlinger 12.67 ms. Early transactions and GPU composition keep the
1 ms phase for both, reserving about 15.67 ms for SurfaceFlinger. The
combined presentation target stays at 32.33 ms. Check app deadlines,
HWC submission and compositor misses together when retesting.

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
python3 -B "${MANIFEST_DIR:?}/apply_platform.py"
python3 -B "${MANIFEST_DIR:?}/apply_platform.py" --apply
python3 -IB "$device/tools/d5/fbe.py"
export BUILD_USERNAME=builder BUILD_HOSTNAME=j706f.local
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

The dual-role port service handles cable roles. The QTI USB gadget HAL
owns composition and UDC binding. Its FunctionFS endpoints for ADB, MTP and
PTP are prepared in `system_ext`. Keep USB debugging under the user's
control and test authorization with a new host. Test reconnection and
switching USB modes independently of recovery, which has its own init rules.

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

From a standalone device checkout, run `python3 -B -m unittest discover -v -s tests`.
The XML source check uses `ANDROID_BUILD_TOP` or infers the Android root
from a checkout at `device/lenovo/J706F`. Without either, it reports a
skip. Local copy rules are always tested.

To compare two fresh vendor extractions, run
`python3 -B tests/replay_vendor.py "$ROW_DUMP"`. The script uses
`tools/extract-utils` under the same Android root. Pass `--tools DIR`
to select a separate extract-utils checkout.

From the Android build root, generate a separate reference configuration
from the pinned kernel. The comparison permits only the XZ dependency
changes. Use a new directory for each report.

```bash
ref="$PWD/out/j706f-reference"
(
    export TOOLCHAIN_ROOT="$PWD/prebuilts/revanta/tools"
    export REVANTA_YEAR=2026 REVANTA_MONTH=12 REVANTA_BUILD=32 RELEASE_SEP=-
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
Only a hardware test can confirm a slot change.

### LineageOS A/B updates

Each physical A/B slot reserves 1 GiB of ext4 space on `product` and 128 MiB
each on `system_ext` and `system`. Both slots still use the S630601 group
limit of 6,438,256,640 bytes each. Free filesystem blocks and unused group
capacity are separate measurements. The normal build contains no GApps.

The A/B payload requests the optional ext4 system postinstall hook
`system/bin/backuptool_postinstall.sh` for TWRP Install, ADB Sideload
and Android Updater. The Lineage common product supplies the backup and
restore scripts, `50-lineage.sh` and Updater. The build still includes
`otapreopt_script` as a utility. GApps preservation requires a compatible
`addon.d` script on the source slot and an installer that runs postinstall
with access to the target filesystems. A successful OTA alone does not
prove that optional step ran. The older private image with bundled Google
apps lacks a GApps script and can lose those apps on a vanilla OTA.

Root `vbmeta` uses `--flags 1` (`HASHTREE_DISABLED`) for all variants.
This disables runtime dm-verity checks across the chain, including vendor,
so restored files can differ from the signed filesystem contents. The
`vbmeta_system` and leaf image headers retain `flags=0`. Both metadata
signatures, rollback checks and the physical boot, dtbo and recovery hashes
remain required. The TWRP v1.1.8 partition protections remain unchanged.

#### GApps installation and OTA preservation

The standard ROM ZIP does not bundle Google apps. Install an Android 17
(SDK 37, `arm64`) GApps package separately after flashing the ROM:

1. Flash the ROM OTA ZIP (`lineage-24.0-*-J706F.zip`) via TWRP or Lineage
   Recovery (`adb sideload`).
2. Reboot to **Lineage Recovery** on the newly updated slot so the target
   slot becomes active.
3. In Lineage Recovery, select **Apply update → Apply from ADB** and run
   `adb sideload <MindTheGapps-17.0.0-arm64.zip>`. Confirm **Yes** at the
   expected signature prompt (add-on packages use their own signing key,
   not the ROM key), then reboot to Android.

Use Lineage Recovery for the initial GApps ZIP. TWRP v1.1.8 keeps `super`
read-only (`BLKROSET=1`) outside verified A/B `payload.bin` OTAs, so
`update-binary` add-on installers cannot write to `/system` or `/product`
inside TWRP. Once GApps installs its `/system/addon.d/` script, future
ROM updates applied through TWRP, ADB Sideload, or Android Updater run
`backuptool_postinstall.sh` and preserve GApps automatically without
re-flashing the GApps ZIP.

### Final target-files and OTA

For every OTA check and every `user` build, `package.py` requires both
`--boot-report` and `--partition-report` from the same final target-files
ZIP. `partitions.py` checks and records each AVB header's `flags`, and
`package.py` checks the reported values against device policy. Only a
development target-files check without `--ota` can omit the pair, and only
if the DTBO copies agree or there is just one. That limited check does
not verify the signed chain or cross-check the AVB header flags.

Releasetools may change the AVB salt of `IMAGES/dtbo.img`. The product
staging report can then describe `PREBUILT_IMAGES/dtbo.img`. The signed chain
and OTA must use the final image. The verifier checks both salted digests
and compares the table, padding, properties and AVB layout. Only the
salt, digest and their derived lengths may differ.

Use an Android build host with room for the extracted images and a rebuilt
super image. Allow scratch space for sparse expansion. Use OpenSSL and
Python protobuf 4.25 or newer in the interpreter running with `-I`. Supply
independently trusted SHA-256 digests of the AVB public key blobs and the
public OTA certificate. The following commands
are for the development build. Keep the matching `external/avb/avbtool.py`
in place throughout verification.

```bash
m build_super_image lpmake lpdump simg2img debugfs checkvintf check_target_files_vintf
m apexd_host aprotoc check_ota_package_signature delta_generator ota_extractor
export PATH="$PWD/out/host/linux-x86/bin:$PATH"
mkdir "$ref/final"
python3 -IB "$device/tools/d5/boot.py" --product "$ANDROID_PRODUCT_OUT" \
  --target-files "$target_files" --json "$ref/final/boot.json"
python3 -IB "$device/tools/d5/partitions.py" --target-files "$target_files" \
  --root-key-sha256 "${root_key_sha256:?}" --system-key-sha256 "${system_key_sha256:?}" \
  --system-rollback 1691193600 >"$ref/final/avb.json"
python3 -IB "$device/tools/d5/package.py" --target-files "$target_files" \
  --boot-report "$ref/final/boot.json" --partition-report "$ref/final/avb.json" \
  --ota "$ota" --certificate "$ota_public_cert"
```

The package check matches the Boot Control service binary and both init
files in the ZIP against the expanded vendor image. It also checks the
packaged kernel release and Android T 4.14 configuration, then requires
a compatible kernel-aware verdict from `check_target_files_vintf`. To exercise DTBO fault cases on
disposable copies when the two salts differ, run the separate test.

```bash
python3 -IB "$device/tests/check_dtbo_pair.py" --target-files "$target_files" \
  --partition-report "$ref/final/avb.json"
```

### Release gates

Keep development builds on `userdebug`. Before release, verify initial
encryption on an empty test device and verify unlock after reboot. Record
which wrapped-key path vold actually uses before changing either fstab
or the FBE verifier. Keep the amplifier guards enabled until protection
initializes on all four CS35L41 devices.

Unlocked `user` and `userdebug` builds default to the AOSP AVB test keys
(RSA-4096 root, RSA-2048 `vbmeta_system`) while APK, OTA and APEX signing
uses your private `vendor/lineage-priv/keys` release keys. To override AVB
with custom keys, set distinct `J706F_AVB_ROOT_KEY` (RSA-4096) and
`J706F_AVB_SYSTEM_KEY` (RSA-2048) paths outside the repository. The
`vbmeta_system` rollback index stays permanently pinned to S630601 ROW
(`1691193600`). Pass `--variant user` to `boot.py` and keep
`--system-rollback 1691193600` in `partitions.py` while supplying both
AVB public key digests. These checks do not authorize flashing or relocking.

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
