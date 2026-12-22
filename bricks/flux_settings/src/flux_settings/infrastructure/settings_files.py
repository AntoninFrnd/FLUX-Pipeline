"""Plain files for the brick's own command line: one prefs file, and project.json at the root of a project folder.

The FLUX backend plugs in its per-machine config and its folder manager's project.json instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from flux_runtime.json_files import read_json, write_json

PROJECT_FILE_NAME = "project.json"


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
