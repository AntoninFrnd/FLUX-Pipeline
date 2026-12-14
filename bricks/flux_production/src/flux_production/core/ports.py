"""What production asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in its metadata repository, its token store (tokens.json), the publication log of a
folder (modif_logs.json), the folder manager (asset / shot folders, render scenes) and the setup-folder routing
of project-relative paths. The brick's own command line needs none of them: it only reads the disk.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, cast

# production.json, a token book (tokens.json) and their parts are plain JSON documents.
Document = dict[str, Any]
Tokens = dict[str, Any]


def listed(value: object) -> list[Any]:
    """*value* when it is a list, else an empty one: a document field may be missing or null."""
    return cast("list[Any]", value) if isinstance(value, list) else []


# <project>/<rel>, where a leading setup name ("_production/...") is routed to the project's setup folder.
ResolveRel = Callable[[Path, str], Path]


class DocumentStore(Protocol):
    """Where production.json lives: one document per project in the "production" collection."""

    def get(self, collection: str, doc_id: str) -> object:
        """The stored document, or None."""
        ...

    def set(self, collection: str, doc_id: str, data: dict[str, Any] | list[Any]) -> bool:
        """Replace the document atomically; False when the write failed."""
        ...


class TokenBook(Protocol):
    """The tokens of a project (types, names, sequences, shots, steps, tasks)."""

    def load(self, project_path: Path) -> Tokens:
        """The project's tokens, defaults when it has none yet."""
        ...

    def save(self, project_path: Path, tokens: Tokens) -> bool:
        """Write the whole token book."""
        ...

    def add(self, project_path: Path, section: str, value: str, attach: object = None) -> bool:
        """Add *value* to *section* (*attach*: the episode of a sequence, the type of a name)."""
        ...


class ModifLog(Protocol):
    """The publication log of one folder (one entry per deposit)."""

    def append(self, folder: Path, name: str, version: str, modification: str, user: str) -> bool:
        """Append one entry."""
        ...

    def read(self, folder: Path) -> list[dict[str, Any]]:
        """Every entry, newest first."""
        ...


class ProjectFolders(Protocol):
    """The folder manager: asset, sequence and shot folders, the render scene of a sequence."""

    def create_asset(self, project_path: Path, type_: str, name: str) -> Path:
        """Create an asset root; ValueError for an unknown type or a name of another type."""
        ...

    def update_sequence(
        self, project_path: Path, seq_number: int, shots: list[dict[str, Any]], seq_label: str, counts: dict[str, int]
    ) -> Path:
        """Ensure a sequence, its shots and their step / task folders exist (create-only); adds to *counts*."""
        ...

    def create_shot(
        self, project_path: Path, seq_number: int, shot_number: int, seq_label: str, shot_label: str
    ) -> Path:
        """Create a shot folder with its step folders; returns it."""
        ...

    def ensure_shot_base(self, project_path: Path, seq: str, shot: str) -> None:
        """Create the base folders of a shot when missing."""
        ...

    def render_scene_base(self, project_path: Path, seq: str) -> Path:
        """The render scene path of *seq*, without extension."""
        ...

    def find_render_scene(self, project_path: Path, seq: str) -> Path | None:
        """The render scene of *seq*, None when not made yet."""
        ...

    def build_render_scene_later(self, project_path: Path, seq: str) -> None:
        """Start building the render scene of a new sequence in the background."""
        ...
