"""Public door of settings: the only module other code imports from features.settings.

Settings holds the advanced switches a user saved (applied as environment at launch) and the
per-project advanced settings (fps, resolution, USD, OCIO, env, storage).
"""

from __future__ import annotations

from features.settings.advanced import apply_saved_switches

__all__ = ["apply_saved_switches"]
