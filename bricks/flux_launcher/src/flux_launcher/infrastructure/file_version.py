"""Read the version Windows shows in the properties of an exe, for installs whose folder names none."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


def file_version(exe: str) -> str:
    """The file version of *exe* without its build number ("12.2.1"); "" when it has none, or off Windows."""
    if sys.platform != "win32":
        return ""

    version_dll = ctypes.WinDLL("version")
    size = version_dll.GetFileVersionInfoSizeW(exe, None)
    block = ctypes.create_string_buffer(size)
    if not size or not version_dll.GetFileVersionInfoW(exe, 0, size, block):
        return ""

    # The root of the block is a VS_FIXEDFILEINFO: DWORDs, the file version packed in the third and fourth.
    fields = ctypes.POINTER(wintypes.DWORD)()
    length = wintypes.UINT()
    if not version_dll.VerQueryValueW(block, "\\", ctypes.byref(fields), ctypes.byref(length)):
        return ""
    major_minor, patch_build = fields[2], fields[3]
    return f"{major_minor >> 16}.{major_minor & 0xFFFF}.{patch_build >> 16}"
