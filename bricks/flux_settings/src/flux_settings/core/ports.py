"""What the settings ask of the pipe they run in (ADR 0096, engine + ports).

The FLUX backend plugs in its per-machine config, its process environment, the value its own code reads for each
switch, and project.json behind its folder manager (healed, schema checked). The brick's own command line plugs in one
prefs file, the process environment, the env text as value, and a plain <project>/project.json.
"""

from __future__ import annotations

from collections.abc import Callable, MutableMapping
from pathlib import Path
from typing import Protocol

# The environment the pipe's code reads the switches from (os.environ in a running pipe).
Environment = MutableMapping[str, str]
# The value the pipe's code sees right now for a switch name.
EffectiveValue = Callable[[str], object]


class MachinePrefs(Protocol):
    """Prefs of this workstation, never on the shared drive."""

    def get(self, key: str) -> object:
        """The value stored under *key*, None when there is none."""
        ...

    def set(self, key: str, value: object) -> None:
        """Store *value* under *key*."""
        ...


class ProjectFiles(Protocol):
    """The project.json of a project folder."""

    def load(self, project: Path) -> tuple[dict[str, object], list[str]]:
        """The project's settings and the warnings of reading them (the pipe may heal the file first)."""
        ...

    def schema_errors(self, data: dict[str, object]) -> list[str]:
        """The errors of *data* against the pipe's project.json schema, empty when it is valid."""
        ...

    def save(self, project: Path, data: dict[str, object]) -> bool:
        """Replace the project's settings with *data*; False when the write failed."""
        ...
