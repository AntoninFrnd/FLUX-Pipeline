"""The accounts of one plain folder, for the brick's own command line.

<folder>/<NAME>/user.json holds each artist's data, <folder>/aliases.json the alias table and <folder>/prefs.json the
prefs of this workstation. The FLUX backend plugs in its own user_spec/ records and config instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flux_runtime.json_files import read_json, write_json

from flux_accounts.core.ports import UserData

ALIASES_FILE_NAME = "aliases.json"
PREFS_FILE_NAME = "prefs.json"
USER_FILE_NAME = "user.json"


@dataclass(frozen=True)
class FolderRecords:
    """One sub-folder per artist, its data in user.json."""

    folder: Path

    def names(self) -> list[str]:
        """Every artist, sorted."""
        if not self.folder.is_dir():
            return []
        return sorted(child.name for child in self.folder.iterdir() if child.is_dir())

    def exists(self, name: str) -> bool:
        """True when *name* has a sub-folder."""
        return bool(name) and (self.folder / name).is_dir()

    def read(self, name: str) -> UserData:
        """The data of *name*, {} when there is none."""
        stored = read_json(self.folder / name / USER_FILE_NAME)
        return stored if isinstance(stored, dict) else {}

    def write(self, name: str, data: UserData) -> bool:
        """Replace the data of *name*."""
        return write_json(self.folder / name / USER_FILE_NAME, data)

    def rename(self, old: str, new: str) -> None:
        """Rename the sub-folder of *old*."""
        (self.folder / old).rename(self.folder / new)
