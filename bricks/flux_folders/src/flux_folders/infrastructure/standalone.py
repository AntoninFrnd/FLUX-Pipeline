"""The CLI's ports: project.json in <project>/_flux_setup/ written as plain JSON, no repository hook."""

from __future__ import annotations

import json
import os
from pathlib import Path

SETUP_FOLDER = "_flux_setup"
PROJECT_FILE = "project.json"


class PlainJsonFiles:
    """JSON files read and written directly (temp sibling + replace)."""

    def read(self, path: Path) -> object:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write(self, path: Path, data: object) -> bool:
        temporary = path.with_name(f".{path.name}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, path)
        except OSError:
            return False
        return True


class SetupFolder:
    """Every pipe file of a project in <project>/_flux_setup/ (ADR 0054)."""

    @property
    def folder_name(self) -> str:
        return SETUP_FOLDER

    def config_path(self, project_path: Path) -> Path:
        return project_path / SETUP_FOLDER / PROJECT_FILE

    def is_setup_rel(self, rel_path: str) -> bool:
        return rel_path.replace("\\", "/").strip("/").split("/", 1)[0] == SETUP_FOLDER


def no_identity_hook() -> None:
    """Alone there is no logical-key repository to tell about a new project_id."""
