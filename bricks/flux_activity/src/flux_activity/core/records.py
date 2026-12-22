"""Pure rules shared by every activity feed: entry ids, time stamps, order, read state, portable paths.

A feed is an append-only list of entries (plain JSON objects). Nothing here reads or writes a file.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

Entry = dict[str, Any]

# Stored instead of a machine-absolute path, so every teammate resolves it against their own FLUX root.
FLUX_PREFIX = "$FLUX"

# The read ids of a log live in a companion file next to it: activite.json -> activite_read.json.
READ_STATE_SUFFIX = "_read"


def stamp(moment: datetime) -> tuple[str, str]:
    """(date, time) of *moment* as the feeds store them: "YYYY-MM-DD" and "HH:MM"."""
    return moment.strftime("%Y-%m-%d"), moment.strftime("%H:%M")


def new_id(user: str, moment: datetime) -> str:
    """A unique entry id that sorts by time and names its author."""
    return f"{moment.strftime('%Y%m%dT%H%M%S')}_{user}_{uuid.uuid4().hex[:6]}"


def chronological_key(entry: Entry) -> tuple[str, str]:
    """Sort key of an entry: its date, then its time (ISO text sorts like time)."""
    return str(entry.get("date", "")), str(entry.get("time", ""))


def entry_ids(entries: list[Entry]) -> set[str]:
    """The ids of *entries*, as text."""
    ids: set[str] = set()
    for entry in entries:
        ids.add(str(entry.get("id", "")))
    return ids


def is_read(entry: Entry, read_ids: set[str]) -> bool:
    """True when the entry carries its own read flag (logs older than the read-state file) or its id is read."""
    return bool(entry.get("read", False)) or str(entry.get("id", "")) in read_ids


def read_state_file(log_file: Path) -> Path:
    """The companion file holding the read ids of *log_file*."""
    return log_file.with_name(f"{log_file.stem}{READ_STATE_SUFFIX}.json")


def portable_path(path: Path | str | None, flux_root: Path | None) -> str:
    """*path* as "$FLUX/<relative>" when it sits under the FLUX root, else as given ("" for no path)."""
    if not path:
        return ""

    if flux_root is None:
        return str(Path(path))

    try:
        relative = Path(path).resolve().relative_to(flux_root.resolve())
    except (ValueError, OSError):
        # Outside the shared root: the absolute path still helps the author's own machine.
        return str(Path(path))

    return f"{FLUX_PREFIX}/{relative.as_posix()}"
