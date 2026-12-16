"""What the importer asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in its publish store, the project tokens and the modif logs. The brick's own command line
has none of them: it lists folders and files and reads paths without tokens, it never resolves an entity.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from flux_naming.tokens import TokensDocument


class PublishStore(Protocol):
    """The pipe's publish folders: where an entity's files live and how its LAST points to a version."""

    def publish_folder(self, project_path: Path, file_name: str) -> Path | None:
        """The {variant} publish folder of *file_name*, None when its tokens are refused."""
        ...

    def last_extensions(self, folder: Path, base: str) -> list[str]:
        """Extensions that have a LAST (file or .link) for *base* in *folder*."""
        ...

    def last_target(self, folder: Path, base: str, extension: str) -> Path | None:
        """The file or frame folder the LAST of *base* for *extension* loads, None when there is no LAST."""
        ...

    def version_dirs(self, folder: Path) -> list[tuple[int, Path]]:
        """(N, <folder>/vNNN) for every version folder, ascending."""
        ...

    def split_published_name(self, name: str) -> tuple[str, str]:
        """(stem, extension) of a published file name, compound extensions included."""
        ...

    def is_listed(self, name: str) -> bool:
        """False for LAST sidecars and in-flight temp files."""
        ...


# The folder holding every project, read only when the project list is asked.
ProjectsRoot = Callable[[], Path]

# The tokens document of a project folder.
LoadTokens = Callable[[Path], TokensDocument]

# One modif-log entry: name, version, date, time, modification, user.
ModifLogEntry = dict[str, object]

# The modif-log entries of a folder, newest first.
ReadModifLogs = Callable[[Path], list[ModifLogEntry]]

# Modif logs already read during one folder listing, by folder.
LogsCache = dict[Path, list[ModifLogEntry]]


def no_modif_logs(folder: Path) -> list[ModifLogEntry]:
    """A pipe that keeps no modif log: every file has an empty history."""
    del folder
    return []
