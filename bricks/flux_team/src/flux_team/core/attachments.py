"""Rules of the files attached to a chat message (ADR 0077): what may be attached and how it is named.

A click on an attachment opens it with the system, so programs and scripts are refused. A stored file is named by
its content, so the same file attached twice is stored once.
"""

from __future__ import annotations

import re

from flux_team.core.errors import TeamError

MAX_BYTES = 200 * 1024 * 1024
BLOCKED_EXTENSIONS = frozenset(
    {
        ".exe",
        ".bat",
        ".cmd",
        ".com",
        ".msi",
        ".ps1",
        ".vbs",
        ".vbe",
        ".js",
        ".jse",
        ".wsf",
        ".wsh",
        ".scr",
        ".lnk",
        ".reg",
        ".hta",
        ".cpl",
        ".jar",
        ".dll",
        ".sh",
    }
)
IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
EXTENSION = re.compile(r"^\.[a-z0-9]{1,8}$")
STORED_NAME = re.compile(r"^[0-9a-f]{20}\.[a-z0-9]{1,8}$")


def check_extension(extension: str) -> None:
    """Raise TeamError for a file without extension, an odd one, or a program or script."""
    if not extension or extension in BLOCKED_EXTENSIONS or not EXTENSION.match(extension):
        raise TeamError(f"type de fichier refuse : {extension or 'sans extension'}")


def check_size(size: int) -> None:
    """Raise TeamError past MAX_BYTES."""
    if size > MAX_BYTES:
        raise TeamError(f"fichier trop gros (max {MAX_BYTES // (1024 * 1024)} Mo)")


def stored_name(digest: str, extension: str) -> str:
    """The name of a stored file: the start of its content hash, then its extension."""
    return f"{digest[:20]}{extension}"


def check_stored_name(name: str) -> None:
    """Raise TeamError (400) for anything but a stored name: no path ever leaves the attachment folder."""
    if not STORED_NAME.match(name or ""):
        raise TeamError("nom de fichier invalide", 400)
