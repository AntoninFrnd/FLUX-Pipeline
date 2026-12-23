"""What Keyframe plays and how a FLUX /ref folder names its takes: pure rules, no disk."""

from __future__ import annotations

from pathlib import Path

from flux_naming.constants import LIVE_LABEL

# What Keyframe Pro decodes (FFmpeg based). Anything else is reported, not sent.
VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mpg", ".mpeg", ".mxf"})
IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".dpx", ".tga", ".bmp"})
SUPPORTED_EXTENSIONS = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS

# One file to open: {"path": file, "label": source name shown in Keyframe}; a skipped one adds "reason".
MediaItem = dict[str, str]


def is_supported(path: Path) -> bool:
    """True when Keyframe can play *path* (video or image)."""
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def is_video(path: Path) -> bool:
    """True when *path* is a video Keyframe plays."""
    return path.suffix.lower() in VIDEO_EXTENSIONS


def without_live_copy(videos: list[Path]) -> list[Path]:
    """*videos* sorted by name, the live.* copy dropped when vNNN versions sit beside it.

    In a FLUX /ref zone live.* is a copy of the newest vNNN: listing both would show the same take twice.
    """
    has_versions = any(_is_version_name(video.stem) for video in videos)
    if has_versions:
        videos = [video for video in videos if video.stem.lower() != LIVE_LABEL]

    return sorted(videos, key=lambda video: video.name.lower())


def _is_version_name(stem: str) -> bool:
    return stem.lower().startswith("v") and stem[1:].isdigit()
