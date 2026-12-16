"""Plain files for the brick's own command line: one prefs file, and project.json at the root of a project folder.

The FLUX backend plugs in its per-machine config and its folder manager's project.json instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import cast

from flux_runtime.json_files import read_json, write_json

PROJECT_FILE_NAME = "project.json"


@dataclass(frozen=True)
class FilePrefs:
    """The prefs of this workstation in one JSON file."""

    path: Path

    def get(self, key: str) -> object:
        """The value under *key*, None when there is none."""
        stored = read_json(self.path)
        return stored.get(key) if isinstance(stored, dict) else None

    def set(self, key: str, value: object) -> None:
        """Store *value* under *key*; raises OSError when the file could not be written."""
        stored = read_json(self.path)
        prefs = stored if isinstance(stored, dict) else {}
        prefs[key] = value
        if not write_json(self.path, prefs):
            raise OSError(f"Ecriture de {self.path.name} impossible")


class FolderProjectFiles:
    """project.json at the root of the project folder, with no schema beyond the brick's own rules."""

    def load(self, project: Path) -> tuple[dict[str, object], list[str]]:
        """The file's object, {} when it is missing or not an object; no warnings."""
        stored = read_json(project / PROJECT_FILE_NAME)
        data = cast("dict[str, object]", stored) if isinstance(stored, dict) else {}
        return data, []

    def schema_errors(self, data: dict[str, object]) -> list[str]:
        """No schema outside the pipe: always valid."""
        return []

    def save(self, project: Path, data: dict[str, object]) -> bool:
        """Write *data* to the project's project.json."""
        return write_json(project / PROJECT_FILE_NAME, data)
