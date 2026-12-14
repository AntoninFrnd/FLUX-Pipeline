"""Media rules of the /ref zones and of the published previews: accepted formats and file names.

A /ref zone (flux_naming.constants.REF_DIR, at the root of a step or task folder) holds every deposit as
vNNN.<ext> and a copy of the newest as last.<ext>. Published files (ADR 0097) are
{variant}/last/<base>_last.<ext> and {variant}/vNNN/<base>_vNNN.<ext>.
"""

from __future__ import annotations

import re

from flux_naming.constants import LAST_LABEL

# What Chromium plays / shows inline. mov and mkv often carry codecs it cannot decode (ProRes, DNxHD): the
# viewer then offers Keyframe Pro instead.
BROWSER_PLAYABLE_EXTS = frozenset(
    {
        ".mp4",
        ".webm",
        ".ogv",
        ".ogg",
        ".m4v",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".apng",
        ".avif",
        ".svg",
    }
)
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".apng", ".avif", ".svg"})
VIDEO_EXTS = frozenset({".mp4", ".webm", ".ogv", ".ogg", ".m4v", ".mov", ".mkv"})
# Only images and (silent) videos: no audio files.
ALLOWED_EXTS = IMAGE_EXTS | VIDEO_EXTS

# Playblasts are usually a few MB: a stray multi-GB drop must not wedge the backend.
MAX_DEPOSIT_BYTES = 500 * 1024 * 1024

VERSION_STEM = re.compile(r"^v(\d+)$", re.IGNORECASE)
REF_FILE_NAME = re.compile(rf"^(?:v\d+|{LAST_LABEL})\.[A-Za-z0-9]+$")
PUBLISH_LAST_STEM = re.compile(rf"^(?P<prefix>.+)_{LAST_LABEL}$")
PUBLISH_VERSION_STEM = re.compile(r"^(?P<prefix>.+)_v(?P<num>\d+)$")
VERSION_DIR = re.compile(r"^v\d+$")


def kind_for_ext(ext: str) -> str:
    """The kind of a file extension (dot included): "video", "image" or "other"."""
    lowered = ext.lower()
    if lowered in VIDEO_EXTS:
        return "video"
    if lowered in IMAGE_EXTS:
        return "image"
    return "other"


def version_number(stem: str) -> int | None:
    """The number of a "vNNN" stem, None for any other stem."""
    match = VERSION_STEM.match(stem)
    return int(match.group(1)) if match else None


def version_label(number: int) -> str:
    """The version label of *number*: v007 for 7."""
    return f"v{number:03d}"
