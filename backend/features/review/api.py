"""Public door of review: the only module other code imports from features.review.

The engine is the flux_review brick (bricks/flux_review): Keyframe Pro detection, its external API, the
command-line fallback. This door plugs into it what only the FLUX backend knows: the Keyframe exe chosen in the
user settings (config.json "dcc_paths" entry "keyframe").

The player is built at each call, so a test that patches core.config or start_detached of this door is followed.
The function names are the ones callers used before the brick existed.
"""

from __future__ import annotations

import os

from core import config
from flux_review import KeyframeError, KeyframePlayer, MediaItem, start_detached

__all__ = ["KeyframeError", "open_media", "status"]

# config.json dcc_paths entry: an optional exe chosen by hand.
CONFIG_KEY = "keyframe"


def status() -> dict[str, object]:
    """What this machine offers: {installed, exe, flavor, api state of Keyframe}."""
    return _player().status()


def open_media(items: list[MediaItem], title: str = "FLUX", with_siblings: bool = True) -> dict[str, object]:
    """Open *items* ([{path, label}], in order) in Keyframe; raises KeyframeError (see flux_review)."""
    return _player().open_media(items, title, with_siblings)


def _player() -> KeyframePlayer:
    return KeyframePlayer(_configured_exe, start_detached, os.environ)


def _configured_exe() -> str | None:
    return config.get_dcc_exe(CONFIG_KEY)
