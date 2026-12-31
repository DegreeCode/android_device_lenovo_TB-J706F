# SPDX-License-Identifier: Apache-2.0
"""Size-preserving edits to the pinned S630601 arm64 dynamic tables."""
import hashlib
import struct

GOODIX = "542844b57113c4e585122e054366b12664ff4d7f096b8855ed8116db3e7b4349"
GOODIX_RESULT = "279422151bd4a310fcc37e3db8fc8c8fd960eec7bce444b383ccd95e54b80e66"
DMS = "9638c926f674e2900633c690968ebc252edf0d15004eb5a1f79a92b6a42ee933"
DMS_RESULT = "1c5c462f6c34f290dc710324bb4bb1ef6e5c334d7a6c82c9c062c09b46beb785"
FINGERPRINT_HAL = "fa83e20b5a386cab988a1d3222552a34901414c421a524de950f38fca8f0a150"
FINGERPRINT_HAL_RESULT = "ede573a191fd08e83a7ba6d9f0fe291a6a67001f24739a474f078af0a9536efe"
WIDEVINE = "5702f6f202c97b0480c7e3138b903d0a691c9afedfc0335ccff942c26c434640"
WIDEVINE_RESULT = "693779f0f819456c8c023ce2d844a40b839c12ba926be4201234f6b253a25f25"
BOKEH = "6a7cf2a0d5dafc7bf0b9de67bbdfd1f1b5c258d69be803475f85eea4099c6a3f"
BOKEH_RESULT = "62148cdd582c7030d859518ad55d5ac800b9ffe8563fe936c8cf437fa758dbf0"
FNVFB = "91574c95e648fc3707b9be204c798e6fcf63a883aed55c5ba580683b4a5696f9"
FNVFB_RESULT = "ad72a7a740f5da9f0c1733fd3553560c79432bd96672267c73ef775aec6c04e2"

_DYN = struct.Struct("<QQ")  # Elf64_Dyn
_U16 = struct.Struct("<H")   # Elf64_Versym
_U32 = struct.Struct("<I")   # Elf64_Sym.st_name
_NEEDED = 1
_SONAME = 14
_SYM_SIZE = 24
_VER_GLOBAL = 1


def _checked(data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Unexpected ROW library digest")
    return data


def _needed(data, entry, strings, name):
    tag, offset = _DYN.unpack_from(data, entry)
    if tag != _NEEDED or not data.startswith(name + b"\0", strings + offset):
        raise ValueError("Unexpected ROW DT_NEEDED entry")
    return offset


def fix_goodix(data):
    _checked(data, GOODIX)
    # .dynstr and .dynamic file offsets for this exact ROW build.
    strings = 0x3F10
    binder, interface, terminator = 0x476A8, 0x476D8, 0x47898
    _needed(data, binder, strings, b"libhwbinder.so")
    index = _needed(data, interface, strings,
                    b"libvendor.goodix.hardware.biometrics.fingerprint@2.1.so")
    if _DYN.unpack_from(data, terminator) != (0, 0):
        raise ValueError("Missing ROW DT_NULL")

    # Point past 'lib' in the same string, then close the binder slot by
    # moving the remaining entries (including DT_NULL) one position left.
    result = bytearray(data)
    _DYN.pack_into(result, interface, _NEEDED, index + 3)
    result[binder:terminator] = result[binder + _DYN.size:terminator + _DYN.size]
    return _checked(bytes(result), GOODIX_RESULT)


def fix_dms(data):
    """Bind just the LP64 DMS event handler to its matching Stagefright ABI."""
    _checked(data, DMS)
    old = b"libstagefright_foundation.so"
    new = b"libstagefright_dms_legacy.so"
    strings = 0x7FE4
    offset = strings + _needed(data, 0x68A40, strings, old)
    if offset != 0x1744E or len(old) != len(new):
        raise ValueError("Unexpected ROW DMS dependency layout")
    return _checked(data[:offset] + new + data[offset + len(old):], DMS_RESULT)


def fix_widevine(data):
    _checked(data, WIDEVINE)
    old = b"android.hidl.memory@1.0.so"
    new = b"libcrypto_j706f_wv_shim.so"
    strings = 0x1E7BC
    offset = strings + _needed(data, 0x1B6300, strings, old)
    if offset != 0x65524 or len(old) != len(new):
        raise ValueError("Unexpected ROW Widevine dependency layout")
    return _checked(data[:offset] + new + data[offset + len(old):], WIDEVINE_RESULT)


def fix_fingerprint_hal(data):
    _checked(data, FINGERPRINT_HAL)
    # Match DT_SONAME to the installed HAL filename by skipping 'lib'.
    strings, entry = 0x5D8, 0x1DA0
    tag, offset = _DYN.unpack_from(data, entry)
    if tag != _SONAME or not data.startswith(b"libfingerprint.default.so\0", strings + offset):
        raise ValueError("Unexpected ROW DT_SONAME entry")
    result = bytearray(data)
    _DYN.pack_into(result, entry, _SONAME, offset + 3)
    return _checked(bytes(result), FINGERPRINT_HAL_RESULT)


def _clear_versions(data, raw_digest, result_digest, dynsym, dynstr, versym, old_ver, symbols):
    _checked(data, raw_digest)
    result = bytearray(data)
    for index, name in symbols:
        st_name, = _U32.unpack_from(data, dynsym + index * _SYM_SIZE)
        if not data.startswith(name + b"\0", dynstr + st_name):
            raise ValueError("Unexpected ROW symbol table entry")
        ver_pos = versym + index * _U16.size
        if _U16.unpack_from(data, ver_pos)[0] != old_ver:
            raise ValueError("Unexpected ROW symbol version")
        _U16.pack_into(result, ver_pos, _VER_GLOBAL)
    return _checked(bytes(result), result_digest)


def fix_bokeh(data):
    # Clear @LIBNATIVEWINDOW on AHardwareBuffer imports so check_elf_file matches
    # the unversioned vendor stub while bionic resolves default @@LIBNATIVEWINDOW.
    return _clear_versions(
        data, BOKEH, BOKEH_RESULT,
        dynsym=0x330, dynstr=0x191C, versym=0x1668, old_ver=4,
        symbols=(
            (39, b"AHardwareBuffer_lockPlanes"),
            (40, b"AHardwareBuffer_unlock"),
            (88, b"AHardwareBuffer_allocate"),
            (89, b"AHardwareBuffer_describe"),
            (90, b"AHardwareBuffer_lock"),
            (91, b"AHardwareBuffer_release"),
        ),
    )


def fix_fnvfb(data):
    return _clear_versions(
        data, FNVFB, FNVFB_RESULT,
        dynsym=0xED8, dynstr=0x4640, versym=0x6EF8, old_ver=5,
        symbols=(
            (30, b"AHardwareBuffer_unlock"),
            (49, b"AHardwareBuffer_describe"),
            (130, b"AHardwareBuffer_lock"),
            (165, b"AHardwareBuffer_release"),
            (174, b"AHardwareBuffer_allocate"),
        ),
    )
