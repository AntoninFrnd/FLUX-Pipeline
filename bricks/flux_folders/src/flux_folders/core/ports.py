"""What the folder manager asks of the pipe it runs in (ADR 0096, engine + ports).

The brick lays out a project on disk (project.json, asset / sequence / shot folders, presets, Houdini scenes). Where
the tokens live and where the setup folder is belong to the pipe: the FLUX backend plugs in core.tokens_store,
core.project_setup, the repository and dcc.api.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from flux_naming.tokens import TokensDocument

# A JSON object read from or written to a project file.
JsonObject = dict[str, object]

# Called once a project identity (project_id) was created or adopted.
IdentityCreated = Callable[[], object]

# The Painter export presets shipped with the pipe.
BundledPainterPresets = Callable[[], list[str]]


class TokenStore(Protocol):
    """The tokens.json of a project: the values its folder and file names may take."""

    def load(self, project_path: Path) -> TokensDocument:
        """The project's tokens, the defaults when absent."""
        ...

    def save(self, project_path: Path, tokens: TokensDocument) -> bool:
        """Write the whole document; False on failure."""
        ...

    def add(self, project_path: Path, section: str, value: str, attach: object = None) -> bool:
        """Add *value* to *section* (with its parent *attach* for dict sections); False on failure."""
        ...

    def shot_keys(self, project_path: Path) -> list[tuple[str, str]]:
        """(seq, shot) of every shot token."""
        ...


class ProjectSetup(Protocol):
    """The setup folder of a project, where every pipe file of the project lives."""

    @property
    def folder_name(self) -> str:
        """Name of the setup folder at the project root."""
        ...

    def config_path(self, project_path: Path) -> Path:
        """Where project.json of *project_path* lives."""
        ...

    def is_setup_rel(self, rel_path: str) -> bool:
        """True when the project-relative *rel_path* is the setup folder or under it."""
        ...


class DocumentStore(Protocol):
    """The pipe's metadata repository: one JSON document per (collection, key)."""

    def get(self, collection: str, key: str) -> object:
        """The stored document, None when absent."""
        ...

    def set(self, collection: str, key: str, value: JsonObject) -> bool:
        """Store *value*; False on failure."""
        ...
