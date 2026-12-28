# SPDX-License-Identifier: Apache-2.0
"""Strip factory interface address assignments from the pinned ROW WLAN INI."""

import re


_ADDRESS_KEYS = frozenset(f"Intf{i}MacAddress".encode("ascii") for i in range(4))
_CONTROL = b"gEnableMacAddrSpoof"
_ADDRESS = re.compile(
    rb"(?<![0-9a-f])(?:[0-9a-f]{12}|(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}|"
    rb"(?:[0-9a-f]{4}\.){2}[0-9a-f]{4})(?![0-9a-f])",
    re.IGNORECASE,
)


def sanitize(data: bytes) -> bytes:
    """After source SHA-256 verification, preserve all other lines verbatim."""
    if b"\0" in data:
        raise ValueError("Invalid ROW WLAN configuration")
    removed = set()
    controls = 0
    kept = []
    for line in data.splitlines(keepends=True):
        key, sep, value = line.partition(b"#")[0].partition(b"=")
        key = key.strip()
        if key in _ADDRESS_KEYS:
            if key in removed or not sep or not value.strip():
                raise ValueError("Invalid ROW WLAN interface assignment")
            removed.add(key)
            continue
        if key == _CONTROL:
            if not sep or not value.strip():
                raise ValueError("Invalid ROW WLAN control")
            controls += 1
        elif re.search(rb"mac_?addr", key, re.IGNORECASE):
            raise ValueError("Unexpected ROW WLAN address field")
        kept.append(line)
    if removed != _ADDRESS_KEYS or controls != 1:
        raise ValueError("Unexpected ROW WLAN configuration layout")
    result = b"".join(kept)
    if _ADDRESS.search(result):
        raise ValueError("Residual address in ROW WLAN configuration")
    return result
