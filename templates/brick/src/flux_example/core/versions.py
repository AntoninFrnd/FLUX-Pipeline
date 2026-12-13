"""Version folder names (v001, v002...): the one place that knows their spelling."""

from __future__ import annotations

VERSION_PREFIX = "v"
VERSION_DIGITS = 3


class VersionNameError(ValueError):
    """A folder name is not a version name."""


def parse_version(name: str) -> int:
    """The number of a version folder name: "v012" -> 12."""
    digits = name.removeprefix(VERSION_PREFIX)
    if name == digits or not digits.isdigit():
        raise VersionNameError(f"not a version name: {name!r}")
    return int(digits)


def format_version(number: int) -> str:
    """The folder name of a version number: 12 -> "v012"."""
    if number < 1:
        raise VersionNameError(f"versions start at 1, got {number}")
    return f"{VERSION_PREFIX}{number:0{VERSION_DIGITS}d}"
