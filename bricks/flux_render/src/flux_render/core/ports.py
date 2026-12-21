"""What the render brick asks of the pipe it runs in (ADR 0096, engine + ports).

The freeze before a submit needs the pipe's publish store: the target of a LAST pointer, and the shot stage
writer (a frozen or a live stage version). The FLUX backend plugs in core.publish_store and features.usd; the brick's
own command line does not freeze (job scripts, sequences, environment and Shares only).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from flux_runtime.json_files import JsonEntry

# The vNNN file name a LAST pointer targets ("<base>_v003.usda"), None when it cannot be read.
LastTarget = Callable[[Path], str | None]


class ShotStages(Protocol):
    """The shot stages of a project, written by the pipe's USD assembler."""

    def write_stage(self, project_path: Path, seq: str, shot: str, *, user: str, frozen: bool) -> JsonEntry:
        """Write a new stage version: {"entry": Path | None, "version": ..., "warnings": [...]}."""
        ...

    def shot_last_file(self, project_path: Path, seq: str, shot: str) -> Path:
        """The shot stage LAST pointer (it may not exist)."""
        ...
