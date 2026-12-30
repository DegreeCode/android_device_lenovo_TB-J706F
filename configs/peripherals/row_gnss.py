# SPDX-License-Identifier: Apache-2.0
"""Restrict the verified S630601 GNSS configuration to standalone positioning."""

_HELPERS = frozenset((b"lowi-server", b"xtwifi-inet-agent", b"xtwifi-client",
                      b"slim_daemon", b"xtra-daemon"))
_WIFI_HOOKS = frozenset((b"FREE_WIFI_SCAN_INJECT", b"SUPL_WIFI", b"WIFI_SUPPLICANT_INFO"))


def _lines(data):
    if b"\0" in data or not data.endswith(b"\n"):
        raise ValueError("Invalid ROW GNSS configuration")
    for line in data.splitlines(keepends=True):
        key, _, value = line.partition(b"#")[0].partition(b"=")
        yield line, key.strip(), value.strip()


def sanitize_izat(data: bytes) -> bytes:
    """Disable only the five missing helpers and their Wi-Fi hooks."""
    helpers = set(_HELPERS)
    hooks = set(_WIFI_HOOKS)
    process = None
    output = []
    for line, key, value in _lines(data):
        if key in _WIFI_HOOKS:
            if key not in hooks or value != b"BASIC":
                raise ValueError("Unexpected ROW Wi-Fi hook")
            hooks.remove(key)
            line = key + b"=DISABLED\n"
        elif key == b"PROCESS_NAME":
            if process is not None or not value:
                raise ValueError("Missing ROW process name or state")
            process = value
        elif key == b"PROCESS_STATE":
            if process in helpers and value == b"ENABLED":
                helpers.remove(process)
                line = b"PROCESS_STATE=DISABLED\n"
            elif process != b"engine-service" or value != b"DISABLED":
                raise ValueError("Unexpected ROW process or state")
            process = None
        output.append(line)
    if helpers or hooks or process is not None:
        raise ValueError("Incomplete ROW izat configuration")
    return b"".join(output)


def sanitize_gps(data: bytes) -> bytes:
    """Keep scheduling and on-demand time, with no carrier proxy or assisted modes."""
    settings = {
        b"CAPABILITIES": (b"0x17", b"0x11"),
        b"LPP_PROFILE": (b"2", b"0"),
        b"A_GLONASS_POS_PROTOCOL_SELECT": (b"0", b"0"),
        b"PROXY_APP_PACKAGE_NAME": (b"com.google.android.carrierlocation", None),
    }
    pending = set(settings)
    output = []
    for line, key, value in _lines(data):
        if key == b"GNSS_DEPLOYMENT":
            raise ValueError("Unexpected ROW GNSS deployment")
        if key in settings:
            expected, replacement = settings[key]
            if key not in pending or value != expected:
                raise ValueError("Unexpected ROW GPS setting")
            pending.remove(key)
            if replacement is None:
                continue
            line = key + b"=" + replacement + b"\n"
        output.append(line)
    if pending:
        raise ValueError("Incomplete ROW GPS configuration")
    return b"".join(output) + b"GNSS_DEPLOYMENT=0\n"
