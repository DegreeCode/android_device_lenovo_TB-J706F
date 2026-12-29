# Security policy for the TB-J706F device tree

## Reporting a concern

Keep sensitive details out of issues, pull requests and build logs. Contact
the maintainer through an established private channel. If you need one,
ask the maintainer for a private contact in an existing issue or pull request
without describing the issue. If GitHub offers **Report a vulnerability**
under **Security**, you can use that form.

Privately provide the affected device tree revision, ROM build, firmware
base and the observed impact. Include only the minimum redacted evidence
needed to identify the problem. Stop testing if data or device integrity
could be at risk.

## Scope

This policy covers TB-J706F changes to Android startup, permissions,
SELinux rules, vendor integration, encryption, verified boot, partition
layout and OTA handling. Include the matching kernel and manifest revisions
if the behavior depends on them.

Never share unlock credentials, signing keys, device identifiers, factory
calibration, DRM material, partition dumps or proprietary firmware.
