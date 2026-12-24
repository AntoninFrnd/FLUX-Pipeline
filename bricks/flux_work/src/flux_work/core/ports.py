"""What the FLUX Work engine asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in the pipeline index of a project (flux_system) and the running softwares. The brick's
own command line plugs in no index (the cleaner walks the project).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from flux_work.core.work_ref import WorkRef

# A JSON object: a version manifest, a lock.
Document = dict[str, object]

# The folders of a project listed by its pipeline index (relative, "/" separated), None when there is no usable
# index (missing, unreadable): the caller then walks the disk.
IndexedDirs = Callable[[Path], list[str] | None]


@dataclass(frozen=True)
class SceneState:
    """The scene open in the software. *path* is empty for a scene never saved, *modified* is None when the software
    does not tell whether there is work to save."""

    path: str
    ext: str
    software_version: str = ""
    license: str = ""
    modified: bool | None = False


@dataclass(frozen=True)
class SceneSetup:
    """How a new scene starts. *template* is the scene to start from, *frames* the range of the shot, if known.

    *subject* is the USD to look at: the scene shows it, framed and lit.
    """

    fps: float
    frames: tuple[int, int] | None = None
    template: str = ""
    subject: str = ""


class SessionError(Exception):
    """The software does not answer, or refused its scene."""


class Session(Protocol):
    """One running software. Every method raises SessionError."""

    def state(self) -> SceneState:
        """The open scene."""
        ...

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Write the open scene to *path*; the scene then carries that name."""
        ...

    def open(self, path: str) -> None:
        """Replace the open scene by *path*, without saving it."""
        ...

    def new(self, setup: SceneSetup) -> None:
        """Replace the open scene by a new one, without saving it."""
        ...
