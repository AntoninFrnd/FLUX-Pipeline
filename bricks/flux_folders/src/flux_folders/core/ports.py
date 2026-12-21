"""What the folder manager asks of the pipe it runs in (ADR 0096, engine + ports).

The brick lays out a project on disk (project.json, asset / sequence / shot folders, presets, Houdini scenes). Where
the tokens live, how JSON is written, where the setup folder is, which hython runs and how a shot stage is written
belong to the pipe: the FLUX backend plugs in core.tokens_store, core.json_manager, core.project_setup, the
repository, the launcher, dcc.api and features.usd.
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

# hython(.exe) of the Houdini the pipe resolves, None when there is none.
HythonFinder = Callable[[], Path | None]

# Runs a hython script and returns its `result` dict ({"ok": bool, ...}).
HythonRunner = Callable[[str], JsonObject]

# Shots that have a stage: [{"seq", "shot", "range", "fps"}, ...] of a project.
StageShots = Callable[[Path], list[JsonObject]]

# Writes the shot stage of (project, seq, shot) (ADR 0020).
ShotStageWriter = Callable[[Path, str, str], object]

# Starts the render scene of (project, seq) in the background (ADR 0037).
RenderSceneStarter = Callable[[Path, str], object]

# The Painter export presets shipped with the pipe.
BundledPainterPresets = Callable[[], list[str]]


class TokenStore(Protocol):
    """The tokens.json of a project (ADR 0097)."""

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


class JsonFiles(Protocol):
    """How the pipe reads and writes its JSON files."""

    def read(self, path: Path) -> object:
        """The parsed file, None when absent or unreadable."""
        ...

    def write(self, path: Path, data: object) -> bool:
        """Write *data* atomically; False on failure."""
        ...


class ProjectSetup(Protocol):
    """The setup folder of a project, where every pipe file of the project lives (ADR 0054)."""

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

    def set(self, collection: str, key: str, value: object) -> bool:
        """Store *value*; False on failure."""
        ...


class HdaSource(Protocol):
    """The Houdini HDA build scripts of the pipe, run inside hython when an HDA is missing."""

    def build_code(self, module: str, hda_path: str) -> str:
        """Python that builds the HDA of *module* into *hda_path*."""
        ...

    def module_functions(self, module: str) -> str:
        """Source of the helper functions of the HDA module *module*."""
        ...
