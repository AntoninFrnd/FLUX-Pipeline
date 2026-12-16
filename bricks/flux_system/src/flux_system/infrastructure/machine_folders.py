"""The folders FLUX itself writes on a machine: its app data and its traces in the temp folder."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def app_data_dirs() -> list[Path]:
    """Per-user folders FLUX itself writes (config, prefs, logs, staged HDAs, helper DLLs)."""
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return [appdata / "FLUX", appdata / "FluxPipeline", local / "FLUX"]


def temp_traces() -> list[Path]:
    """FLUX bridge logs, reports and mailboxes in the temp folder."""
    try:
        return sorted(Path(tempfile.gettempdir()).glob("flux_*"))
    except OSError:
        return []
