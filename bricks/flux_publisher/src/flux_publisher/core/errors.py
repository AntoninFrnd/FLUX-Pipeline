"""The error of a publish that must reach the artist: its message is the text shown on screen."""

from __future__ import annotations


class PublishError(Exception):
    """A publish refused before anything is written, or whose LIVE stayed on the older version."""
