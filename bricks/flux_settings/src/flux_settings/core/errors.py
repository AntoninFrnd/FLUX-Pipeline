"""The error of the settings, shown to the user as is (the backend maps it to HTTP 400)."""

from __future__ import annotations


class SettingError(ValueError):
    """A setting refused: unknown name, value out of range, project.json not written (readable French message)."""
