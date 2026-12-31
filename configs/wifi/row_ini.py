# SPDX-License-Identifier: Apache-2.0
"""Remove factory addresses and tune power saving in the pinned ROW WLAN INI."""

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


def tune_power_save(data: bytes) -> bytes:
    """Apply the suspend policy only to the verified, sanitized ROW layout."""
    settings = (
        b"gEnableModulatedDTIM=3",
        b"enable_mod_dtim_on_system_suspend=1",
        b"gEnableWoW=3",
        b"gActiveModeOffload=1",
    )
    keys = {row.partition(b"=")[0] for row in settings}
    rows = data.splitlines(keepends=True)
    green = end = None
    for index, row in enumerate(rows):
        field = row.partition(b"#")[0].strip()
        key = field.partition(b"=")[0].strip()
        if key == b"gEnableGreenAp":
            if green is not None or field != b"gEnableGreenAp=0":
                raise ValueError("Unexpected ROW Green AP setting")
            green = index
        elif key in keys:
            raise ValueError("Unexpected ROW power save setting")
        elif field == b"END":
            if end is not None:
                raise ValueError("Duplicate ROW WLAN terminator")
            end = index
    if green is None or end is None or green >= end:
        raise ValueError("Unexpected ROW WLAN power save layout")
    newline = b"\r\n" if rows[green].endswith(b"\r\n") else b"\n"
    rows[green] = rows[green].replace(b"gEnableGreenAp=0", b"gEnableGreenAp=1", 1)
    rows[end:end] = [row + newline for row in settings]
    return b"".join(rows)
