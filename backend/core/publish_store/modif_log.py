# modif_log.py — read/write per-folder modif_logs.json.

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from flux_runtime.logs import get_logger

from core.repository_factory import get_repository

log = get_logger(__name__)

# The document is the JSON array itself, addressed by its folder: the repository appends the file name.
_COLLECTION = "modif_log"

# Publishes run on several threads: without it, two notes written at once keep only one.
_append_lock = threading.Lock()


def append_log(folder_path: Path, name: str, version: str, modification: str, user: str) -> bool:
    """Append one entry to modif_logs.json in *folder_path*, creating the file if absent.

    Returns True on success.
    """
    now = datetime.now()
    entry = {
        "name": name,
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "version": version,
        "modification": modification,
        "user": user,
    }
    doc_id = str(folder_path)
    with _append_lock:
        entries = get_repository().get(_COLLECTION, doc_id)
        if not isinstance(entries, list):
            entries = []
        entries.append(entry)
        ok = get_repository().set(_COLLECTION, doc_id, entries)
    if not ok:
        log.error("Failed to write modif_logs.json for %s", folder_path)
    return ok


def read_logs(folder_path: Path) -> list[dict[str, Any]]:
    """Return all log entries sorted by date/time descending."""
    raw = get_repository().get(_COLLECTION, str(folder_path))
    if not isinstance(raw, list):
        return []
    return sorted(raw, key=_date_and_time, reverse=True)


def get_logs_for_file(folder_path: Path, base_name: str) -> list[dict[str, Any]]:
    """Return entries where 'name' starts with *base_name*, newest first."""
    matching: list[dict[str, Any]] = []
    for entry in read_logs(folder_path):
        if entry.get("name", "").startswith(base_name):
            matching.append(entry)
    return matching


def _date_and_time(entry: dict[str, Any]) -> tuple[str, str]:
    return entry.get("date", ""), entry.get("time", "")
