# SPDX-License-Identifier: Apache-2.0
"""Retarget the stock server's partition names to volatile device-local files."""
import hashlib

ROW = "57ee57ceffa3a81712a4069ad7ac6b889c2cc50d554751dd5ae077d56311c235"
RESULT = "3c6142ea334d38c86b62b4b60fc8691e74dbc8df673ac3841f02e4c0ab56077f"


def redirect(data):
    if hashlib.sha256(data).hexdigest() != ROW:
        raise ValueError("Unknown remote storage executable")
    for source, target in (
        (b"/dev/block/platform/msm_sdcc.%d/by-name/%s", b"/dev/j706f-rmt/unused%d/%s"),
        (b"/dev/block/bootdevice/by-name/%s", b"/dev/j706f-rmt/%s"),
        (b"/dev/block/bootdevice/by-name", b"/dev/j706f-rmt"),
    ):
        if data.count(source + b"\0") != 1:
            raise ValueError("Missing or ambiguous device path")
        data = data.replace(source + b"\0", target.ljust(len(source) + 1, b"\0"))
    if hashlib.sha256(data).hexdigest() != RESULT:
        raise ValueError("Bad remote storage redirect")
    return data
