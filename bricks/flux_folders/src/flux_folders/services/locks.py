"""Per-project folder locks: a locked folder cannot be cut, moved or deleted.

Locks are independent: locking a child never blocks an operation on its (unlocked) parent, callers check only the
item they act on. Stored as the document {"locked": ["assets/chara/HERO/rig", ...]} of the "locks" collection of the
pipe's repository, keyed by the project folder (locks.json beside tokens.json). The setup folder (and everything in
it) is always locked and can never be unlocked; with_setup adds it to the list the UI shows.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from flux_runtime.logs import get_logger

from flux_folders.core.ports import DocumentStore, JsonObject, ProjectSetup

log = get_logger(__name__)

COLLECTION = "locks"


class Locks:
    """The locked folders of the projects, through the pipe's repository."""

    def __init__(self, documents: DocumentStore, setup: ProjectSetup) -> None:
        self._documents = documents
        self._setup = setup

    def load(self, project_path: Path) -> list[str]:
        """The sorted locked relative paths of a project."""
        return sorted(self._stored(project_path))

    def with_setup(self, locked: list[str]) -> list[str]:
        """*locked* plus the setup folder, always locked (what the Folder Manager shows)."""
        return sorted({self._setup.folder_name, *locked})

    def is_locked(self, project_path: Path, rel_path: str) -> bool:
        """True if *rel_path* (relative to the project root) is locked."""
        rel = _normalized(rel_path)
        return self._setup.is_setup_rel(rel) or rel in self._stored(project_path)

    def set(self, project_path: Path, rel_path: str, locked: bool) -> list[str]:
        """Add or remove the lock of *rel_path*; the updated locked list."""
        rel = _normalized(rel_path)
        current = self._stored(project_path)
        if locked:
            current.add(rel)
        else:
            current.discard(rel)
        ordered = sorted(path for path in current if not self._setup.is_setup_rel(path))
        if not self._documents.set(COLLECTION, str(project_path), {"locked": ordered}):
            log.warning("Could not write locks.json for %s", project_path)
        return ordered

    def _stored(self, project_path: Path) -> set[str]:
        data = self._documents.get(COLLECTION, str(project_path))
        if not isinstance(data, dict):
            return set()
        locked = cast("JsonObject", data).get("locked", [])
        if not isinstance(locked, list):
            return set()
        paths: set[str] = set()
        for path in cast("list[object]", locked):
            paths.add(_normalized(str(path)))
        return paths


def _normalized(rel_path: str) -> str:
    return rel_path.replace("\\", "/").strip("/")
