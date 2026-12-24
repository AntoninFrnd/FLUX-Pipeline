# version_resolver.py — LIVE file and next version number of a publish folder.

from __future__ import annotations

from pathlib import Path

from flux_runtime.logs import get_logger

from core.constants import DEFAULT_PADDING

log = get_logger(__name__)


def get_live_file(folder_path: Path, base_name: str) -> Path | None:
    """The file to load for the LIVE of *base_name* in *folder_path* (the {variant} folder)."""
    if not folder_path.exists():
        return None
    from core.publish_store.publish_layout import find_live_file  # noqa: PLC0415 - kept out of the import time

    return find_live_file(folder_path, base_name)


def get_next_version(folder_path: Path, base_name: str, padding: int = DEFAULT_PADDING) -> int:
    """Next version number of *base_name* (all formats), 1 when nothing is published."""
    from core.publish_store.publish_layout import highest_version_any  # noqa: PLC0415 - kept out of the import time

    return highest_version_any(folder_path, base_name) + 1
