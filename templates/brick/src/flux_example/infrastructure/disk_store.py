"""VersionStore on disk: the sub-folders of one publish directory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class PublishDirectoryError(OSError):
    """The publish directory cannot be read."""


@dataclass(frozen=True)
class DiskVersionStore:
    """The version folders found under *directory*."""

    directory: Path

    def folder_names(self) -> list[str]:
        """Names of the sub-folders; a missing directory has none yet."""
        if not self.directory.exists():
            return []

        try:
            return [entry.name for entry in self.directory.iterdir() if entry.is_dir()]
        except OSError as exc:
            raise PublishDirectoryError(f"cannot read {self.directory}") from exc
