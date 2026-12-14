"""One calendar.json on disk, as the store of the brick's command line.

The command line works on the one file it is given, so the collection and project keys are ignored.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flux_runtime.json_files import read_json, write_json


class CalendarFile:
    """A CalendarStore holding a single calendar.json."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def get(self, collection: str, doc_id: str) -> object:
        """The file's document, or None when the file does not exist yet."""
        if not self._path.is_file():
            return None
        return read_json(self._path)

    def set(self, collection: str, doc_id: str, data: dict[str, Any] | list[Any]) -> bool:
        """Replace the file atomically."""
        return write_json(self._path, data)
