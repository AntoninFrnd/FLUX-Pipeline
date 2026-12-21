"""Paths as the farm service account sees them: UNC, never a drive letter.

A FLUX root opened through a mapped drive (X:\\...) is converted to its UNC form (\\\\server\\share\\...) with
WNetGetConnection. A local disk has no UNC form: the job cannot be spooled (the blades do not see it).
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path


def to_farm_path(path: str | Path) -> str | None:
    """UNC path with forward slashes, or None when the path is on a local disk."""
    text = str(path)
    if text.startswith(("\\\\", "//")):
        return text.replace("\\", "/")
    if len(text) >= 2 and text[1] == ":":
        unc = unc_of_drive(text[:2].upper())
        if not unc:
            return None
        return (unc.rstrip("\\/") + text[2:]).replace("\\", "/")
    return text.replace("\\", "/")


def unc_of_drive(drive: str) -> str | None:
    """\\\\server\\share mapped on *drive* ("X:"), None for a local disk."""
    if sys.platform != "win32":
        return None
    buffer = ctypes.create_unicode_buffer(1024)
    size = ctypes.c_ulong(len(buffer))
    try:
        code = ctypes.windll.mpr.WNetGetConnectionW(drive, buffer, ctypes.byref(size))
    except (AttributeError, OSError):
        return None
    return buffer.value if code == 0 and buffer.value else None
