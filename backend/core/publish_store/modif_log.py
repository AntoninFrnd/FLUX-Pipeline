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
    entry: dict[str, Any] = {
        "name": name,
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "version": version,
        "modification": modification,
        "user": user,
    }
    return _append(folder_path, entry)


def mark_outside(folder_path: Path, name: str, version: str, outside: list[str]) -> bool:
    """Say that *version* touches things outside its department, `["light"]`. Returns True on success.

    A line of its own: a software may write its note after the publish. `read_logs` joins both.
    """
    return _append(folder_path, {"name": name, "version": version, "outside": outside})


def _append(folder_path: Path, entry: dict[str, Any]) -> bool:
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
    """Return all log entries sorted by date/time descending, with `outside` on the versions that were marked."""
    raw = get_repository().get(_COLLECTION, str(folder_path))
    if not isinstance(raw, list):
        return []

    marks: dict[tuple[str, str], list[str]] = {}
    notes: list[dict[str, Any]] = []
    for entry in raw:
        if "outside" in entry:
            marks[entry["name"], entry["version"]] = entry["outside"]
        else:
            notes.append(dict(entry))

    for note in notes:
        outside = marks.get((note.get("name", ""), note.get("version", "")))
        if outside:
            note["outside"] = outside
    return sorted(notes, key=_date_and_time, reverse=True)


def get_logs_for_file(folder_path: Path, base_name: str) -> list[dict[str, Any]]:
    """Return entries where 'name' starts with *base_name*, newest first."""
    matching: list[dict[str, Any]] = []
    for entry in read_logs(folder_path):
        if entry.get("name", "").startswith(base_name):
            matching.append(entry)
    return matching


def _date_and_time(entry: dict[str, Any]) -> tuple[str, str]:
    return entry.get("date", ""), entry.get("time", "")
