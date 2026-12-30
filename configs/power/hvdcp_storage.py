# SPDX-License-Identifier: Apache-2.0
"""Keep charging history in vendor data without writing to factory persist."""
import hashlib

ROW = "1fab53c3b866efcdae8736cea76bc2fa86de4095c59305fff53488d957071cd6"
RESULT = "42585b8a59b55cfd3883eb29f8564296caae96b2e2ba311537c7c536c9896909"


def redirect(data):
    if hashlib.sha256(data).hexdigest() != ROW:
        raise ValueError("Unknown hvdcp_opti executable")
    source = b"/mnt/vendor/persist/hvdcp_opti/soh_info.txt\0"
    target = b"/data/vendor/hvdcp_opti/soh_info.txt" + bytes(8)
    if data.count(source) != 1 or not data.startswith(source, 0x611F):
        raise ValueError("Missing or ambiguous hvdcp_opti history path")
    result = data.replace(source, target)
    if hashlib.sha256(result).hexdigest() != RESULT:
        raise ValueError("Bad hvdcp_opti redirect")
    return result
