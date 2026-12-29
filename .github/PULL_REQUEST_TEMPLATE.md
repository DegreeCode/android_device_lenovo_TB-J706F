## Change and motivation

<!-- Describe the affected behavior, the cause and the expected result. Link related issues. -->

## Compatibility

<!-- Name the LineageOS branch and matching kernel and manifest revisions.
List any companion changes, vendor input changes or clean build requirements. -->

## Verification

<!-- Check only what you ran. Give results, failures and untested areas.
For a device test, separate boot completion from the features you exercised. -->

- [ ] Ran `python3 -B -m unittest discover -s tests` from the device tree
- [ ] Built the affected product or images and checked the relevant [image and OTA reports](https://github.com/DegreeCode/android_device_lenovo_TB-J706F/blob/next/README.md)
- [ ] Tested on TB-J706F hardware and recorded the build, base firmware and installation path

## Safety and distribution

- [ ] Described any impact on A/B updates, encryption, SELinux, AVB and factory partitions
- [ ] Excluded proprietary binaries, signing material, device identifiers and calibration data
- [ ] Updated instructions or known limitations where behavior changed
