# naming.py — turn pipeline identities into valid USD names / SdfPaths.
# Pure python, zero pxr: an SdfPath token is [A-Za-z_][A-Za-z0-9_]*.

from __future__ import annotations

import re

_INVALID = re.compile(r"[^A-Za-z0-9_]")
_LEADING_DIGIT = re.compile(r"^[0-9]")


def sanitize_token(name: str) -> str:
    """Return *name* coerced into a legal SdfPath identifier token.

    Invalid characters become '_'; a leading digit is prefixed with '_'. The
    raw identity is preserved as-is when it is already legal (e.g. CHAR_hero).
    """
    if not name:
        raise ValueError("cannot build a token from an empty name")
    token = _INVALID.sub("_", name)
    if _LEADING_DIGIT.match(token):
        token = f"_{token}"
    return token
