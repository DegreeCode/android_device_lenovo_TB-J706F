# Contributing to the TB-J706F device tree

Use the [issue chooser](https://github.com/DegreeCode/android_device_lenovo_TB-J706F/issues/new/choose)
for LineageOS bugs, build failures and proposals. For suspected security
or device-safety issues, follow [SECURITY.md](SECURITY.md).

## Preparing a change

- Target `next` and keep each change focused. Reference any matching
  kernel, manifest or platform changes and their required order.
- Keep vendor extraction reproducible. Submit extraction rules and source
  changes without proprietary binaries, signing material or device data.
- For OTA, storage or boot changes, explain how existing slots and user
  data are affected. Do not request a wipe, flash or bootloader relock to
  reproduce an issue.

## Verification

Run `python3 -B -m unittest discover -s tests` from this repository.
For product changes, follow the [build and verification guide](README.md).
State which images and reports you checked and list any skipped checks.

For hardware results, distinguish reaching setup, Android boot completion
and usable peripherals. Give the firmware and ROM builds and report only
what you could verify. Redact logs before sharing them.
