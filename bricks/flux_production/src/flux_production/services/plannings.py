"""Read and write the planning of a project (production.json) through the pipe's document store.

Metadata frontier (V5 Phase 1a): production.json is one document of the "production" collection, keyed by the
project name; the store decides where it lives (JSON file, SQLite, server).
"""

from __future__ import annotations

import threading

from flux_runtime.logs import get_logger

from flux_production.core.planning import default_schema, heal, version_of
from flux_production.core.ports import Document, DocumentStore

COLLECTION = "production"

# Serialises the writers of this process (HTTP routes, bot thread) so the version check and the write of
# save_if are one step. Shared by every Plannings, since the backend builds one per call.
_WRITE_LOCK = threading.RLock()

log = get_logger(__name__)


class StaleProductionError(Exception):
    """The store moved since the caller loaded it. *current* is the stored document, *version* its version."""

    def __init__(self, current: Document, version: str) -> None:
        super().__init__("production.json changed since it was loaded")
        self.current = current
        self.version = version


class Plannings:
    """The plannings of the projects of one pipe."""

    def __init__(self, store: DocumentStore) -> None:
        self._store = store

    def load(self, project: str) -> Document:
        """The planning of *project*, healed against the schema; the default schema when there is none."""
        data = self._store.get(COLLECTION, project)
        if not isinstance(data, dict):
            return default_schema()
        return heal(data)  # pyright: ignore[reportUnknownArgumentType]  a stored JSON object

    def save(self, project: str, data: Document) -> bool:
        """Write the planning atomically; False when the write failed (logged)."""
        with _WRITE_LOCK:
            written = self._store.set(COLLECTION, project, heal(data))
        if not written:
            log.error("Failed to write production.json for project %r", project)
        return written

    def save_if(self, project: str, data: Document, base_version: str | None) -> str | None:
        """save, only when the store still is at *base_version* (None: no check).

        Returns the new version, None when the write failed. Raises StaleProductionError.
        """
        with _WRITE_LOCK:
            if base_version:
                current = self.load(project)
                version = version_of(current)
                if version != base_version:
                    raise StaleProductionError(current, version)

            if not self.save(project, data):
                return None
            return version_of(self.load(project))
