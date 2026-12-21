"""The CLI's ports: project.json in <project>/_flux_setup/, no repository hook."""

from __future__ import annotations

from pathlib import Path

SETUP_FOLDER = "_flux_setup"
PROJECT_FILE = "project.json"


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
