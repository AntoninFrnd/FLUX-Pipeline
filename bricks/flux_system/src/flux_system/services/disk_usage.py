"""Heaviest files under the projects folder, read from the pipeline index (ADR 0093).

scan() only reads the per-project index: it never walks the tree. refresh() walks and rewrites the indexes.
Display only: nothing here may decide a write.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flux_runtime.logs import get_logger

from flux_system.core.disk_view import build_view
from flux_system.core.pipeline_index import IndexData
from flux_system.core.ports import IsShown, ProjectsDir
from flux_system.infrastructure.index_files import PipelineIndexes

log = get_logger(__name__)


def _every_project(_name: str) -> bool:
    return True


class DiskUsage:
    """The disk page of the projects folder, limited to the projects *is_shown* accepts."""

    def __init__(self, projects_dir: ProjectsDir, indexes: PipelineIndexes, is_shown: IsShown = _every_project) -> None:
        self._projects_dir = projects_dir
        self._indexes = indexes
        self._is_shown = is_shown

    def scan(self, project: str | None = None, limit: int = 200) -> dict[str, Any]:
        """Heaviest files of the projects folder (or one project) as of the last refresh."""
        loaded = {folder.name: self._indexes.load(folder) for folder in self._project_dirs(project)}
        return build_view(self._projects_dir(), project, limit, loaded)

    def refresh(self, project: str | None = None, limit: int = 200, *, author: str) -> dict[str, Any]:
        """Walk the projects in scope, rewrite their index, return the fresh view."""
        fresh: dict[str, IndexData | None] = {}
        errors: list[str] = []

        for folder in self._project_dirs(project):
            index = self._indexes.build(folder, author)
            fresh[folder.name] = index

            try:
                self._indexes.write(folder, index)
            except OSError as exc:
                log.warning("pipeline index of %s not written: %s", folder.name, exc)
                errors.append(f"{folder.name} : index non enregistré ({exc})")

        view = build_view(self._projects_dir(), project, limit, fresh)
        return {**view, "errors": errors}

    def _project_dirs(self, project: str | None) -> list[Path]:
        """Project folders in scope. A name with a path in it is refused (we write there)."""
        root = self._projects_dir()

        if project:
            if project in (".", "..") or Path(project).name != project:
                return []

            folder = root / project
            return [folder] if folder.is_dir() and self._is_shown(project) else []

        if not root.is_dir():
            return []

        folders = sorted(entry for entry in root.iterdir() if entry.is_dir())
        return [folder for folder in folders if self._is_shown(folder.name)]
