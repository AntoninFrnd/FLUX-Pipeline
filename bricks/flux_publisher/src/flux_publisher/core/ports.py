"""What the publisher asks of the pipe it runs in (ADR 0096, engine + ports).

The publish layout itself (vNNN folders, the derived LAST, its USD pointer layers, the publish notes) is the
pipe's store: the brick orchestrates a publish and reads that store, it never writes a file of the layout
itself. The FLUX backend plugs in core.publish_store, the activity journal and the USD hooks.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

# One publish note: {"name", "date", "time", "version", "modification", "user"}.
PublishNote = dict[str, object]

# Records a publish in the pipe's journal: (user, versioned file name, project, publish folder, software).
PublishJournal = Callable[[str, str, str, Path, str], object]

# Runs after a version is written: (publish folder, base, extension, version file, user).
AfterPublish = Callable[[Path, str, str, Path, str], object]


class PublishStore(Protocol):
    """The publish layout of a project: where a name lands, its versions, its LAST and its notes."""

    def resolve_folder(self, project_path: Path, filename: str) -> Path | None:
        """The publish folder of *filename* inside *project_path*, None when its tokens do not resolve."""
        ...

    def source_problem(self, source: Path, folder: Path) -> str:
        """Why *source* must not be published into *folder*, for the artist; empty when it can."""
        ...

    def last_problem(self, folder: Path, base: str, extension: str, version: int) -> str:
        """Why LAST does not give *version* after its publish, for the artist; empty when it does."""
        ...

    def write_version(self, source: Path, folder: Path, base: str, user: str) -> tuple[Path, int]:
        """Write *source* as the next immutable version, derive LAST; (LAST or version file, N). OSError on failure."""
        ...

    def finalize_rendered(
        self, folder: Path, base: str, extension: str, version: int, is_sequence: bool, pattern: str | None, user: str
    ) -> Path | None:
        """Derive LAST once a writer has rendered *version* in place; None on failure."""
        ...

    def version_file(self, folder: Path, base: str, version: int, extension: str) -> Path:
        """The immutable file of *version*: <folder>/vNNN/<base>_vNNN.ext."""
        ...

    def version_folders(self, folder: Path) -> list[tuple[int, Path]]:
        """(N, <folder>/vNNN) for every version folder, ascending."""
        ...

    def highest_file_version(self, folder: Path, base: str, extension: str) -> int:
        """Highest N whose vNNN/<base>_vNNN.ext exists, 0 when none."""
        ...

    def highest_sequence_version(self, folder: Path, base: str, extension: str) -> int:
        """Highest vNNN/ folder holding files of *extension*, 0 when none."""
        ...

    def is_listed(self, name: str) -> bool:
        """False for LAST sidecars and in-flight temporary files."""
        ...

    def last_extensions(self, folder: Path, base: str) -> list[str]:
        """Extensions that have a LAST for *base*, sorted."""
        ...

    def last_version_label(self, folder: Path, base: str, extension: str) -> str | None:
        """vNNN the LAST of *extension* points to, None when unknown."""
        ...

    def append_note(self, folder: Path, base: str, version_label: str, description: str, user: str) -> object:
        """Add the note of a new version to the folder's publish notes."""
        ...

    def read_notes(self, folder: Path) -> list[PublishNote]:
        """The folder's publish notes, newest first."""
        ...
